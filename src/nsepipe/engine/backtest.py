"""Walk-forward simulator.

Timeline for every decision day T (last trading day of each week):
  1. close of T : the week's contribution lands in cash.
  2. close of T : the strategy sees build_view(panel, T) -- data up to and including T.
  3. open of T+1: orders fill at the next session's OPEN, plus adverse slippage,
                  in whole shares, with Zerodha delivery charges. Sells first.
The strategy never receives a Panel, never sees T+1, and cannot influence fills.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..data.store import Panel
from ..strategy.base import Decision, PortfolioState
from ..strategy.portfolio import decide
from .costs import CostModel
from .tax import TaxBook, fy_of
from .viewbuilder import build_view

log = logging.getLogger(__name__)


@dataclass
class Trade:
    date: str
    decided: str
    symbol: str
    qty: int
    price: float
    value: float
    charges: float
    sleeve: str
    reason: str


@dataclass
class BacktestResult:
    name: str
    dates: np.ndarray
    values: np.ndarray            # account value at each close (holdings + cash)
    flows: np.ndarray             # contribution received at each close
    play_values: np.ndarray
    bench_values: np.ndarray      # same flows invested in the benchmark index, frictionless
    bench_tri_values: np.ndarray  # same, total-return approximation (index + dividend yield)
    trades: list[Trade]
    decisions: list[dict]
    total_charges: float
    final_state: PortfolioState
    decision_hash: str = ""
    meta: dict = field(default_factory=dict)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame({"value": self.values, "flow": self.flows, "play": self.play_values,
                             "bench": self.bench_values, "bench_tri": self.bench_tri_values},
                            index=pd.DatetimeIndex(self.dates))


def decision_days(panel: Panel, start, end) -> list[int]:
    d = pd.DatetimeIndex(panel.dates)
    wk = d.to_period("W-FRI")
    s = pd.Series(np.arange(len(d)), index=d)
    last = s.groupby(wk).max().to_numpy()
    lo = d >= pd.Timestamp(start)
    out = [int(i) for i in last if lo[i] and (end is None or d[i] <= pd.Timestamp(end))]
    return out


def _ffill_close(panel: Panel) -> np.ndarray:
    a = panel.close
    mask = np.isnan(a)
    idx = np.where(~mask, np.arange(a.shape[0])[:, None], 0)
    np.maximum.accumulate(idx, axis=0, out=idx)
    out = a[idx, np.arange(a.shape[1])]
    out[np.cumsum(~mask, axis=0) == 0] = np.nan
    return out


class Backtester:
    def __init__(self, panel: Panel, cfg: dict):
        self.p = panel
        self.cfg = cfg
        self.costs = CostModel.from_cfg(cfg["costs"])
        self.bt = cfg["backtest"]
        self.limit_pct = float(cfg.get("execution", {}).get("limit_pct", 0.0) or 0.0)
        self._ffc = _ffill_close(panel)
        self._last_trade_idx = self._compute_last_trade_idx()

    def _compute_last_trade_idx(self) -> np.ndarray:
        traded = ~np.isnan(self.p.close)
        idx = np.where(traded, np.arange(traded.shape[0])[:, None], -1)
        return np.maximum.accumulate(idx, axis=0)

    def price_ff(self, t: int, s: str) -> float:
        j = self.p.sym_pos.get(s)
        return float(self._ffc[t, j]) if j is not None else float("nan")

    def run(self, core: str, play: str | None, start=None, end=None, name: str | None = None,
            decide_fn=decide, cfg: dict | None = None, schedule=None) -> BacktestResult:
        spec = {"name": name or f"{core}+{play or 'none'}", "core": core, "play": play, "start": start,
                "end": end, "cfg": cfg, "schedule": schedule}
        return self.run_many([spec], decide_fn=decide_fn)[spec["name"]]

    def run_many(self, specs: list[dict], decide_fn=decide) -> dict[str, BacktestResult]:
        """Simulate many strategies in LOCKSTEP over time. Each week's point-in-time
        view is built once and shared (with its per-view memo of screens), which makes
        evaluating dozens of candidates + parameter neighbours affordable on a small VM.

        spec keys: name, core, play, start, end, cfg (per-run config: strategy params,
        costs), schedule (optional callable date-str -> (core, play) for meta-strategies
        such as the walk-forward chooser)."""
        p = self.p
        lookback = int(self.bt.get("lookback_days", 300))
        sims = [_Sim(self, sp) for sp in specs]
        first = min(s.first for s in sims)
        last = max(s.last for s in sims)
        for t in range(first, last + 1):
            view = None
            day = str(pd.Timestamp(p.dates[t]).date())
            for sim in sims:
                if not (sim.first <= t <= sim.last):
                    continue
                if sim.step_open(t, day) and view is None:
                    view = build_view(p, t, lookback)
                if t in sim.dset:
                    if view is None:
                        view = build_view(p, t, lookback)
                    sim.decide(t, day, view, decide_fn)
                sim.mark(t)
        return {s.name: s.result() for s in sims}

    # ----------------------------------------------------------------- fills
    def _fill(self, dec: Decision, st: PortfolioState, t: int, day: str, trades: list[Trade],
              costs: CostModel | None = None, tax: TaxBook | None = None) -> float:
        p, c = self.p, costs or self.costs
        dday = pd.Timestamp(day).date()
        charges_total = 0.0
        sold_today: set[str] = set()
        decided = str(dec.asof)
        for o in sorted(dec.orders, key=lambda o: o.qty):  # sells (negative) first
            j = p.sym_pos.get(o.symbol)
            if j is None:
                continue
            px_open = p.open[t, j]
            if math.isnan(px_open) or px_open <= 0:
                continue  # did not trade at T+1: order lapses, cash stays put
            etf = bool(p.is_etf[j])
            lim = self.limit_pct
            if lim and o.ref_price and o.ref_price > 0 and "delisted" not in o.reason:
                # the live report tells the human to use a LIMIT 1% through the last close
                if o.qty > 0 and px_open > o.ref_price * (1 + lim):
                    continue  # gapped up beyond the limit: no fill, cash waits
                if o.qty < 0 and px_open < o.ref_price * (1 - lim) and "trim" not in o.reason:
                    continue
            if o.qty < 0:
                q = min(-o.qty, st.qty(o.symbol))
                if q <= 0:
                    continue
                px = px_open * (1 - c.slip(etf))
                val = q * px
                ch = c.charges("SELL", val, etf, o.symbol not in sold_today)
                sold_today.add(o.symbol)
                proceeds = val - ch
                if tax is not None:
                    tax.sell(o.symbol, q, proceeds / q, dday)
                if "trim" in o.reason:
                    st.core_cash += proceeds
                elif o.sleeve == "play":
                    st.play_cash += proceeds
                else:
                    st.core_cash += proceeds
                st.holdings[o.symbol] = st.qty(o.symbol) - q
                if st.holdings[o.symbol] == 0:
                    for d in (st.holdings, st.sleeve, st.entry_week):
                        d.pop(o.symbol, None)
                trades.append(Trade(day, decided, o.symbol, -q, px, val, ch, o.sleeve, o.reason))
                charges_total += ch
            else:
                px = px_open * (1 + c.slip(etf))
                if lim and o.ref_price and o.ref_price > 0:
                    px = min(px, o.ref_price * (1 + lim))
                cash = st.core_cash if o.sleeve == "core" else st.play_cash
                q = o.qty
                while q > 0 and q * px + c.charges("BUY", q * px, etf) > cash + 1e-9:
                    q -= 1  # opened higher than expected: buy what the cash allows
                if q <= 0:
                    continue
                val = q * px
                ch = c.charges("BUY", val, etf)
                if tax is not None:
                    tax.buy(o.symbol, q, (val + ch) / q, dday)
                if o.sleeve == "core":
                    st.core_cash -= val + ch
                else:
                    st.play_cash -= val + ch
                st.holdings[o.symbol] = st.qty(o.symbol) + q
                st.sleeve[o.symbol] = o.sleeve
                st.entry_week.setdefault(o.symbol, st.week_no)
                trades.append(Trade(day, decided, o.symbol, q, px, val, ch, o.sleeve, o.reason))
                charges_total += ch
        return charges_total

    def _apply_corporate_actions(self, st: PortfolioState, t: int, day: str, trades: list[Trade],
                                 tax: TaxBook | None = None) -> None:
        """Dividends and demerger value credited as sleeve cash; splits/bonus/rights
        change the share count (fractional entitlements paid in cash, as in India)."""
        evs = self.p.events.get(t)
        if not evs or not st.holdings:
            return
        for j, f, div, gap, _inf in evs:
            s = self.p.symbols[j]
            q = st.qty(s)
            if q <= 0:
                continue
            cash = q * (div + gap)
            if f != 1.0 and f > 0:
                if tax is not None:
                    tax.split(s, f)
                newq = q / f
                whole = int(math.floor(newq + 1e-9))
                px = self.p.close[t, j] if not math.isnan(self.p.close[t, j]) else self.p.prevclose[t, j] * f
                cash += (newq - whole) * px
                st.holdings[s] = whole
            if cash:
                if st.sleeve.get(s) == "play":
                    st.play_cash += cash
                else:
                    st.core_cash += cash
            trades.append(Trade(day, day, s, 0, 0.0, cash, 0.0, st.sleeve.get(s, "?"),
                                f"corporate action: factor {f:.4g}, dividend {div:g}, demerger {gap:.2f}"))

    def _delist_check(self, st, t, day, dl_days, haircut, trades, tax: TaxBook | None = None) -> None:
        """A holding with no print for `dl_days` sessions is treated as delisted and
        liquidated at its last close (minus haircut). Mergers that paid shares in an
        acquirer cannot be modelled with free data; see the limitations section."""
        for s in list(st.holdings):
            j = self.p.sym_pos.get(s)
            if j is None or st.qty(s) <= 0:
                continue
            lt = self._last_trade_idx[t, j]
            if lt >= 0 and t - lt >= dl_days:
                px = self.p.close[lt, j] * (1 - haircut)
                q = st.qty(s)
                val = q * px
                if tax is not None:
                    tax.sell(s, q, px, pd.Timestamp(day).date())
                if st.sleeve.get(s) == "play":
                    st.play_cash += val
                else:
                    st.core_cash += val
                trades.append(Trade(day, day, s, -q, px, val, 0.0, st.sleeve.get(s, "?"),
                                    f"no trades for {t - lt} sessions: treated as delisted"))
                for d in (st.holdings, st.sleeve, st.entry_week):
                    d.pop(s, None)


class _Sim:
    """State of one simulated account inside a lockstep run."""

    def __init__(self, bt: Backtester, sp: dict):
        p = bt.p
        self.bt, self.p = bt, p
        self.name = sp["name"]
        self.cfg = sp.get("cfg") or bt.cfg
        self.costs = CostModel.from_cfg(self.cfg["costs"])
        b = self.cfg["backtest"]
        self.core0, self.play0 = sp["core"], sp["play"]
        self.schedule = sp.get("schedule")
        start = sp.get("start") or b["start"]
        end = sp.get("end") or b.get("end")
        self.weekly = float(self.cfg["budget"]["weekly_inr"])
        self.dl_days = int(b.get("delist_after_days", 20))
        self.haircut = float(b.get("delist_haircut", 0.0))
        self.cash_yield = float(b.get("cash_yield_annual", 0.0))
        bidx = self.cfg["instruments"].get("benchmark_index", "Nifty 50")
        bench = p.index_close.get(bidx)
        if bench is None:
            raise RuntimeError(f"benchmark index {bidx} missing from panel")
        divy = p.index_divy.get(bidx)
        self.bench_ff = pd.Series(bench).ffill().to_numpy()
        self.divy_ff = pd.Series(divy).ffill().fillna(0).to_numpy() if divy is not None else np.zeros(len(bench))
        ddays = decision_days(p, start, end)
        if not ddays:
            raise ValueError(f"no decision days in range for {self.name}")
        self.dset = set(ddays)
        self.first, self.last = ddays[0], min(p.n_days - 1, ddays[-1] + 1)
        n = self.last - self.first + 1
        self.values = np.zeros(n); self.flows = np.zeros(n); self.playv = np.zeros(n)
        self.bvals = np.zeros(n); self.btri = np.zeros(n)
        self.b_units = self.tri_units = 0.0
        self.tri_level = 1.0
        self.st = PortfolioState()
        self.trades: list[Trade] = []
        self.decisions: list[dict] = []
        self.pending: Decision | None = None
        self.pending_t = -1
        self.charges = 0.0
        self.h = hashlib.sha256()
        self.used: list[tuple[str, str, str | None]] = []
        tx = self.cfg.get("tax", {})
        self.tax = TaxBook(float(tx.get("cess", 0.04))) if tx.get("enabled", False) else None
        self.tax_paid = 0.0
        self.last_fy: int | None = None

    def step_open(self, t: int, day: str) -> bool:
        st = self.st
        self.bt._apply_corporate_actions(st, t, day, self.trades, self.tax)
        if self.pending is not None and self.pending_t == t - 1:
            self.charges += self.bt._fill(self.pending, st, t, day, self.trades, self.costs, self.tax)
            self.pending = None
        k = t - self.first
        if self.cash_yield and k > 0:
            g = (1 + self.cash_yield) ** (1 / 252) - 1
            st.core_cash *= 1 + g
            st.play_cash *= 1 + g
        if k > 0 and self.bench_ff[t - 1] > 0:
            self.tri_level *= self.bench_ff[t] / self.bench_ff[t - 1] + self.divy_ff[t - 1] / 100 / 252
        return False

    def decide(self, t: int, day: str, view, decide_fn) -> None:
        st = self.st
        core, play = self.schedule(day) if self.schedule else (self.core0, self.play0)
        if self.used and self.used[-1][2] != play:
            # strategy switch: the new play rule starts with a fresh review this week
            st.play_targets = []
            st.last_play_rebalance = None
        self.used.append((day, core, play))
        share = float(self.cfg["budget"]["core_share"]) if play else 1.0
        k = t - self.first
        st.week_no += 1
        st.contributed += self.weekly
        st.core_cash += self.weekly * share
        st.play_cash += self.weekly * (1 - share)
        if not play and st.play_cash > 0:  # play switched off: its idle cash joins core
            st.core_cash += st.play_cash
            st.play_cash = 0.0
        self.flows[k] = self.weekly
        self.b_units += self.weekly / self.bench_ff[t]
        self.tri_units += self.weekly / self.tri_level
        self.bt._delist_check(st, t, day, self.dl_days, self.haircut, self.trades, self.tax)
        if self.tax is not None:
            fy = fy_of(pd.Timestamp(day).date())
            if self.last_fy is not None and fy > self.last_fy:
                for f in range(self.last_fy, fy):
                    due = self.tax.settle(f)
                    if due > 0:
                        st.core_cash -= due  # paid from cash; later contributions cover any shortfall
                        self.tax_paid += due
                        self.trades.append(Trade(day, day, "TAX", 0, 0.0, -due, 0.0, "tax",
                                                 f"capital-gains tax for FY{f}"))
            self.last_fy = fy
        dec = decide_fn(view, st, self.cfg, core, play)
        if dec.state_after_intent is not None:
            st.play_targets = dec.state_after_intent.play_targets
            st.last_play_rebalance = dec.state_after_intent.last_play_rebalance
        rec = {"date": day, "orders": [(o.symbol, o.qty, o.sleeve) for o in dec.orders],
               "targets": list(st.play_targets)}
        if self.schedule:
            rec["strategy"] = [core, play]
        self.h.update(json.dumps(rec, sort_keys=True).encode())
        self.decisions.append(rec)
        if t + 1 < self.p.n_days:
            self.pending, self.pending_t = dec, t

    def mark(self, t: int) -> None:
        st, k = self.st, t - self.first
        hv = pv = 0.0
        for s, q in st.holdings.items():
            if q:
                px = self.bt.price_ff(t, s)
                if not math.isnan(px):
                    hv += q * px
                    if st.sleeve.get(s) == "play":
                        pv += q * px
        self.values[k] = hv + st.cash
        self.playv[k] = pv
        self.bvals[k] = self.b_units * self.bench_ff[t]
        self.btri[k] = self.tri_units * self.tri_level

    def result(self) -> BacktestResult:
        sl = slice(self.first, self.last + 1)
        return BacktestResult(
            name=self.name, dates=self.p.dates[sl], values=self.values, flows=self.flows, play_values=self.playv,
            bench_values=self.bvals, bench_tri_values=self.btri, trades=self.trades, decisions=self.decisions,
            total_charges=self.charges, final_state=self.st, decision_hash=self.h.hexdigest(),
            meta={"core": self.core0, "play": self.play0, "schedule_used": self.used if self.schedule else None,
                  "tax_paid": self.tax_paid})
