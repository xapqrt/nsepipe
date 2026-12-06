"""Proofs for the nested walk-forward chooser, flatness rule and pre-registration."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from conftest import synthetic_panel
from nsepipe import registry as R
from nsepipe.engine.backtest import Backtester, decision_days
from nsepipe.engine.chooser import (evaluate_family, flatness, run_chooser, schedule_from_picks,
                                    selection_dates)
from nsepipe.engine.gate import _excess
from test_firewall import poison_after


# ------------------------------------------------------------------ flatness
def test_flatness_rule():
    assert flatness(0.001, {"a": 0.0008, "b": 0.0012})[0]
    assert not flatness(0.001, {"a": 0.0008, "b": -0.0001})[0]          # a neighbour loses
    assert not flatness(0.004, {"a": 0.0005, "b": 0.0006})[0]           # centre is a spike
    assert flatness(0.001, {})[0]


def test_neighbours_are_plus_minus_20pct():
    e = R.by_id()["mom_rsi_entry"]
    nb = dict(R.neighbours(e))
    assert nb["mom_rsi_entry~top_k=4"]["top_k"] == 4 and nb["mom_rsi_entry~top_k=6"]["top_k"] == 6
    assert nb["mom_rsi_entry~rsi_max=56.0"]["rsi_max"] == 56.0
    assert nb["mom_rsi_entry~rebalance_weeks=21"]["rebalance_weeks"] == 21
    assert len(nb) == 2 * len(e["wiggle"])


# ------------------------------------------------------------------ chooser is a pure function of the past
def _fake_excess(seed, n=500, drift=0.0):
    idx = pd.date_range("2014-01-03", periods=n, freq="W-FRI")
    return pd.Series(np.random.default_rng(seed).normal(drift, 0.004, n), index=idx)


def test_chooser_pick_depends_only_on_data_up_to_selection():
    neigh = {"a": ["a~1", "a~2"], "b": ["b~1", "b~2"]}
    ex = {"a": _fake_excess(1, drift=0.0015), "a~1": _fake_excess(2, drift=0.0012), "a~2": _fake_excess(3, drift=0.0013),
          "b": _fake_excess(4), "b~1": _fake_excess(5), "b~2": _fake_excess(6)}
    sels = [pd.Timestamp("2016-01-08"), pd.Timestamp("2017-01-06"), pd.Timestamp("2018-01-05")]
    params = {"min_dsr": 0.8}
    full = run_chooser(ex, neigh, ex, neigh, sels, params)
    for k, s in enumerate(sels):
        poisoned = {n: v.where(v.index <= s, other=np.random.default_rng(9).normal(0.05, 0.1, len(v))) for n, v in ex.items()}
        pk = run_chooser(poisoned, neigh, poisoned, neigh, [s], params)[0]
        assert (pk["core"], pk["play"]) == (full[k]["core"], full[k]["play"])
    assert full[-1]["core"] == "a"  # a genuinely positive, flat candidate is found


def test_chooser_rejects_spiky_and_noise_candidates():
    neigh = {"spike": ["spike~1", "spike~2"], "noise": ["noise~1", "noise~2"]}
    ex = {"spike": _fake_excess(1, drift=0.002), "spike~1": _fake_excess(2, drift=-0.0005),
          "spike~2": _fake_excess(3, drift=0.0001), "noise": _fake_excess(4), "noise~1": _fake_excess(5),
          "noise~2": _fake_excess(6)}
    st = evaluate_family(ex, neigh, None, 0.8)
    assert not st["spike"].eligible and "flat" in st["spike"].reason
    assert not st["noise"].eligible


def test_schedule_follows_latest_pick():
    picks = [{"date": pd.Timestamp("2016-01-08"), "core": "x", "play": None},
             {"date": pd.Timestamp("2017-01-06"), "core": "core_sip", "play": "p"}]
    s = schedule_from_picks(picks)
    assert s("2015-06-01") == ("core_sip", None)
    assert s("2016-01-08") == ("x", None) and s("2016-12-30") == ("x", None)
    assert s("2017-03-03") == ("core_sip", "p")


def test_chooser_on_simulations_is_immune_to_future_poison(cfg):
    """End to end: candidates + neighbours simulated on a synthetic market, chooser
    picks at each January; garbage after T leaves every pick dated <= T unchanged."""
    panel = synthetic_panel(900, 40, seed=21, start="2014-06-02")
    reg = R.by_id()
    plays = ["mom_vol_adj", "rsi_pullback"]
    cores = ["core_rsi_tilt"]
    nc = {c: [n for n, _ in R.neighbours(reg[c])] for c in cores}
    npl = {p: [n for n, _ in R.neighbours(reg[p])] for p in plays}
    specs = [{"name": "core_sip+none", "core": "core_sip", "play": None}]
    specs += [{"name": f"{n}+none", "core": n, "play": None} for c in cores for n in [c] + nc[c]]
    specs += [{"name": f"core_sip+{n}", "core": "core_sip", "play": n} for p in plays for n in [p] + npl[p]]
    c2 = dict(cfg)
    c2["backtest"] = dict(cfg["backtest"], start="2015-06-01")
    t_cut = panel.day_index("2017-03-31")

    def picks_for(p):
        runs = Backtester(p, c2).run_many(specs)
        ex = _excess(runs, list(runs), "core_sip+none")
        exc = {k[:-5]: v for k, v in ex.items() if k.endswith("+none")}
        exp = {k[9:]: v for k, v in ex.items() if k.startswith("core_sip+") and k != "core_sip+none"}
        sels = selection_dates(p.dates, decision_days(p, "2015-06-01", None), 2016)
        sels = [s for s in sels if s <= pd.Timestamp(p.dates[t_cut])]
        return run_chooser(exc, nc, exp, npl, sels, {"min_dsr": 0.8}, 1, 2)

    a, b = picks_for(panel), picks_for(poison_after(panel, t_cut))
    assert len(a) == 2
    strip = lambda ps: [(p["date"], p["core"], p["play"], json.dumps(p["core_stats"], sort_keys=True, default=str),
                         json.dumps(p["play_stats"], sort_keys=True, default=str)) for p in ps]
    assert strip(a) == strip(b)


# ------------------------------------------------------------------ pre-registration
def _entry(i, **kw):
    e = {"id": i, "family": "play", "class": "mom_vol_adj", "params": {"top_k": 5, "hold_buffer": 3,
         "rebalance_weeks": 26}, "wiggle": ["top_k"], "hypothesis": "h", "rationale": "r"}
    e.update(kw)
    return e


def test_registry_is_append_only_and_tamper_evident(tmp_path):
    p = tmp_path / "reg.jsonl"
    R.register(_entry("x1"), p, now="2026-01-01T00:00:00")
    R.register(_entry("x2"), p, now="2026-01-02T00:00:00")
    assert R.verify(p)["ok"]
    lines = p.read_text().splitlines()
    rec = json.loads(lines[0])
    rec["params"]["top_k"] = 7                         # quietly re-tune a registered idea
    p.write_text(json.dumps(rec, sort_keys=True) + "\n" + lines[1] + "\n")
    v = R.verify(p)
    assert not v["ok"] and any("edited" in x for x in v["problems"])
    p.write_text(lines[1] + "\n")                      # delete history
    assert not R.verify(p)["ok"]


def test_registry_ids_are_immutable(tmp_path):
    p = tmp_path / "reg.jsonl"
    R.register(_entry("x1"), p)
    R.register(_entry("x1"), p)  # identical: idempotent
    with pytest.raises(R.RegistryError):
        R.register(_entry("x1", params={"top_k": 6, "hold_buffer": 3, "rebalance_weeks": 26}), p)
    with pytest.raises(R.RegistryError):
        R.register(_entry("bad", **{"class": "no_such_strategy"}), p)


def test_registry_flags_tests_before_registration(tmp_path):
    p = tmp_path / "reg.jsonl"
    R.register(_entry("late"), p, now="2026-06-01T00:00:00")
    trials = [{"first_seen": "2026-05-01T00:00:00", "config": {"hypothesis": "late"}}]
    v = R.verify(p, trials=trials)
    assert not v["ok"] and "before it was registered" in v["problems"][0]
    assert not R.verify(p, active=["unregistered_idea"])["ok"]


def test_live_registry_is_valid():
    v = R.verify()
    assert v["ok"], v["problems"]
