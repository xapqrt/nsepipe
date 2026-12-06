"""The allocator: one function that turns (view, account state, config) into orders.

Exactly the same function runs in the backtest and in the live weekly run, so
there is no train/serve skew: what was tested is what recommends.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..pit.view import PointInTimeView
from ..signals.screens import UniverseSpec
from .base import Decision, Order, PortfolioState
from .core import BUY_BUFFER, CORE_STRATEGIES, etf_units
from .play import PLAY_STRATEGIES


def _split(name: str, params: dict | None) -> tuple[str, dict]:
    """A candidate id maps to a strategy class via params['class'] (default: the id)."""
    p = dict(params or {})
    cls = p.pop("class", name)
    return cls, p


def make_core(name: str, params: dict | None, index_name: str):
    cls, p = _split(name, params)
    return CORE_STRATEGIES[cls](index_name=index_name, **p)


def make_play(name: str | None, params: dict | None, index_name: str, full_table: bool = False):
    if not name:
        return None
    cls, p = _split(name, params)
    return PLAY_STRATEGIES[cls](index_name=index_name, full_table=full_table, **p)


def holdings_value(view: PointInTimeView, state: PortfolioState, sleeve: str | None = None) -> float:
    v = 0.0
    for s, q in state.holdings.items():
        if q <= 0 or (sleeve and state.sleeve.get(s) != sleeve):
            continue
        p = view.last_close(s)
        if not math.isnan(p):
            v += q * p
    return v


def decide(view: PointInTimeView, state: PortfolioState, cfg: dict, core_name: str,
           play_name: str | None, news_scores: dict[str, float] | None = None,
           full_table: bool = False) -> Decision:
    b = cfg["budget"]
    inst = cfg["instruments"]
    strat_cfg = cfg["strategies"]
    index_name = inst.get("benchmark_index", "Nifty 50")
    etf = inst["core_etf"]
    cap = float(b["play_cap"])
    drift_tol = float(b.get("play_cap_drift_tolerance", 0.10))
    # Avoid burning Rs 15.34 DP charge + STCG on tiny drift trims:
    # route inflows to core when slightly above cap, and only hard-sell above
    # cap*(1 + hard_trim_tol) when the trim notional is at least min_trim_inr.
    min_trim_inr = float(b.get("play_min_trim_inr", 500.0))
    hard_trim_tol = float(b.get("play_hard_trim_tolerance", drift_tol))
    weekly = float(b["weekly_inr"])
    base_core = weekly * (float(b["core_share"]) if play_name else 1.0)
    spec = UniverseSpec.from_cfg(cfg["universe"])

    core = make_core(core_name, strat_cfg["core_candidates"].get(core_name), index_name)
    play = make_play(play_name, strat_cfg["play_candidates"].get(play_name) if play_name else None, index_name,
                     full_table)

    orders: list[Order] = []
    notes: dict[str, Any] = {"core_strategy": core_name, "play_strategy": play_name}
    new_state = state.copy()

    play_val = holdings_value(view, state, "play")
    core_val = holdings_value(view, state, "core")
    total = play_val + core_val + state.cash
    notes.update(total_value=total, play_value=play_val, core_value=core_val, cash=state.cash)

    # ------------------------------------------------------------------ play
    pending_play = 0.0
    if play is not None:
        plan = play.plan(view, state, spec)
        notes["play_explanation"] = plan.explanation
        notes["play_table"] = plan.table
        notes["play_rebalanced"] = plan.rebalanced
        notes["play_market_ok"] = plan.allow_buys
        sold_value = 0.0
        for s, why in plan.sells.items():
            q = state.qty(s)
            if q > 0:
                p = view.last_close(s)
                orders.append(Order(s, -q, "play", f"exit: {why}", p))
                sold_value += q * (p if not math.isnan(p) else 0.0)
        # Cost-aware cap discipline:
        # 1) Buys are ALWAYS strictly blocked above `cap * total` (below).
        # 2) Active sells only trigger if drift exceeds `cap * (1 + hard_trim_tol)`
        #    (or `cap * (1 + drift_tol)` at reviews) AND excess >= min_trim_inr, so we
        #    never pay Rs 15.34 DP charge + STCG to trim Rs 50 of drift.
        remaining_play = play_val - sold_value
        limit_trigger = cap * (1 + drift_tol) if plan.rebalanced else cap * (1 + hard_trim_tol)
        trims = []
        if total > 0 and remaining_play > limit_trigger * total:
            excess = remaining_play - cap * total
            if excess >= min_trim_inr:
                held = sorted(((state.qty(s) * view.last_close(s), s) for s in state.holdings
                               if state.sleeve.get(s) == "play" and s not in plan.sells and state.qty(s) > 0),
                              reverse=True)
                for val, s in held:
                    if excess < min_trim_inr:
                        break
                    p = view.last_close(s)
                    if math.isnan(p) or p <= 0:
                        continue
                    q = min(state.qty(s), int(math.ceil(excess / p)))
                    if q * p < min_trim_inr and q < state.qty(s):
                        continue
                    orders.append(Order(s, -q, "play", f"trim to keep play <= {cap:.0%} of portfolio", p))
                    trims.append(s)
                    excess -= q * p
                    remaining_play -= q * p
        notes["play_trims"] = trims
        if plan.rebalanced:
            new_state.last_play_rebalance = state.week_no
        new_state.play_targets = list(plan.targets)
        notes["play_targets"] = list(plan.targets)
        notes["play_sells"] = dict(plan.sells)

        vetoed = dict(plan.no_buy or {})
        notes["play_no_buy"] = dict(plan.no_buy or {})
        if news_scores:
            veto = float(cfg.get("news", {}).get("veto_score", -0.6))
            news_v = {s: news_scores[s] for s in plan.targets if news_scores.get(s, 0.0) < veto}
            # untested filter -> shadow mode by default: reported, not acted on
            if cfg.get("news", {}).get("veto_mode", "shadow") == "enforce":
                vetoed.update(news_v)
                notes["news_vetoed"] = news_v
            else:
                notes["news_shadow_vetoes"] = news_v

        # buys: most under-weight affordable target first, one share at a time
        budget = state.play_cash
        if plan.allow_buys and plan.targets:
            pos_val = {s: state.qty(s) * view.last_close(s) if state.qty(s) else 0.0 for s in plan.targets}
            buys: dict[str, int] = {}
            cap_room = cap * total - remaining_play
            for _ in range(500):
                cands = [(pos_val[s], s) for s in plan.targets
                         if s not in vetoed and s not in plan.sells
                         and not math.isnan(view.last_close(s)) and view.traded_on_asof(s)]
                cands = [(v, s) for v, s in cands
                         if view.last_close(s) * BUY_BUFFER <= budget
                         and pending_play + view.last_close(s) * BUY_BUFFER <= cap_room]
                if not cands:
                    break
                _, s = min(cands)
                p = view.last_close(s) * BUY_BUFFER
                buys[s] = buys.get(s, 0) + 1
                budget -= p
                pending_play += p
                pos_val[s] += p
            for s, q in buys.items():
                orders.append(Order(s, q, "play", "buy: target position, most under-weight first",
                                    view.last_close(s)))
        notes["play_cash_left"] = budget
    else:
        # play disabled (e.g. the gate turned it off): exit any leftover play positions
        exits = {s: q for s, q in state.holdings.items() if q > 0 and state.sleeve.get(s) == "play"}
        for s, q in exits.items():
            orders.append(Order(s, -q, "play", "trim: play sleeve disabled by the gate", view.last_close(s)))
        notes["play_exits"] = list(exits)

    # ------------------------------------------------------------------ core
    etf_px = view.last_close(etf)
    res = core.plan(view, state.core_cash, base_core,
                    float(strat_cfg.get("core_max_reserve_weeks", 26)))
    units = etf_units(res.spend, etf_px, state.core_cash, nearest=(core_name != "core_sip"))
    if units > 0 and view.traded_on_asof(etf):
        orders.append(Order(etf, units, "core", res.explanation, etf_px))
    notes.update(core_explanation=res.explanation, core_change_mind=res.change_mind,
                 core_multiplier=res.multiplier, core_signals=res.signals, core_units=units,
                 etf_price=etf_px, core_reserve=state.core_cash)
    return Decision(asof=view.asof, orders=orders, notes=notes, state_after_intent=new_state)
