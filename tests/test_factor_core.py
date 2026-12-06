"""Tests for Dynamic Factor Core+, Dry Paper Engine, and core bug fixes."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nsepipe import config as C
from nsepipe.engine.tax import TaxBook
from nsepipe.factor_core.allocator import backtest_factor_core, compute_dynamic_weights, decide_factor_week
from nsepipe.factor_core.mf_feed import FactorPanel, FundSpec
from nsepipe.factor_core.paper import paper_backtest, paper_buy, paper_plan, paper_status


def _synthetic_panel(n_days: int = 800, seed: int = 42, bear_tail: bool = False) -> FactorPanel:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    specs = {
        "momentum": FundSpec("momentum", "Momentum 30", 100001, "ISIN1", 0.35, 0.15, 0.50, 100.0, "offensive"),
        "midcap": FundSpec("midcap", "Midcap 150", 100002, "ISIN2", 0.30, 0.15, 0.45, 500.0, "offensive"),
        "lowvol": FundSpec("lowvol", "Low Vol 30", 100003, "ISIN3", 0.20, 0.10, 0.35, 100.0, "defensive"),
        "gold": FundSpec("gold", "Gold Direct", 100004, "ISIN4", 0.15, 0.05, 0.30, 100.0, "defensive"),
    }
    drifts = {"momentum": 0.00075, "midcap": 0.00065, "lowvol": 0.00045, "gold": 0.00035}
    vols = {"momentum": 0.012, "midcap": 0.011, "lowvol": 0.007, "gold": 0.008}
    data = {}
    for k in specs:
        r = rng.normal(drifts[k], vols[k], size=n_days)
        if bear_tail and specs[k].role == "offensive":
            r[-120:] -= 0.0045  # push offensive equity sleeves well below 200-DMA
        data[k] = 100.0 * np.cumprod(1.0 + r)
    bench = pd.Series(100.0 * np.cumprod(1.0 + rng.normal(0.00045, 0.009, size=n_days)), index=dates)
    return FactorPanel(dates, pd.DataFrame(data, index=dates), bench, specs)


def _test_cfg(tmp_path: Path) -> C.Config:
    cfg = C.load()
    return C.Config(C.deep_merge(cfg, {
        "paths": {
            "data_dir": str(tmp_path / "data"),
            "reports_dir": str(tmp_path / "reports"),
            "ledger_dir": str(tmp_path / "ledger"),
        }
    }))


# ------------------------------------------------------------------ 1. Tax fix
def test_tax_lt_loss_never_converts_to_st_carryforward():
    tb = TaxBook(cess=0.04)
    # Realize -1000 ST loss and -5000 LT loss in FY2025
    tb.buy("A", 10, 200.0, dt.date(2024, 5, 1))
    tb.sell("A", 10, 100.0, dt.date(2024, 9, 1))   # ST loss -1000
    tb.buy("B", 10, 600.0, dt.date(2023, 1, 1))
    tb.sell("B", 10, 100.0, dt.date(2024, 9, 1))   # LT loss -5000

    tax_2025 = tb.settle(2025)
    assert tax_2025 == 0.0
    assert tb.carry_st == pytest.approx(-1000.0)
    assert tb.carry_lt == pytest.approx(-5000.0)

    # Next year: +3000 ST gain, 0 LT gain -> only -1000 ST loss may offset ST gain!
    tb.buy("C", 10, 100.0, dt.date(2025, 5, 1))
    tb.sell("C", 10, 400.0, dt.date(2025, 9, 1))   # ST gain +3000
    tax_2026 = tb.settle(2026)
    expected = (3000.0 - 1000.0) * 0.20 * 1.04
    assert tax_2026 == pytest.approx(expected)
    assert tb.carry_st == pytest.approx(0.0)
    assert tb.carry_lt == pytest.approx(-5000.0)


def test_tax_prior_st_carryforward_preserved_when_current_st_zero():
    tb = TaxBook(cess=0.04)
    tb.carry_st = -5000.0
    # Current year: 0 ST gain, +1000 LT gain -> -4000 remains strictly as ST carry-forward
    tb.buy("B", 10, 100.0, dt.date(2023, 1, 1))
    tb.sell("B", 10, 200.0, dt.date(2024, 9, 1))   # LT gain +1000
    assert tb.settle(2025) == 0.0
    assert tb.carry_st == pytest.approx(-4000.0)
    assert tb.carry_lt == pytest.approx(0.0)


# ------------------------------------------------------------------ 2. PIT proof
def test_factor_core_anti_cheating_junk_poisoning(tmp_path):
    cfg = _test_cfg(tmp_path)
    p1 = _synthetic_panel(600, seed=7)
    t_cut = 400
    holdings = {"momentum": 12.5, "midcap": 8.0, "lowvol": 5.0, "gold": 4.0}

    d1 = decide_factor_week(p1.build_view(t_cut), holdings, 500.0, cfg)

    # Poison every NAV strictly AFTER t_cut with extreme random junk
    p2 = _synthetic_panel(600, seed=7)
    rng = np.random.default_rng(999)
    p2.navs = np.array(p2.navs, copy=True)  # pandas 3 hands out read-only arrays
    p2.navs[t_cut + 1 :, :] = rng.uniform(0.01, 1e6, size=p2.navs[t_cut + 1 :, :].shape)
    p2.bench = np.array(p2.bench, copy=True)
    p2.bench[t_cut + 1 :] = rng.uniform(0.01, 1e6, size=p2.bench[t_cut + 1 :].shape)

    d2 = decide_factor_week(p2.build_view(t_cut), holdings, 500.0, cfg)
    assert json.dumps(asdict(d1), sort_keys=True) == json.dumps(asdict(d2), sort_keys=True)


def test_factor_core_shifts_defensive_below_200dma(tmp_path):
    cfg = _test_cfg(tmp_path)
    bull = _synthetic_panel(400, seed=11, bear_tail=False)
    bear = _synthetic_panel(400, seed=11, bear_tail=True)

    w_bull, _, reg_bull = compute_dynamic_weights(bull.build_view(399), cfg)
    w_bear, _, reg_bear = compute_dynamic_weights(bear.build_view(399), cfg)

    def_bull = w_bull["lowvol"] + w_bull["gold"]
    def_bear = w_bear["lowvol"] + w_bear["gold"]
    assert reg_bear == "risk_off_defensive"
    assert def_bear > def_bull
    assert sum(w_bull.values()) == pytest.approx(1.0)
    assert sum(w_bear.values()) == pytest.approx(1.0)


# ------------------------------------------------------------------ 3. Dry paper run + Backtest
def test_dry_paper_run_one_week_lifecycle(tmp_path):
    cfg = _test_cfg(tmp_path)
    full = _synthetic_panel(420, seed=21)

    # Day 0: panel ends at index 410
    p_day0 = FactorPanel(
        full.dates[:411],
        pd.DataFrame(full.navs[:411], index=full.dates[:411], columns=list(full.keys)),
        pd.Series(full.bench[:411], index=full.dates[:411]),
        full.specs,
    )
    plan = paper_plan(cfg, panel=p_day0, refresh=False)
    assert plan["mode"] == "DRY_PAPER_RUN"
    assert sum(o["amount_inr"] for o in plan["orders"]) == pytest.approx(500.0)
    assert (Path(cfg.path("reports_dir")) / "paper" / "paper_plan.md").exists()

    fill = paper_buy(cfg, panel=p_day0, refresh=False, note="week-1 dry run")
    assert len(fill["fills"]) >= 1
    assert fill["shadow_fill"]["book"] == "shadow_nifty50"

    # 1 week later (+5 trading days): mark to latest NAVs
    st = paper_status(cfg, panel=full, refresh=False)
    assert st["n_paper_buys"] == len(fill["fills"])
    assert st["factor_core"]["invested_inr"] == pytest.approx(500.0)
    assert st["shadow_nifty50"]["invested_inr"] == pytest.approx(500.0)
    assert np.isfinite(st["alpha_vs_nifty50_bps"])
    assert (Path(cfg.path("reports_dir")) / "paper" / "paper_scorecard.md").exists()


def test_factor_core_walk_forward_backtest(tmp_path):
    cfg = _test_cfg(tmp_path)
    panel = _synthetic_panel(800, seed=42)
    res = paper_backtest(cfg, panel=panel, refresh=False)
    assert res["n_weeks"] > 100
    assert np.isfinite(res["dynamic_factor_core"]["xirr"])
    assert np.isfinite(res["nifty50_direct_sip"]["xirr"])
    assert (Path(cfg.path("reports_dir")) / "paper" / "factor_backtest.md").exists()


# ------------------------------------------------------------------ review fixes (2026-12-06)
def _cut(full: FactorPanel, t: int) -> FactorPanel:
    return FactorPanel(full.dates[: t + 1],
                       pd.DataFrame(full.navs[: t + 1], index=full.dates[: t + 1], columns=list(full.keys)),
                       pd.Series(full.bench[: t + 1], index=full.dates[: t + 1]), full.specs)


def test_paper_orders_fill_at_next_nav_not_decision_nav(tmp_path):
    from nsepipe.factor_core.paper import _jl_read, _paper_ledger_path
    cfg = _test_cfg(tmp_path)
    full = _synthetic_panel(420, seed=21)
    day0 = _cut(full, 410)
    fill = paper_buy(cfg, panel=day0, refresh=False)
    st0 = paper_status(cfg, panel=day0, refresh=False)
    assert st0["factor_core"]["pending_inr"] == pytest.approx(500.0)   # no NAV after the decision yet
    paper_status(cfg, panel=_cut(full, 411), refresh=False)
    rows = _jl_read(_paper_ledger_path(cfg))
    settled = [r for r in rows if r.get("status") == "settled" and r["book"] == "factor_core"]
    assert settled and settled[0]["nav_date"] == str(full.dates[411].date())
    k = full.keys.index(fill["fills"][0]["fund_key"])
    assert settled[0]["nav"] == pytest.approx(full.navs[411, k])            # NAV(T+1), not NAV(T)


def test_paper_buy_is_once_per_week_and_tracks_three_books(tmp_path):
    cfg = _test_cfg(tmp_path)
    day0 = _cut(_synthetic_panel(420, seed=21), 410)
    a = paper_buy(cfg, panel=day0, refresh=False)
    b = paper_buy(cfg, panel=day0, refresh=False)
    assert b["already_logged"] and not a.get("already_logged")
    st = paper_status(cfg, panel=day0, refresh=False)
    for book in ("factor_core", "static_blend", "shadow_nifty50"):
        assert st[book]["invested_inr"] == pytest.approx(500.0)
    assert "NOT GATE-APPROVED" in st["status"]


def test_capital_tier_never_overrides_the_gate():
    from nsepipe.execution_ops import resolve_capital_tier
    for v in (0, 60_000, 400_000, 5_000_000):
        t = resolve_capital_tier(v)
        assert "gate-enacted" in t["active_vehicle"] and "Factor Core+" not in t["active_vehicle"]
        assert t["single_stock_sleeve"] in ("shadow_only", "shadow_52w_record", "eligible_if_gate_passes")


def test_no_trial_pruning_keys_in_config():
    cfg = C.load()
    assert "diagnostic_play" not in cfg["strategies"], "excluding trials from the luck correction is pruning"
    assert cfg["budget"]["play_hard_trim_tolerance"] <= 0.10


def test_v1_pins_cash_and_v2_fix_holds_it_at_base_weight(tmp_path):
    cfg = _test_cfg(tmp_path)
    p = _synthetic_panel(400, seed=3)
    keys = list(p.keys)
    # make one sleeve cash-like: near-zero volatility, steady drift
    j = keys.index("gold")
    p.navs = np.array(p.navs, copy=True)
    p.navs[:, j] = 10 * np.cumprod(np.full(len(p.dates), 1.00025))
    p.specs[keys[j]] = FundSpec(**{**asdict(p.specs[keys[j]]), "cash_like": True})
    v = p.build_view(399)
    w1, _, _ = compute_dynamic_weights(v, cfg)
    assert w1["gold"] == pytest.approx(p.specs["gold"].max_weight, abs=1e-6)   # v1: pinned at max
    cfg2 = C.Config(C.deep_merge(cfg, {"factor_core": {"cash_like_fix": True}}))
    w2, _, _ = compute_dynamic_weights(v, cfg2)
    assert w2["gold"] == pytest.approx(p.specs["gold"].base_weight, abs=1e-6)  # v2: base weight
