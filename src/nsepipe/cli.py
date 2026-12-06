"""nsepipe command line. One command per job.

  nsepipe fetch      download/refresh NSE data + extra feeds, repair gaps, consolidate
  nsepipe analyze    build this week's recommendation (official on the week's last session)
  nsepipe backtest   run the cheat-proof gate; writes reports/backtest_report.md + gate_result.json
  nsepipe report     render reports/latest/recommendation.md and self_review.md
  nsepipe run        fetch + analyze + report (what the scheduler calls 3-4x a day)
  nsepipe selfcheck  run the full test-suite (firewall proofs included)
  nsepipe status     one-screen summary of data, gate and ledger

Hard rule: no command places orders or touches credentials. Output = files on disk.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import subprocess
import sys
import warnings
from pathlib import Path

from . import config as C


def _lock(cfg: C.Config, wait_s: int = 3 * 3600):
    """One run at a time. A run that finds the monthly gate holding the lock WAITS
    (up to 3h) instead of silently skipping its slot."""
    import time
    p = cfg.path("data_dir") / ".nsepipe.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    fh = open(p, "w")
    t0 = time.time()
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except BlockingIOError:
            if time.time() - t0 > wait_s:
                print("another nsepipe job held the lock for 3h; giving up", file=sys.stderr)
                sys.exit(75)
            time.sleep(30)


def main(argv: list[str] | None = None) -> int:
    # numpy's empty-slice / all-NaN warnings are expected on sparse panels; keep the rest visible
    for msg in ("Mean of empty slice", "Degrees of freedom", "All-NaN", "invalid value encountered"):
        warnings.filterwarnings("ignore", message=msg, category=RuntimeWarning)
    ap = argparse.ArgumentParser(prog="nsepipe", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None, help="path to config.yaml")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--repair", action="store_true", help="re-download sessions missing vs the exchange calendar")
    a = sub.add_parser("analyze")
    a.add_argument("--no-news", action="store_true")
    b = sub.add_parser("backtest")
    b.add_argument("--skip-tests", action="store_true", help="skip running the firewall test-suite (not a valid gate)")
    sub.add_parser("report")
    r = sub.add_parser("run")
    r.add_argument("--no-news", action="store_true")
    fl = sub.add_parser("fill", help="record a REAL execution you made on Zerodha (for the slippage audit)")
    fl.add_argument("symbol")
    fl.add_argument("qty", type=int)
    fl.add_argument("price", type=float)
    fl.add_argument("--sell", action="store_true")
    fl.add_argument("--date", default=None, help="YYYY-MM-DD (default today)")
    fl.add_argument("--charges", type=float, default=None, help="actual charges from the contract note")
    fl.add_argument("--note", default="")
    sub.add_parser("audit", help="recommended vs actual fills: slippage and fill rate")
    rg = sub.add_parser("register", help="pre-register hypotheses from a YAML file (append-only)")
    rg.add_argument("file")
    sub.add_parser("registry", help="verify the registry chain and list hypotheses")
    wk = sub.add_parser("worker", help="always-on research worker (fetch, sort, settle, check; never trades)")
    wk.add_argument("--once", default=None, help="run one job now: eod_watch|announcements|disclosures|"
                    "paper_settle|panel_cache|integrity|inbox")
    wk.add_argument("--status", action="store_true", help="show job states and heartbeat")
    sub.add_parser("selfcheck")
    sub.add_parser("status")
    pp = sub.add_parser("paper", help="DRY PAPER RUN for Dynamic Factor Core+ (plan, buy, status, backtest)")
    pp.add_argument("action", choices=["plan", "buy", "status", "backtest", "cpcv", "stress"])
    ic = sub.add_parser("import-cas", help="parse MFCentral/CAMS/KFintech CAS text export")
    ic.add_argument("cas_file", help="path to CAS plain-text file")
    ag = sub.add_parser("agent", help="agent-first JSON interface for Fo (brief, doctor, schema)")
    ag.add_argument("action", choices=["brief", "doctor", "schema"])
    iz = sub.add_parser("import-zerodha", help="import Zerodha Console equity tradebook CSV into ledger/fills.jsonl")
    iz.add_argument("csv_file", help="path to Zerodha tradebook CSV")
    wa = sub.add_parser("weekly-audit", help="run Sunday shadow-vs-live drift, AMFI cross-check, and CPCV audit")
    wa.add_argument("--cached", action="store_true", help="skip live mfapi.in refresh")
    wa.add_argument("--no-amfi", action="store_true", help="skip AMFI NAVAll.txt cross-check")
    pp.add_argument("--cached", action="store_true", help="use cached NAV parquets without hitting mfapi.in")
    pp.add_argument("--note", default="", help="optional note for `paper buy`")
    args = ap.parse_args(argv)
    from .security import assert_read_only_environment
    assert_read_only_environment()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = C.load(args.config)

    if args.cmd == "selfcheck":
        root = C.ROOT
        return subprocess.call([sys.executable, "-m", "pytest", "-q", str(root / "tests")], cwd=root)
    if args.cmd == "status":
        return _status(cfg)
    if args.cmd == "worker":
        from . import worker as Wk
        if args.status:
            st = Wk._load_state(cfg)
            print(json.dumps({"heartbeat_age_min": Wk.heartbeat_age_min(cfg),
                              "jobs": {k: {x: v.get(x) for x in ("last_run", "last_status", "last_ok", "seconds",
                                                                  "consecutive_errors")}
                                       for k, v in st.get("jobs", {}).items()}}, indent=2, default=str))
            return 0
        if args.once:
            print(json.dumps(Wk.run_once(cfg, args.once), indent=2, default=str))
            return 0
        Wk.run_forever(cfg)
        return 0
    if args.cmd == "paper":
        from .factor_core import paper_backtest, paper_buy, paper_plan, paper_status
        refresh = not args.cached
        if args.action == "plan":
            res = paper_plan(cfg, refresh=refresh)
            print(json.dumps({"asof": res["asof"], "regime": res["regime"], "orders": res["orders"],
                              "report": str(cfg.path("reports_dir") / "paper" / "paper_plan.md")}, indent=2, default=str))
        elif args.action == "buy":
            res = paper_buy(cfg, refresh=refresh, note=args.note)
            print(json.dumps(res, indent=2, default=str))
        elif args.action == "status":
            res = paper_status(cfg, refresh=refresh)
            print(json.dumps(res, indent=2, default=str))
        elif args.action == "backtest":
            res = paper_backtest(cfg, refresh=refresh)
            print(json.dumps({k: v for k, v in res.items() if k != "calendar_years"}, indent=2, default=str))
        elif args.action == "cpcv":
            from .factor_core.cpcv import run_factor_cpcv
            from .factor_core.mf_feed import load_factor_panel
            panel = load_factor_panel(cfg, cfg.path("data_dir"), refresh=refresh)
            print(json.dumps(run_factor_cpcv(panel, cfg), indent=2, default=str))
        elif args.action == "stress":
            from .factor_core.allocator import backtest_factor_core
            from .factor_core.macro_risk import monte_carlo_xirr_stress
            from .factor_core.mf_feed import load_factor_panel
            panel = load_factor_panel(cfg, cfg.path("data_dir"), refresh=refresh)
            import pandas as pd
            ret_s = pd.Series(panel.bench, index=panel.dates).resample("W-FRI").last().pct_change().dropna()
            print(json.dumps(monte_carlo_xirr_stress(ret_s, weekly_inr=float(cfg["factor_core"]["weekly_inr"])), indent=2))
        return 0
    if args.cmd == "import-cas":
        from .execution_ops import parse_mfcentral_cas_text
        print(json.dumps(parse_mfcentral_cas_text(Path(args.cas_file).read_text()), indent=2))
        return 0
    if args.cmd == "agent":
        from .agent_api import agent_brief, agent_doctor, agent_schema
        if args.action == "brief":
            print(json.dumps(agent_brief(cfg), indent=2, default=str))
        elif args.action == "doctor":
            print(json.dumps(agent_doctor(cfg), indent=2, default=str))
        elif args.action == "schema":
            print(json.dumps(agent_schema(), indent=2, default=str))
        return 0
    if args.cmd in ("fill", "import-zerodha") and C.is_paper(cfg):
        print("PAPER TRADING mode: real fills are disabled. The pipeline fills every weekly decision on paper "
              "automatically. To go live, YOU must set `trading_mode: live` in config/config.yaml.", file=sys.stderr)
        return 2
    if args.cmd == "import-zerodha":
        from .ledger.zerodha_import import import_zerodha_tradebook
        print(json.dumps(import_zerodha_tradebook(args.csv_file, cfg.path("ledger_dir")), indent=2))
        return 0
    if args.cmd == "weekly-audit":
        from .factor_core.weekly_audit import run_weekly_audit
        res = run_weekly_audit(cfg, refresh=not args.cached, check_amfi=not args.no_amfi)
        print(json.dumps(res, indent=2, default=str))
        return 0
    if args.cmd == "fill":
        import datetime as _dt
        from .ledger.ledger import Ledger, record_fill
        rec = record_fill(Ledger(cfg.path("ledger_dir")), args.date or str(_dt.date.today()), args.symbol,
                          args.qty, args.price, "SELL" if args.sell else "BUY", args.charges, args.note)
        print("recorded", rec)
        return 0
    if args.cmd == "audit":
        from .data.store import load_panel
        from .ledger.ledger import Ledger, fill_audit
        a = fill_audit(Ledger(cfg.path("ledger_dir")), load_panel(cfg.path("data_dir")), cfg)
        print(json.dumps({k: v for k, v in a.items() if k != "rows"}, indent=2, default=str))
        return 0
    if args.cmd in ("register", "registry"):
        from . import registry as R
        from .ledger.ledger import Ledger, _jl_read
        if args.cmd == "register":
            for e in R.register_file(Path(args.file)):
                print(f"registered {e['id']} at {e['registered_at']} hash {e['hash'][:12]}")
        led = Ledger(cfg.path("ledger_dir"))
        print(json.dumps(R.verify(trials=_jl_read(led.trials_p)), indent=2))
        for row in R.summary_table(R.load()):
            print(f"{row['registered_at']}  {row['family']:7s} {row['id']:22s} {'RETRO ' if row['retro'] else ''}{row['hypothesis'][:70]}")
        return 0
    _lk = _lock(cfg)
    from . import pipeline as P
    if args.cmd == "fetch":
        print(json.dumps(P.fetch(cfg, repair=args.repair), indent=2, default=str))
    elif args.cmd == "analyze":
        a = P.analyze(cfg, with_news=not args.no_news)
        print(f"analysis for {a['asof']} ({'official' if a['official'] else 'provisional'}): "
              f"{len(a['orders'])} order(s), hash {a['rec_hash']}")
    elif args.cmd == "backtest":
        res = P.backtest(cfg, run_tests=not args.skip_tests)
        print(f"gate {'PASS' if res['gate_pass'] else 'FAIL'}: core={res['selected']['core']} "
              f"play={res['selected']['play']}  -> {cfg.path('reports_dir') / 'backtest_report.md'}")
        return 0 if res["gate_pass"] else 1
    elif args.cmd == "report":
        print(P.report(cfg))
    elif args.cmd == "run":
        try:
            P.fetch(cfg)
        except Exception as e:  # stale data is still usable; the report flags staleness
            logging.getLogger("nsepipe").error("fetch failed, continuing with cached data: %s", e)
        P.analyze(cfg, with_news=not args.no_news)
        print(P.report(cfg))
    return 0


def _status(cfg: C.Config) -> int:
    from .ledger.ledger import Ledger
    d = cfg.path("data_dir")
    out = {}
    fs = d / "fetch_status.json"
    out["fetch"] = json.loads(fs.read_text()).get("consolidate") if fs.exists() else "never fetched"
    g = cfg.path("reports_dir") / "gate_result.json"
    if g.exists():
        gr = json.loads(g.read_text())
        out["gate"] = {"pass": gr["gate_pass"], "generated": gr["generated"], "selected": gr["selected"]}
    else:
        out["gate"] = "never run"
    led = Ledger(cfg.path("ledger_dir"))
    out["ledger"] = {"official_recommendations": len(led.recommendations()), "runs": len(led.runs()),
                     "trials_ever": led.n_trials()}
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
