"""PROOF that the decision layer cannot know whether prices went up or down next.

Every test here is part of the Phase-3 gate: `nsepipe backtest` refuses to pass if
any fails.

  1. Static:  strategy/signal/pit code cannot import data, engine, labels, ledger,
              report or news modules (AST scan + import-linter contracts).
  2. Shape:   a view built for day T contains no row dated after T; its arrays own
              their memory (no .base back-door) and are read-only; only
              whitelisted fields exist.
  3. Poison:  replacing EVERYTHING after T (prices, volumes, returns, corporate
              actions, index levels, P/E) with garbage leaves every decision dated
              <= T byte-identical -- on synthetic data and on the real NSE panel.
  4. Adjust:  a split after T cannot rescale prices seen at T.
  5. Fills:   every order fills at the NEXT session's open (never the signal close).
  6. Canary:  a planted oracle column of tomorrow's returns is unreachable.
  7. Safety:  no broker/order-placement code or credentials anywhere.
"""
from __future__ import annotations

import ast
import copy
import dataclasses
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from conftest import ROOT, real_panel_or_skip, synthetic_panel
from nsepipe.data.store import Panel
from nsepipe.engine.backtest import Backtester
from nsepipe.engine.viewbuilder import build_view
from nsepipe.pit.view import PointInTimeView
from nsepipe.strategy.base import PortfolioState
from nsepipe.strategy.portfolio import decide

SRC = ROOT / "src" / "nsepipe"
SEALED = ["strategy", "signals", "pit"]
FORBIDDEN = {"data", "engine", "labels", "ledger", "report", "news", "cli"}


