"""The cheat-proof backtest gate, v2.

Protocol (every rule pre-registered: candidate rules in the hypothesis registry,
gate rules in config.yaml and in the `chooser_v1` registry entry):

  0. Registry integrity: hash chain intact, every active candidate registered, none
     tested before it was registered (retro entries disclosed).
  1. One lockstep, causal simulation 2013 -> today for every candidate AND every
     +/-20% parameter neighbour (core candidates alone; play candidates on core_sip).
  2. Nested walk-forward chooser (engine/chooser.py): each January from 2016 it
     picks core and play using only data up to that day (excess > 0, Deflated
     Sharpe >= 0.80, flat under +/-20% wiggles), else the base.
  3. Outer loop: simulate the portfolio that follows those yearly picks and compare
     it with core_sip over the chooser's own out-of-sample years.
  4. ADOPT the chooser's current pick only if its out-of-sample record beats
     core_sip after costs (excess XIRR > 0), the Deflated Sharpe of its weekly
     excess >= adopt_min_dsr (N = chooser hypotheses ever registered) and the
     stationary-bootstrap p-value of that excess <= adopt_max_p. Otherwise core_sip
     with play disabled.
  5. core_sip must track the index (OOS XIRR within tolerance), decisions must be
     deterministic, and the firewall test-suite must pass.
The v1 single-split table (select on 2013-19, check 2020+) is still reported.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

from .. import metrics as M
from .. import registry as R
from ..config import ROOT, Config, deep_merge
from ..data.store import Panel
from ..labels.forward import buy_outcomes
from .backtest import Backtester, BacktestResult, decision_days
from .chooser import run_chooser, schedule_from_picks, selection_dates

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ helpers
def _weekly_twr(r: BacktestResult, which: str = "value") -> pd.Series:
    v = {"value": r.values, "bench": r.bench_values, "bench_tri": r.bench_tri_values}[which]
    tw = M.twr_series(v, r.flows)
    tw[0] = np.nan
    return M.weekly_returns(r.dates, M.nav_from_returns(tw))


def seg(r: BacktestResult, start, end, which: str = "value") -> dict:
    v = {"value": r.values, "bench": r.bench_values, "bench_tri": r.bench_tri_values}[which]
    return M.segment_stats(r.dates, v, r.flows, start, end).as_dict()


def turnover(r: BacktestResult) -> dict:
    df = pd.DataFrame([asdict(t) for t in r.trades if t.qty != 0])
    years = (pd.Timestamp(r.dates[-1]) - pd.Timestamp(r.dates[0])).days / 365.25
    avg_val = float(np.mean(r.values[r.values > 0])) if (r.values > 0).any() else float("nan")
    if df.empty:
        return {"sell_turnover_annual": 0.0, "n_buys": 0, "n_sells": 0, "charges": r.total_charges,
                "charges_pct_of_contrib": float(r.total_charges / max(1.0, r.flows.sum()))}
    sells = df[df["qty"] < 0]
    return {"sell_turnover_annual": float(sells["value"].sum() / years / avg_val),
            "n_buys": int((df["qty"] > 0).sum()), "n_sells": int(len(sells)),
            "charges": float(r.total_charges),
            "charges_pct_of_contrib": float(r.total_charges / max(1.0, r.flows.sum()))}


def hit_rate(r: BacktestResult, start=None, end=None) -> float:
    a, b = _weekly_twr(r), _weekly_twr(r, "bench_tri")
    df = pd.concat([a, b], axis=1, keys=["s", "b"]).dropna()
    if start is not None:
        df = df[df.index >= pd.Timestamp(start)]
    if end is not None:
        df = df[df.index <= pd.Timestamp(end)]
    return float((df["s"] > df["b"]).mean()) if len(df) else float("nan")


def calendar_years(r: BacktestResult) -> pd.DataFrame:
    s, b = _weekly_twr(r), _weekly_twr(r, "bench_tri")
    df = pd.concat([s, b], axis=1, keys=["strategy", "nifty50_tri"]).dropna()
    yr = (1 + df).groupby(df.index.year).prod() - 1
    yr["excess"] = yr["strategy"] - yr["nifty50_tri"]
    return yr


def mf_benchmark(r: BacktestResult, data_dir: Path, code: int, start=None, end=None) -> dict:
    p = Path(data_dir) / "raw" / "extras" / f"mf_{code}.parquet"
    if not p.exists():
        return {}
    nav = pd.read_parquet(p).set_index("date")["nav"]
    d = pd.DatetimeIndex(r.dates)
    navs = nav.reindex(d, method="ffill").to_numpy()
    if np.isnan(navs).mean() > 0.2:
        return {}
    units = np.cumsum(np.where(np.isnan(navs), 0, r.flows / np.where(np.isnan(navs), 1, navs)))
    vals = units * navs
    return M.segment_stats(r.dates, np.nan_to_num(vals), r.flows, start, end).as_dict()


def run_firewall_tests() -> dict:
    cmd = [sys.executable, "-m", "pytest", "-q", "-x", str(ROOT / "tests" / "test_firewall.py"),
           str(ROOT / "tests" / "test_chooser.py"), "-p", "no:cacheprovider"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, timeout=7200)
        tail = (out.stdout or "").strip().splitlines()[-1:] or [""]
        return {"passed": out.returncode == 0, "summary": tail[0], "returncode": out.returncode}
    except Exception as e:  # pragma: no cover
        return {"passed": False, "summary": f"could not run: {e}"}


def _excess(runs: dict[str, BacktestResult], names: list[str], base: str) -> dict[str, pd.Series]:
    b = _weekly_twr(runs[base])
    out = {}
    for n in names:
        w = _weekly_twr(runs[n])
        out[n] = (w - b).dropna()
    return out


# ------------------------------------------------------------------ gate
def run_gate(panel: Panel, cfg: dict, out_dir: Path, run_tests: bool = True, data_dir: Path | None = None,
             n_play_trials_total: int | None = None, trials: list[dict] | None = None,
             sr_history: dict[str, list[float]] | None = None) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    g, btc = cfg["gate"], cfg["backtest"]
    is_start, is_end, oos_start = btc["start"], btc["is_end"], btc["oos_start"]
    end = btc.get("end")
    reg = R.by_id()
    st_cfg = cfg["strategies"]
    cores, plays = list(st_cfg["active_core"]), list(st_cfg["active_play"])
    chooser_id = st_cfg.get("chooser", "chooser_v1")
    chooser = reg[chooser_id]["params"]
    reg_check = R.verify(trials=trials, active=cores + plays + [chooser_id])
    ecfg = R.strategy_cfg(cfg, with_neighbours=True)
    neigh_core = {c: [n for n, _ in R.neighbours(reg[c], chooser["flat_frac"])] for c in cores}
    neigh_play = {p: [n for n, _ in R.neighbours(reg[p], chooser["flat_frac"])] for p in plays}
    # rebalance-phase variants (execution timing, not separate hypotheses)
    n_ph = int(chooser.get("phases", 1))
    phase_names: dict[str, list[str]] = {p: [] for p in plays}
    pc = dict(ecfg["strategies"]["play_candidates"])
    for p in plays:
        rw = reg[p]["params"].get("rebalance_weeks")
        if n_ph > 1 and rw:
            for k in range(1, n_ph):
                ph = 1 + int(round(k * rw / n_ph))
                nm = f"{p}@phase{ph}"
                pc[nm] = {**R.candidate_params(reg[p]), "rebalance_phase": ph}
                phase_names[p].append(nm)
    ecfg = Config(deep_merge(ecfg, {"strategies": {"play_candidates": pc}}))
    sr_history = sr_history or {}

    # ---------------- 1. lockstep simulation of every candidate + neighbour
    specs = []
    for c in cores:
        for n in [c] + neigh_core[c]:
            specs.append({"name": f"{n}+none", "core": n, "play": None, "cfg": ecfg})
    for p in plays:
        for n in [p] + neigh_play[p] + phase_names[p]:
            specs.append({"name": f"core_sip+{n}", "core": "core_sip", "play": n, "cfg": ecfg})
    log.info("gate: simulating %d strategies in lockstep", len(specs))
    t0 = dt.datetime.now()
    bt = Backtester(panel, ecfg)
    runs = bt.run_many(specs)
    log.info("gate: simulations done in %s", dt.datetime.now() - t0)
    base = runs["core_sip+none"]

    summary: dict[str, dict] = {}

    def record(name: str) -> None:
        r = runs[name]
        summary[name] = {"is": seg(r, is_start, is_end), "oos": seg(r, oos_start, end), "full": seg(r, None, None),
                         "turnover": turnover(r), "hit_rate_weekly_vs_tri": hit_rate(r),
                         "hit_rate_oos": hit_rate(r, oos_start, end), "decision_hash": r.decision_hash}

    centres = [f"{c}+none" for c in cores] + [f"core_sip+{p}" for p in plays]
    for n in centres:
        record(n)
    bench = {k: seg(base, *w, "bench_tri") for k, w in
             {"is": (is_start, is_end), "oos": (oos_start, end), "full": (None, None)}.items()}
    bench_price = {k: seg(base, *w, "bench") for k, w in
                   {"is": (is_start, is_end), "oos": (oos_start, end), "full": (None, None)}.items()}
    code = cfg["instruments"].get("index_fund_mf_code")
    dd = data_dir or Path(cfg["paths"]["data_dir"])
    bench_fund = {k: mf_benchmark(base, dd, code, *w) for k, w in
                  {"is": (is_start, is_end), "oos": (oos_start, end), "full": (None, None)}.items()} if code else {}

    # ---------------- excess series (vs core_sip) for centres and neighbours
    core_names = {c: f"{c}+none" for c in cores}
    play_names = {p: f"core_sip+{p}" for p in plays}
    ex_all = _excess(runs, list(runs), "core_sip+none")
    ex_core = {c: ex_all[f"{c}+none"] for c in cores}
    ex_core.update({n: ex_all[f"{n}+none"] for c in cores for n in neigh_core[c]})
    # centre excess = average over rebalance phases (removes calendar luck)
    ex_play = {}
    phase_spread = {}
    for p in plays:
        series = [ex_all[f"core_sip+{n}"] for n in [p] + phase_names[p]]
        dfp = pd.concat(series, axis=1).dropna()
        ex_play[p] = dfp.mean(axis=1)
        ann = dfp.mean() * 52
        phase_spread[p] = {"min": float(ann.min()), "max": float(ann.max()), "n_phases": int(len(series))}
    ex_play.update({n: ex_all[f"core_sip+{n}"] for p in plays for n in neigh_play[p]})
    # Every active candidate counts (no "diagnostic" exclusions: dropping the worst trial from the
    # luck correction is exactly the pruning loophole the advisor flagged, A3).
    eval_plays = list(plays)
    neigh_play_eval = {p: neigh_play[p] for p in eval_plays}
    neigh_core_x = {c: neigh_core[c] for c in cores if c != "core_sip"}
    n_core_tot, n_play_tot = len(neigh_core_x), max(len(eval_plays), int(n_play_trials_total or 0))

    # ---------------- 2. nested walk-forward chooser
    ddays = decision_days(panel, btc["start"], end)
    sels = selection_dates(panel.dates, ddays, int(chooser["first_selection_year"]))
    picks = run_chooser(ex_core, neigh_core_x, ex_play, neigh_play_eval, sels, chooser, n_core_tot, n_play_tot)
    now_pick = run_chooser(ex_core, neigh_core_x, ex_play, neigh_play_eval, [pd.Timestamp(panel.dates[-1])], chooser,
                           n_core_tot, n_play_tot)[0]
    full_stats = {"core": now_pick["core_stats"], "play": now_pick["play_stats"]}

    # ---------------- 3. outer loop: follow the chooser's picks
    sched = schedule_from_picks(picks)
    outer_start = sels[0] if sels else pd.Timestamp(oos_start)
    meta = bt.run_many([{"name": "chooser_v1 (walk-forward)", "core": "core_sip", "play": None, "cfg": ecfg,
                         "schedule": sched}])["chooser_v1 (walk-forward)"]
    runs[meta.name] = meta
    summary[meta.name] = {"is": seg(meta, is_start, is_end), "oos": seg(meta, oos_start, end),
                          "full": seg(meta, None, None), "outer": seg(meta, outer_start, end),
                          "turnover": turnover(meta), "hit_rate_weekly_vs_tri": hit_rate(meta),
                          "hit_rate_oos": hit_rate(meta, oos_start, end), "decision_hash": meta.decision_hash}
    base_outer = seg(base, outer_start, end)
    mx = (_weekly_twr(meta) - _weekly_twr(base)).dropna()
    mx = mx[mx.index >= outer_start]
    n_chooser = sum(1 for e in reg.values() if e["family"] == "chooser")
    meta_dsr = M.deflated_sharpe(mx.to_numpy(), [float(mx.mean() / mx.std(ddof=1))] if mx.std(ddof=1) > 0 else [],
                                 n_chooser, extra_srs=sr_history.get("chooser", [])) if len(mx) > 10 \
        else {"dsr": float("nan")}
    # Hansen SPA over every weekly series simulated (centres, neighbours, phases, chooser) vs core_sip
    bw = _weekly_twr(base)
    others = [n for n in runs if n != "core_sip+none"]
    mat = pd.concat([bw] + [_weekly_twr(runs[n]) for n in others], axis=1).dropna()
    spa = M.hansen_spa(mat.iloc[:, 0].to_numpy(), mat.iloc[:, 1:].to_numpy())
    # forward shadow book: each centre from the first decision AFTER its registration
    fwd = forward_shadow(panel, ecfg, bt, reg, cores, plays)
    boot = M.stationary_bootstrap_pvalue(mx.to_numpy(), n_boot=int(g.get("bootstrap_samples", 5000)))
    excess_xirr = summary[meta.name]["outer"]["xirr"] - base_outer["xirr"]
    deviated = any(p["core"] != "core_sip" or p["play"] is not None for p in picks)
    spa_max = chooser.get("spa_max_p")
    min_fw = int(chooser.get("min_forward_weeks", 0))
    pick_ids = [x for x in (now_pick["core"], now_pick["play"]) if x and x != "core_sip"]
    fw_ok = all(fwd.get(i, {}).get("weeks", 0) >= min_fw and fwd.get(i, {}).get("ann_excess", -1) > 0
                for i in pick_ids) if min_fw else True
    adopt_checks = {
        "chooser_ever_deviated_from_base": bool(deviated),
        "outer_excess_xirr_positive": bool(np.isfinite(excess_xirr) and excess_xirr > 0),
        "outer_dsr_ok": bool(np.isfinite(meta_dsr.get("dsr", np.nan)) and meta_dsr["dsr"] >= float(chooser["adopt_min_dsr"])),
        "bootstrap_p_ok": bool(np.isfinite(boot.get("p", np.nan)) and boot["p"] <= float(chooser["adopt_max_p"])),
    }
    if spa_max is not None:
        adopt_checks["spa_ok"] = bool(spa.get("consistent", 1.0) <= float(spa_max))
    if min_fw:
        adopt_checks[f"forward_record_{min_fw}w_ok"] = bool(fw_ok and bool(pick_ids))
    adopted = all(adopt_checks.values())
    core_sel = now_pick["core"] if adopted else "core_sip"
    play_sel = now_pick["play"] if adopted else None

    # ---------------- v1 transparency table: single split, select on IS
    tol = float(g["core_match_tolerance"])
    sip_oos = summary["core_sip+none"]["oos"]["xirr"]
    core_sip_ok = sip_oos >= bench["oos"]["xirr"] - tol
    v1_play = {}
    trial_srs = [float(ex_play[p].mean() / ex_play[p].std(ddof=1)) for p in eval_plays]
    for p in plays:
        sm = summary[play_names[p]]
        bo = buy_outcomes(panel, runs[play_names[p]].trades)
        v1_play[p] = {"is_xirr": sm["is"]["xirr"], "oos_xirr": sm["oos"]["xirr"],
                      "beats_core_is": bool(sm["is"]["xirr"] > summary["core_sip+none"]["is"]["xirr"]),
                      "beats_core_oos": bool(sm["oos"]["xirr"] > sip_oos),
                      "dsr": M.deflated_sharpe(ex_play[p].to_numpy(), trial_srs, n_play_tot,
                                               extra_srs=sr_history.get("play", [])),
                      "phase_spread_ann_excess": phase_spread[p],
                      "excess_ann_mean": float(ex_play[p].mean() * 52),
                      "buy_hit_rate_26w": float(bo["beat"].mean()) if len(bo) else float("nan"),
                      "flat_full_sample": full_stats["play"].get(p, {}).get("flat", False),
                      "flat_reason": full_stats["play"].get(p, {}).get("flat_reason", "diagnostic decoy excluded from chooser")}
        summary[play_names[p]]["play_buy_hit_rate_26w"] = v1_play[p]["buy_hit_rate_26w"]
    fam = pd.concat([_weekly_twr(base)] + [_weekly_twr(runs[play_names[p]]) for p in plays], axis=1).dropna().to_numpy()
    pbo_play = M.pbo_cscv(fam)
    allm = pd.concat([_weekly_twr(runs[n]) for n in centres], axis=1).dropna().to_numpy()
    pbo_all = M.pbo_cscv(allm)

    # ---------------- 4. robustness of the FINAL configuration
    final_spec = ({"name": "final", "core": "core_sip", "play": None, "cfg": ecfg, "schedule": sched}
                  if adopted else {"name": "final", "core": core_sel, "play": play_sel, "cfg": ecfg})
    stress_cfg = Config(deep_merge(ecfg, {"costs": {
        "slippage_bps": float(cfg["costs"]["slippage_bps"]) * 3,
        "etf_slippage_bps": float(cfg["costs"]["etf_slippage_bps"]) * 3,
        "dp_charge_per_scrip": float(cfg["costs"]["dp_charge_per_scrip"]) * 2}}))
    rob = bt.run_many([dict(final_spec, name="final"), dict(final_spec, name="again"),
                       dict(final_spec, name="stress", cfg=stress_cfg),
                       dict(final_spec, name="fresh", start=oos_start)])
    final = rob["final"]
    robustness = {
        "cost_stress": {"full": seg(rob["stress"], None, None), "oos": seg(rob["stress"], oos_start, end),
                        "charges": rob["stress"].total_charges},
        "fresh_start_oos": {"strategy": seg(rob["fresh"], None, None),
                            "nifty50_tri": seg(rob["fresh"], None, None, "bench_tri")},
        "determinism": {"identical_decisions": rob["again"].decision_hash == final.decision_hash,
                        "hash": final.decision_hash},
    }
    tests = run_firewall_tests() if run_tests and g.get("require_firewall_tests", True) else \
        {"passed": None, "summary": "skipped"}
    gate_pass = bool(core_sip_ok and robustness["determinism"]["identical_decisions"]
                     and tests["passed"] is not False and reg_check["ok"])

    picks_out = [{k: (str(v.date()) if k == "date" else v) for k, v in p.items() if not k.endswith("_stats")}
                 for p in picks]
    flat_tbl = {fam: {k: {kk: v[kk] for kk in ("ann_excess", "dsr", "flat", "flat_reason", "eligible", "reason",
                                                 "neighbours")}
                      for k, v in full_stats[fam].items()} for fam in ("core", "play")}
    result = {
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "data_last_day": str(pd.Timestamp(panel.dates[-1]).date()),
        "windows": {"is": [str(is_start), str(is_end)], "oos": [str(oos_start), str(end or panel.dates[-1])],
                    "chooser_outer": [str(outer_start.date()), str(pd.Timestamp(panel.dates[-1]).date())]},
        "selected": {"core": core_sel, "play": play_sel},
        "gate_pass": gate_pass,
        "registry": reg_check,
        "chooser": {"id": chooser_id, "params": chooser, "picks": picks_out,
                    "now_pick": {"core": now_pick["core"], "play": now_pick["play"],
                                 "core_reason": now_pick["core_reason"], "play_reason": now_pick["play_reason"]},
                    "outer": {"chooser": summary[meta.name]["outer"], "core_sip": base_outer,
                              "excess_xirr": excess_xirr, "dsr": meta_dsr, "bootstrap": boot},
                    "adopt_checks": adopt_checks, "adopted": adopted, "spa": spa},
        "forward_shadow": fwd,
        "trial_sharpes": {"play": {p: float(ex_play[p].mean() / ex_play[p].std(ddof=1)) for p in plays},
                          "core": {c: float(ex_core[c].mean() / ex_core[c].std(ddof=1)) for c in cores
                                   if c != "core_sip" and ex_core[c].std(ddof=1) > 0},
                          "chooser": float(mx.mean() / mx.std(ddof=1)) if len(mx) > 2 and mx.std(ddof=1) > 0 else None},
        "flatness_full_sample": flat_tbl,
        "verdict": {"core": {"core_sip_matches_index": {"pass": bool(core_sip_ok), "oos_xirr": sip_oos,
                                                         "bench_oos_xirr": bench["oos"]["xirr"], "tolerance": tol},
                             "selected": core_sel},
                    "play": {"selected": play_sel, "candidates": v1_play, "pbo_play_family": pbo_play,
                             "pbo_all_trials": pbo_all}},
        "benchmark_nifty50_tri": bench, "benchmark_nifty50_price": bench_price, "benchmark_index_fund": bench_fund,
        "runs": summary,
        "n_simulations": len(specs) + 5, "n_trials": len(centres),
        "calendar_years": calendar_years(final).round(4).reset_index().rename(columns={"index": "year"}).to_dict("records"),
        "robustness": robustness, "firewall_tests": tests,
        "config_digest": cfg.digest() if hasattr(cfg, "digest") else None,
    }
    (out_dir / "gate_result.json").write_text(json.dumps(result, indent=2, default=_json_default))
    eq = pd.DataFrame({n: pd.Series(runs[n].values, index=pd.DatetimeIndex(runs[n].dates))
                       for n in centres + [meta.name]})
    eq["nifty50_tri_same_flows"] = pd.Series(base.bench_tri_values, index=pd.DatetimeIndex(base.dates))
    eq.to_csv(out_dir / "backtest_equity_curves.csv")
    pd.DataFrame([asdict(t) for t in final.trades]).to_csv(out_dir / "backtest_trades_final.csv", index=False)
    return result


def forward_shadow(panel: Panel, ecfg: dict, bt: Backtester, reg: dict, cores: list[str], plays: list[str]) -> dict:
    """The only truly out-of-sample evidence: each candidate simulated from the first
    decision after it was registered, against core_sip over the same weeks."""
    out = {}
    specs, starts = [], {}
    for i in cores + plays:
        if i == "core_sip":
            continue
        reg_day = pd.Timestamp(reg[i]["registered_at"]).normalize() + pd.Timedelta(days=1)
        try:
            dd = decision_days(panel, reg_day, None)
        except Exception:
            dd = []
        if len(dd) < 2:
            out[i] = {"registered": reg[i]["registered_at"][:10], "weeks": 0, "ann_excess": None}
            continue
        st = str(pd.Timestamp(panel.dates[dd[0]]).date())
        starts[i] = st
        core, play = (i, None) if i in cores else ("core_sip", i)
        specs += [{"name": f"fwd:{i}", "core": core, "play": play, "start": st, "cfg": ecfg},
                  {"name": f"fwd-base:{i}", "core": "core_sip", "play": None, "start": st, "cfg": ecfg}]
    if specs:
        res = bt.run_many(specs)
        for i, st in starts.items():
            a, b = _weekly_twr(res[f"fwd:{i}"]), _weekly_twr(res[f"fwd-base:{i}"])
            e = (a - b).dropna()
            out[i] = {"registered": reg[i]["registered_at"][:10], "from": st, "weeks": int(len(e)),
                      "ann_excess": float(e.mean() * 52) if len(e) else None}
    return out


def _json_default(o):
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (dt.date, pd.Timestamp)):
        return str(o)
    return str(o)