# ------------------------------------------------------------------ 1. static
def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    mods = set()
    pkg_parts = path.relative_to(SRC.parent).with_suffix("").parts[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = list(pkg_parts[: len(pkg_parts) - node.level + 1])
                mods.add(".".join(base + ([node.module] if node.module else [])))
                for a in node.names:  # from .. import labels
                    mods.add(".".join(base + ([node.module] if node.module else []) + [a.name]))
            else:
                mods.add(node.module or "")
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("__import__", "import_module"):
            mods.add("<dynamic import>")
    return mods


@pytest.mark.parametrize("pkg", SEALED)
def test_sealed_packages_cannot_import_future_data(pkg):
    bad = []
    for f in (SRC / pkg).rglob("*.py"):
        for m in _imports(f):
            parts = m.split(".")
            if m == "<dynamic import>" or (len(parts) > 1 and parts[0] == "nsepipe" and parts[1] in FORBIDDEN):
                bad.append((f.name, m))
            if m.split(".")[0] in ("importlib", "pickle", "requests", "urllib", "socket"):
                bad.append((f.name, m))
    assert not bad, f"sealed package {pkg} imports forbidden modules: {bad}"


def test_import_linter_contracts():
    exe = shutil.which("lint-imports")
    if not exe:
        pytest.skip("import-linter not installed")
    out = subprocess.run([exe, "--config", str(ROOT / ".importlinter")], capture_output=True, text=True,
                         cwd=ROOT, env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/usr/local/bin"})
    assert out.returncode == 0, out.stdout + out.stderr


def test_no_order_placement_or_credentials_anywhere():
    pat = re.compile(r"kiteconnect|smartapi|place_order|placeorder|api_secret|access_token|"
                     r"zerodha\.com/oms|upstox|fyers|dhanhq", re.I)
    hits = []
    for f in SRC.rglob("*.py"):
        if f.name == "security.py":
            continue  # the air-gap guard lists forbidden env-var NAMES so it can refuse to run
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if pat.search(line):
                hits.append(f"{f.name}:{i}: {line.strip()}")
    assert not hits, hits


# ------------------------------------------------------------------- 2. shape
def test_view_contains_nothing_after_asof(panel):
    for t in (150, 333, 500, panel.n_days - 1):
        v = build_view(panel, t, 300)
        assert v.dates[-1] == panel.dates[t]
        assert all(d <= panel.dates[t] for d in v.dates)
        assert v.index_dates[-1] == panel.dates[t]
        for k, arr in v.index_close.items():
            assert len(arr) == t + 1, k
        assert v.close.shape[0] == min(300, t + 1)


def test_view_arrays_own_memory_and_are_read_only(panel):
    v = build_view(panel, 400, 300)
    arrays = [v.dates, v.symbols, v.close, v.adj_close, v.ret, v.value, v.is_eq, v.is_etf, v.index_dates,
              *v.index_close.values(), *v.index_pe.values(), *v.index_divy.values()]
    for a in arrays:
        assert a.base is None, "a numpy view would expose the full (future) array through .base"
        assert not a.flags.writeable
        with pytest.raises(ValueError):
            a.flat[0] = a.flat[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        v.close = None  # type: ignore[misc]


def test_view_exposes_only_whitelisted_fields():
    fields = {f.name for f in dataclasses.fields(PointInTimeView)}
    assert fields == {"asof", "dates", "symbols", "close", "adj_close", "ret", "value", "is_eq", "is_etf",
                      "index_close", "index_pe", "index_divy", "index_dates", "deliv_pct", "insider_net",
                      "_pos", "_memo"}


def test_memo_is_private_to_each_view(panel, cfg):
    """Cached screens live on the view object only: a later view starts empty, so a
    cache can never carry data from one decision date to another (or across panels)."""
    from nsepipe.signals.screens import UniverseSpec, universe
    v1 = build_view(panel, 400)
    universe(v1, UniverseSpec.from_cfg(cfg["universe"]))
    assert v1._memo
    v2 = build_view(panel, 400)
    assert v2._memo == {} and v2._memo is not v1._memo


def test_view_build_rejects_future_rows(panel):
    with pytest.raises(AssertionError):
        PointInTimeView.build(pd.Timestamp(panel.dates[10]).date(), panel.dates[:20], panel.symbols,
                              panel.close[:20], panel.ret[:20], panel.value[:20], panel.is_eq[:20],
                              panel.is_etf, {}, {}, {}, panel.dates[:20])


# ------------------------------------------------------------------ 3. poison
def poison_after(p: Panel, t: int, seed: int = 99) -> Panel:
    """Return a copy where every observation after day t is garbage."""
    rng = np.random.default_rng(seed)
    q = copy.copy(p)
    n = p.n_days - t - 1
    shape = (n, len(p.symbols))
    for name in ("open", "high", "low", "close", "prevclose", "value", "ret"):
        if getattr(p, name) is None:
            continue
        a = getattr(p, name).copy()
        if name == "ret":
            a[t + 1:] = rng.normal(0, 0.3, shape)          # wild fake returns
        elif name == "value":
            a[t + 1:] = rng.lognormal(25, 3, shape)         # fake liquidity
        else:
            a[t + 1:] = rng.uniform(1, 5000, shape)         # fake prices
        setattr(q, name, a)
    q.is_eq = p.is_eq.copy()
    q.is_eq[t + 1:] = rng.random(shape) < 0.5
    if p.deliv_pct is not None:
        q.deliv_pct = p.deliv_pct.copy()
        q.deliv_pct[t + 1:] = rng.uniform(0, 100, shape)          # fake delivery %
    if p.insider_net is not None:
        q.insider_net = p.insider_net.copy()
        q.insider_net[t + 1:] = rng.normal(0, 1e8, shape)         # fake insider trades
    q.index_close = {k: np.concatenate([v[: t + 1], rng.uniform(1, 1e5, n)]) for k, v in p.index_close.items()}
    q.index_pe = {k: np.concatenate([v[: t + 1], rng.uniform(1, 99, n)]) for k, v in p.index_pe.items()}
    q.index_divy = {k: np.concatenate([v[: t + 1], rng.uniform(0, 9, n)]) for k, v in p.index_divy.items()}
    ev = {k: v for k, v in p.events.items() if k <= t}
    for k in range(t + 1, p.n_days, 7):  # fake corporate actions in the future
        ev[k] = [(int(rng.integers(len(p.symbols))), 0.5, 3.0, 0.0, False)]
    q.events = ev
    q.__post_init__()
    return q


def _decisions_upto(res, cutoff: str) -> list:
    return [d for d in res.decisions if d["date"] <= cutoff]


PLAYS = [None, "mom_vol_adj", "mom_trend", "low_vol", "reversal_4w", "mom_rsi_entry", "rsi_pullback",
         "mom_delivery", "insider_buy"]
CORES = ["core_sip", "core_value_tilt", "core_drawdown_tilt", "core_rsi_tilt"]


def test_future_poisoning_synthetic_all_strategies(panel, cfg):
    """Every core x play combination (36 runs, simulated in lockstep)."""
    t_cut = 520
    cutoff = str(pd.Timestamp(panel.dates[t_cut]).date())
    specs = [{"name": f"{c}+{pl}", "core": c, "play": pl, "cfg": cfg} for c in CORES for pl in PLAYS]
    clean = Backtester(panel, cfg).run_many(specs)
    dirty = Backtester(poison_after(panel, t_cut), cfg).run_many(specs)
    for name in clean:
        a, b = _decisions_upto(clean[name], cutoff), _decisions_upto(dirty[name], cutoff)
        assert len(a) > 20
        assert a == b, f"{name}: a decision dated <= T changed when only data after T was altered"
        k = int(np.flatnonzero(pd.DatetimeIndex(clean[name].dates) <= pd.Timestamp(cutoff))[-1])
        np.testing.assert_allclose(clean[name].values[: k + 1], dirty[name].values[: k + 1])


def test_lockstep_equals_individual_runs(panel, cfg):
    specs = [{"name": f"{c}+{pl}", "core": c, "play": pl} for c, pl in
             [("core_sip", None), ("core_value_tilt", "mom_trend"), ("core_rsi_tilt", "rsi_pullback")]]
    many = Backtester(panel, cfg).run_many(specs)
    for sp in specs:
        one = Backtester(panel, cfg).run(sp["core"], sp["play"])
        assert one.decision_hash == many[sp["name"]].decision_hash
        np.testing.assert_allclose(one.values, many[sp["name"]].values)


def test_poisoning_actually_changes_later_decisions(panel, cfg):
    """Guard against a vacuous poisoning test: garbage after T MUST change decisions after T."""
    t_cut = 520
    cutoff = str(pd.Timestamp(panel.dates[t_cut]).date())
    clean = Backtester(panel, cfg).run("core_sip", "mom_vol_adj")
    dirty = Backtester(poison_after(panel, t_cut), cfg).run("core_sip", "mom_vol_adj")
    after_a = [d for d in clean.decisions if d["date"] > cutoff]
    after_b = [d for d in dirty.decisions if d["date"] > cutoff]
    assert after_a != after_b


@pytest.mark.slow
def test_future_poisoning_real_nse_data(cfg):
    """The same proof on the real 2012-today NSE panel, at three cut dates."""
    p = real_panel_or_skip()
    from nsepipe import config as C
    from nsepipe import registry as R
    rc = R.strategy_cfg(C.Config(C.deep_merge(C.load(), {"backtest": {"start": "2016-01-01", "end": None}})))
    for cut in ("2017-06-30", "2019-03-29", "2020-03-20"):
        t = p.day_index(cut)
        end = str(pd.Timestamp(p.dates[min(p.n_days - 1, t + 30)]).date())
        rc2 = C.Config(C.deep_merge(rc, {"backtest": {"end": end}}))
        specs = [{"name": n, "core": c, "play": pl} for n, c, pl in
                 [("a", "core_value_tilt", "mom_trend"), ("b", "core_rsi_tilt", "mom_delivery"),
                  ("c", "core_sip", "insider_buy"), ("d", "core_drawdown_tilt", "rsi_pullback")]]
        clean = Backtester(p, rc2).run_many(specs)
        dirty = Backtester(poison_after(p, t), rc2).run_many(specs)
        cutoff = str(pd.Timestamp(p.dates[t]).date())
        for n in clean:
            assert _decisions_upto(clean[n], cutoff) == _decisions_upto(dirty[n], cutoff), (cut, n)
            assert len(_decisions_upto(clean[n], cutoff)) > 50


def test_single_decision_identical_under_poison(panel, cfg):
    t = 480
    st = PortfolioState(week_no=40, core_cash=1200.0, play_cash=900.0, holdings={"S001": 3, "NIFTYBEES": 10},
                        sleeve={"S001": "play", "NIFTYBEES": "core"}, play_targets=["S001"])
    d1 = decide(build_view(panel, t), st, cfg, "core_value_tilt", "mom_vol_adj")
    d2 = decide(build_view(poison_after(panel, t), t), st, cfg, "core_value_tilt", "mom_vol_adj")
    key = lambda d: [(o.symbol, o.qty, o.sleeve, round(o.ref_price, 6)) for o in d.orders]
    assert key(d1) == key(d2)


# ----------------------------------------------------------------- 4. adjust
def test_future_split_does_not_rescale_past_prices(panel):
    t = 400
    j = 5
    p2 = copy.copy(panel)
    close = panel.close.copy()
    close[t + 1:, j] = close[t + 1:, j] / 10            # a 1:10 split after T
    p2.close = close
    ret = panel.ret.copy()
    p2.ret = ret                                         # returns already adjusted
    p2.__post_init__()
    v1, v2 = build_view(panel, t), build_view(p2, t)
    np.testing.assert_array_equal(v1.adj_close, v2.adj_close)


def test_adjusted_prices_anchor_at_last_known_close(panel):
    v = build_view(panel, 450)
    for j in range(0, len(v.symbols), 7):
        c = v.close[:, j]
        ok = np.flatnonzero(~np.isnan(c))
        if len(ok):
            assert np.isclose(v.adj_close[ok[-1], j], c[ok[-1]])


# ------------------------------------------------------------------- 5. fills
def test_every_fill_happens_at_next_open(panel, cfg):
    res = Backtester(panel, cfg).run("core_drawdown_tilt", "reversal_4w")
    slip = max(cfg["costs"]["slippage_bps"], cfg["costs"]["etf_slippage_bps"]) / 1e4
    n = 0
    for tr in res.trades:
        if tr.qty == 0 or "delisted" in tr.reason:
            continue
        assert tr.date > tr.decided, tr
        t = panel.day_index(tr.date)
        assert panel.day_index(tr.decided) == t - 1
        o = panel.open[t, panel.col(tr.symbol)]
        assert o * (1 - slip) - 1e-9 <= tr.price <= o * (1 + slip) + 1e-9
        n += 1
    assert n > 50


# ------------------------------------------------------------------ 6. canary
def test_oracle_canary_is_unreachable(panel, cfg):
    p = copy.copy(panel)
    oracle = np.vstack([panel.ret[1:], np.full((1, len(panel.symbols)), np.nan)])  # TOMORROW's return
    p.oracle = oracle  # type: ignore[attr-defined]
    v = build_view(p, 400)
    assert not hasattr(v, "oracle")
    for f in dataclasses.fields(v):
        val = getattr(v, f.name)
        if isinstance(val, np.ndarray) and val.shape == v.close.shape and val.dtype.kind == "f":
            assert not np.array_equal(np.nan_to_num(val), np.nan_to_num(oracle[400 - val.shape[0] + 1: 401][:, :val.shape[1]]))
    # and if the oracle were secretly used, poisoning it would change decisions; it does not:
    res1 = Backtester(p, cfg).run("core_sip", "mom_vol_adj")
    p.oracle = -oracle  # type: ignore[attr-defined]
    res2 = Backtester(p, cfg).run("core_sip", "mom_vol_adj")
    assert res1.decision_hash == res2.decision_hash


# ------------------------------------------------------------- determinism
def test_backtest_is_deterministic(panel, cfg):
    a = Backtester(panel, cfg).run("core_value_tilt", "mom_trend")
    b = Backtester(panel, cfg).run("core_value_tilt", "mom_trend")
    assert a.decision_hash == b.decision_hash
    np.testing.assert_array_equal(a.values, b.values)
