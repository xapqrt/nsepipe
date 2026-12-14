"""Always-on research worker: keeps the VM busy doing useful, safe legwork between the
four scheduled runs, so each run (and the agent behind it) starts from fresh, sorted data.

Design rules
  * Research-only like everything else: no orders, no credentials (air-gap checked).
  * Never competes with scheduled runs: jobs that touch shared data take the pipeline
    lock NON-blocking and simply skip if a run holds it.
  * No continuous backtesting: re-running strategy tests all day is data snooping. The
    worker fetches, cleans, sorts, settles and checks; selection stays with the gate.
  * Every job is idempotent, time-boxed and logged to data/worker_state.json; a heartbeat
    in data/worker_heartbeat.json lets the self-review flag a dead worker.

Output for agents: reports/agent_inbox/latest.json and latest.md (one sorted digest).
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import logging
import os
import signal
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd

from . import config as C

log = logging.getLogger("nsepipe.worker")
IST = ZoneInfo("Asia/Kolkata")


def now_ist() -> dt.datetime:
    return dt.datetime.now(IST)


# ------------------------------------------------------------------ scheduling
@dataclass
class Job:
    name: str
    fn: Callable[[C.Config], dict]
    every_min: int
    window: Callable[[dt.datetime], bool]   # IST time -> allowed now?
    needs_lock: bool = False


def weekdays(start: str, end: str) -> Callable[[dt.datetime], bool]:
    a, b = dt.time.fromisoformat(start), dt.time.fromisoformat(end)
    return lambda t: t.weekday() < 5 and a <= t.time() <= b


def daily(start: str, end: str) -> Callable[[dt.datetime], bool]:
    a, b = dt.time.fromisoformat(start), dt.time.fromisoformat(end)
    return lambda t: a <= t.time() <= b


def always(_t: dt.datetime) -> bool:
    return True


def is_due(job: Job, last_run_iso: str | None, now: dt.datetime) -> bool:
    if not job.window(now):
        return False
    if not last_run_iso:
        return True
    last = dt.datetime.fromisoformat(last_run_iso)
    if last.tzinfo is None:
        last = last.replace(tzinfo=IST)
    return (now - last).total_seconds() >= job.every_min * 60


class _TryLock:
    """Non-blocking share of the pipeline lock: skip the job if a scheduled run holds it."""

    def __init__(self, cfg: C.Config):
        self.p = cfg.path("data_dir") / ".nsepipe.lock"
        self.fh = None

    def __enter__(self) -> bool:
        self.p.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.p, "w")
        try:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False

    def __exit__(self, *a):
        if self.fh:
            try:
                fcntl.flock(self.fh, fcntl.LOCK_UN)
            finally:
                self.fh.close()


# ------------------------------------------------------------------ helpers
def _inbox(cfg: C.Config) -> Path:
    p = cfg.path("data_dir") / "inbox"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _write_atomic(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(p)


def _focus(cfg: C.Config) -> tuple[list[str], list[str], dict[str, str]]:
    """(held, universe, names) from the latest analysis + equity list."""
    held, univ = [], []
    a = cfg.path("reports_dir") / "latest" / "analysis.json"
    if a.exists():
        an = json.loads(a.read_text())
        held = [h["symbol"] for h in an.get("holdings", []) if h.get("symbol")]
        univ = [w["symbol"] for w in an.get("watchlist", [])]
    u = _inbox(cfg) / "universe.json"
    if u.exists():
        univ = list(dict.fromkeys(univ + json.loads(u.read_text()).get("symbols", [])))
    names = {}
    eq = cfg.path("data_dir") / "raw" / "extras" / "EQUITY_L.csv"
    if eq.exists():
        df = pd.read_csv(eq, dtype=str)
        df.columns = [c.strip() for c in df.columns]
        names = dict(zip(df["SYMBOL"].str.strip(), df["NAME OF COMPANY"].str.strip()))
    return held, univ, names


# ------------------------------------------------------------------ jobs
def job_eod_watch(cfg: C.Config) -> dict:
    """Grab today's bhavcopy, index file and delivery file as soon as NSE publishes them,
    then consolidate and rebuild the panel cache (so the 21:30 run is instant)."""
    from .data.bhavcopy import EodFetcher
    from .data.disclosures import fetch_delivery
    from .data.store import consolidate
    d = cfg.path("data_dir")
    today = now_ist().date()
    fe = EodFetcher(d / "raw", workers=2)
    have = (d / "raw" / "bhav" / str(today.year) / f"{today:%Y%m%d}.parquet").exists()
    if have:
        return {"status": "already have today", "date": str(today)}
    st = fe.run(today, today)
    got = (d / "raw" / "bhav" / str(today.year) / f"{today:%Y%m%d}.parquet").exists()
    if not got:
        return {"status": "not published yet", "fetch": st}
    fetch_delivery(d / "raw", [today])
    consolidate(d, include_sme=bool(cfg["fetch"].get("include_sme", False)))
    job_panel_cache(cfg)
    return {"status": "new session ingested", "date": str(today), "fetch": st}


def job_panel_cache(cfg: C.Config) -> dict:
    """Pre-build the memory-mapped panel; also publish the current liquid universe."""
    from .data.store import load_panel
    from .engine.viewbuilder import build_view
    from .signals.screens import UniverseSpec, universe
    t0 = time.time()
    p = load_panel(cfg.path("data_dir"))
    v = build_view(p, p.n_days - 1, int(cfg["backtest"]["lookback_days"]))
    cols = universe(v, UniverseSpec.from_cfg(cfg["universe"]))
    _write_atomic(_inbox(cfg) / "universe.json", json.dumps(
        {"asof": str(v.asof), "symbols": [str(x) for x in v.symbols[cols]]}))
    return {"status": "ok", "seconds": round(time.time() - t0, 1), "sessions": int(p.n_days),
            "last_day": str(pd.Timestamp(p.dates[-1]).date())}


def job_announcements(cfg: C.Config) -> dict:
    """NSE announcements + market feeds + Google News for held and top names: sanitised,
    deduplicated, scored (fast lexicon), sorted, appended to today's inbox file."""
    from .news.feeds import fetch_all
    from .news.score import lexicon_sentiment, relevance
    from .security import sanitize_untrusted_text
    held, univ, names = _focus(cfg)
    focus = [s for s in dict.fromkeys(held + univ) if s in names]
    queries = {s: f"{names[s].replace('Limited', '').strip()} share" for s in focus[:25]}  # polite cap
    items = fetch_all(list(cfg["news"]["feeds"]), queries, float(cfg["news"]["max_age_hours"]), delay=0.5)
    day = now_ist().date()
    out_p = _inbox(cfg) / "news" / f"{day}.jsonl"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    if out_p.exists():
        seen = {json.loads(x)["key"] for x in out_p.read_text().splitlines() if x.strip()}
    new = 0
    low_quality = ("facebook", "instagram", "youtube", "x.com", "twitter", "reddit")
    with open(out_p, "a") as fh:
        for it in items:
            if any(q in f"{it.source} {it.title[-40:]}".lower() for q in low_quality):
                continue
            title, inj = sanitize_untrusted_text(it.title, 300)
            summ, inj2 = sanitize_untrusted_text(it.summary, 500)
            it.title, it.summary = title, summ
            hits = [(s, relevance(it, s, names[s])) for s in focus]
            hits = [(s, r) for s, r in hits if r >= 0.6]
            if not hits or it.key() in seen:
                continue
            sent, red = lexicon_sentiment(f"{title}. {summ}")
            for s, r in hits:
                rec = {"key": it.key(), "symbol": s, "held": s in held, "title": title, "source": it.source,
                       "published": it.published.isoformat(timespec="minutes"), "relevance": round(r, 2),
                       "sentiment": round(sent, 2), "red_flag": red, "injection_stripped": bool(inj or inj2),
                       "link": it.link}
                fh.write(json.dumps(rec) + "\n")
                new += 1
            seen.add(it.key())
    return {"status": "ok", "items_seen": len(items), "new_relevant": new, "focus": len(focus)}


def job_disclosures(cfg: C.Config) -> dict:
    """Refresh this month's insider/SAST/bulk/block disclosures and keep the last 3 days
    for the liquid universe + holdings, sorted by size."""
    from .data.disclosures import fetch_disclosures, load_disclosures
    d = cfg.path("data_dir")
    st = fetch_disclosures(d / "raw", refresh_recent_months=1, delay=1.0)
    held, univ, _ = _focus(cfg)
    focus = set(held) | set(univ)
    since = pd.Timestamp(now_ist().date()) - pd.Timedelta(days=3)
    out = {}
    for kind in ("insider", "sast", "bulk", "block"):
        x = load_disclosures(d, kind)
        if x.empty:
            continue
        x = x[(x["avail_date"] >= since) & x["symbol"].isin(focus)]
        if kind in ("bulk", "block"):
            x = x.assign(value_cr=(x["qty"] * x["price"] / 1e7).round(2)).sort_values("value_cr", ascending=False)
        elif kind == "insider":
            x = x.assign(value_cr=(x["value"] / 1e7).round(2)).sort_values("value_cr", ascending=False)
        out[kind] = json.loads(x.head(30).to_json(orient="records", date_format="iso"))
    _write_atomic(_inbox(cfg) / "disclosures.json", json.dumps({"asof": now_ist().isoformat(timespec="minutes"),
                                                                 "items": out}, indent=1))
    return {"status": "ok", "fetch": st, "kept": {k: len(v) for k, v in out.items()}}


def job_paper_settle(cfg: C.Config) -> dict:
    """Settle pending Factor Core+ paper orders once their NAV is published."""
    from .factor_core.mf_feed import load_factor_panel
    from .factor_core.paper import _paper_ledger_path, _settle_pending
    lp = _paper_ledger_path(cfg)
    if not lp.exists():
        return {"status": "no paper ledger yet"}
    panel = load_factor_panel(cfg, cfg.path("data_dir"), refresh=True)
    return {"status": "ok", "settled": _settle_pending(lp, panel)}


def job_factor_paper_buy(cfg: C.Config) -> dict:
    """Log this week's Factor Core+ paper orders (dynamic, static, shadow Nifty 50). Idempotent: one
    per W-FRI week; settles at the next published NAV. Halts quietly if the circuit breaker trips."""
    from .factor_core.paper import paper_buy, paper_status
    try:
        res = paper_buy(cfg, note="auto: always-on worker")
    except RuntimeError as e:  # circuit breaker
        return {"status": f"halted: {e}"[:300]}
    st = paper_status(cfg, refresh=False)
    return {"status": "already logged this week" if res.get("already_logged") else "paper orders logged",
            "week": res.get("week"), "weeks_of_record": st.get("weeks_of_forward_record")}


def job_integrity(cfg: C.Config) -> dict:
    """Nightly: missing-session detector on the full history, registry chain, Merkle root,
    data freshness and disk space."""
    import shutil
    from . import registry as R
    from .data.qa import missing_sessions_by_prevclose
    from .merkle import compute_ledger_merkle_root
    d = cfg.path("data_dir")
    res: dict = {}
    pp = d / "panel" / "prices.parquet"
    if pp.exists():
        pr = pd.read_parquet(pp, columns=["date", "symbol", "series", "close", "prevclose"])
        res["missing_sessions"] = [[str(a), str(b), round(s, 2)] for a, b, s in missing_sessions_by_prevclose(pr)]
        res["last_session"] = str(pr["date"].max().date())
    v = R.verify()
    res["registry_ok"], res["registry_problems"] = v["ok"], v["problems"]
    res["merkle_root"] = compute_ledger_merkle_root(cfg.path("ledger_dir"), R.REGISTRY)["merkle_root"]
    du = shutil.disk_usage(d)
    res["disk_free_gb"] = round(du.free / 1e9, 1)
    res["ok"] = bool(v["ok"] and not res.get("missing_sessions") and du.free > 2e9)
    _write_atomic(_inbox(cfg) / "integrity.json", json.dumps(res, indent=1))
    return res


def job_inbox(cfg: C.Config) -> dict:
    """One sorted digest for the scheduled agents: critical items first, then holdings,
    then universe events, feed freshness and suggested next actions."""
    ib = _inbox(cfg)
    state = _load_state(cfg)
    held, univ, _ = _focus(cfg)
    critical, holdings, universe_ev, actions = [], [], [], []
    integ = json.loads((ib / "integrity.json").read_text()) if (ib / "integrity.json").exists() else {}
    if integ and not integ.get("ok", True):
        critical.append({"what": "integrity check failed", "detail": {k: integ.get(k) for k in
                         ("missing_sessions", "registry_problems", "disk_free_gb")}})
        actions.append("nsepipe fetch --repair && nsepipe agent doctor")
    for name, j in state.get("jobs", {}).items():
        if j.get("consecutive_errors", 0) >= 3:
            critical.append({"what": f"worker job '{name}' failing", "detail": j.get("last_error", "")[:300]})
    news = []
    for f in sorted((ib / "news").glob("*.jsonl"))[-2:]:
        news += [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
    for n in news:
        if n.get("held") and (n.get("red_flag") or n.get("sentiment", 0) <= -0.5):
            critical.append({"what": f"negative news on holding {n['symbol']}", "detail": n["title"], "link": n["link"]})
    news.sort(key=lambda n: n.get("published", ""), reverse=True)          # newest first ...
    news.sort(key=lambda n: (not n.get("held"), not n.get("red_flag"), -abs(n.get("sentiment", 0))))  # ... stable
    holdings = [n for n in news if n.get("held")][:20]
    disc = json.loads((ib / "disclosures.json").read_text()).get("items", {}) if (ib / "disclosures.json").exists() else {}
    for kind, rows in disc.items():
        for r in rows[:10]:
            ev = {"kind": kind, "symbol": r.get("symbol"), "value_cr": r.get("value_cr"),
                  "detail": r.get("client") or r.get("acquirer") or r.get("category") or "", "held": r.get("symbol") in held}
            (holdings if ev["held"] else universe_ev).append(ev)
    universe_ev.sort(key=lambda e: -(e.get("value_cr") or 0))
    last_run = None
    runs = cfg.path("ledger_dir") / "runs.jsonl"
    if runs.exists():
        lines = [x for x in runs.read_text().splitlines() if x.strip()]
        last_run = json.loads(lines[-1]).get("generated") if lines else None
    freshness = {n: {"last_ok": j.get("last_ok"), "last_status": j.get("last_status")}
                 for n, j in state.get("jobs", {}).items()}
    if not critical:
        actions.append("nothing urgent: run the scheduled `nsepipe run` as normal")
    digest = {"generated": now_ist().isoformat(timespec="minutes"), "last_scheduled_run": last_run,
              "critical": critical, "holdings": holdings, "universe_events": universe_ev[:25],
              "top_universe_news": [n for n in news if not n.get("held")][:15], "feeds": freshness,
              "next_actions": actions,
              "note": "context only: nothing here changes an order; real plan = reports/latest/recommendation.md"}
    out = cfg.path("reports_dir") / "agent_inbox"
    _write_atomic(out / "latest.json", json.dumps(digest, indent=1, default=str))
    _write_atomic(out / "latest.md", render_inbox_md(digest))
    return {"status": "ok", "critical": len(critical), "holdings": len(holdings), "universe": len(universe_ev)}


def render_inbox_md(d: dict) -> str:
    L = [f"# Agent inbox — {d['generated']} IST", "", f"_{d['note']}_", "",
         f"Last scheduled run: {d.get('last_scheduled_run') or 'none yet'}", "", "## Critical"]
    L += [f"- **{c['what']}** — {c.get('detail')}" for c in d["critical"]] or ["- none"]
    L += ["", "## Holdings"]
    L += [f"- {h.get('symbol')}: {h.get('title') or h.get('kind')} {h.get('detail', '')}" for h in d["holdings"]] or ["- nothing new"]
    L += ["", "## Universe events (largest first)"]
    L += [f"- {e['kind']} {e['symbol']}: ₹{e.get('value_cr') or 0} cr {e['detail']}" for e in d["universe_events"]] or ["- none"]
    L += ["", "## Top universe news"]
    L += [f"- {n['symbol']} ({n['sentiment']:+.2f}{' 🚩' if n['red_flag'] else ''}): {n['title']}" for n in d["top_universe_news"]] or ["- none"]
    L += ["", "## Worker feeds"]
    L += [f"- {k}: {v['last_status']} (last ok {v['last_ok']})" for k, v in d["feeds"].items()]
    L += ["", "## Next actions"] + [f"- {a}" for a in d["next_actions"]]
    return "\n".join(L) + "\n"


JOBS: list[Job] = [
    Job("eod_watch", job_eod_watch, 20, weekdays("17:30", "23:59"), needs_lock=True),
    Job("announcements", job_announcements, 15, weekdays("08:00", "20:30")),
    Job("disclosures", job_disclosures, 60, daily("09:00", "23:30")),
    Job("paper_settle", job_paper_settle, 600, daily("07:30", "23:30")),
    Job("factor_paper_buy", job_factor_paper_buy, 720, daily("10:00", "22:00")),
    Job("panel_cache", job_panel_cache, 360, daily("00:30", "06:00"), needs_lock=True),
    Job("integrity", job_integrity, 1440, daily("02:00", "05:00")),
    Job("inbox", job_inbox, 10, always),
]


# ------------------------------------------------------------------ state + loop
def _state_path(cfg: C.Config) -> Path:
    return cfg.path("data_dir") / "worker_state.json"


def _load_state(cfg: C.Config) -> dict:
    p = _state_path(cfg)
    try:
        return json.loads(p.read_text()) if p.exists() else {"jobs": {}}
    except json.JSONDecodeError:
        return {"jobs": {}}


def run_job(cfg: C.Config, job: Job, state: dict) -> dict:
    js = state["jobs"].setdefault(job.name, {})
    t0 = time.time()
    js["last_run"] = now_ist().isoformat(timespec="seconds")
    try:
        if job.needs_lock:
            with _TryLock(cfg) as got:
                if not got:
                    js["last_status"] = "skipped: a scheduled run holds the lock"
                    return js
                res = job.fn(cfg)
        else:
            res = job.fn(cfg)
        js.update(last_status=str(res.get("status", "ok")), last_ok=js["last_run"], consecutive_errors=0,
                  last_result=res, seconds=round(time.time() - t0, 1))
    except Exception as e:  # a failing job never kills the worker
        js["consecutive_errors"] = js.get("consecutive_errors", 0) + 1
        js["last_status"] = f"error: {type(e).__name__}: {e}"[:300]
        js["last_error"] = traceback.format_exc()[-2000:]
        log.warning("job %s failed: %s", job.name, e)
    return js


def run_forever(cfg: C.Config, tick_s: int = 60, max_loops: int | None = None) -> None:
    from .security import assert_read_only_environment
    assert_read_only_environment()
    try:
        os.nice(10)
    except OSError:
        pass
    stop = {"flag": False}
    beat_stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))

    def _beat() -> None:
        try:
            _write_atomic(cfg.path("data_dir") / "worker_heartbeat.json",
                          json.dumps({"at": now_ist().isoformat(timespec="seconds"), "pid": os.getpid()}))
        except OSError:
            pass  # a stale heartbeat is harmless; a crashed worker thread is not

    def _beat_loop() -> None:
        # The heartbeat must say the PROCESS is alive, not that a job just ended:
        # a long job (a slow fetch, a retry loop) used to look like a dead worker.
        while not beat_stop.is_set():
            _beat()
            beat_stop.wait(30)

    threading.Thread(target=_beat_loop, daemon=True, name="nsepipe-heartbeat").start()
    loops = 0
    while not stop["flag"]:
        state = _load_state(cfg)
        now = now_ist()
        ran = False
        for job in JOBS:
            if stop["flag"]:
                break
            if is_due(job, state["jobs"].get(job.name, {}).get("last_run"), now):
                run_job(cfg, job, state)
                ran = True
                _write_atomic(_state_path(cfg), json.dumps(state, indent=1, default=str))
        _write_atomic(cfg.path("data_dir") / "worker_heartbeat.json",
                      json.dumps({"at": now_ist().isoformat(timespec="seconds"), "pid": os.getpid(), "ran": ran}))
        loops += 1
        if max_loops and loops >= max_loops:
            break
        for _ in range(tick_s):
            if stop["flag"]:
                break
            time.sleep(1)
    beat_stop.set()  # run_forever is done: stop the heartbeat thread (tests reuse tmpdirs)


def run_once(cfg: C.Config, name: str) -> dict:
    job = next(j for j in JOBS if j.name == name)
    state = _load_state(cfg)
    res = run_job(cfg, job, state)
    _write_atomic(_state_path(cfg), json.dumps(state, indent=1, default=str))
    return res


def heartbeat_age_min(cfg: C.Config) -> float | None:
    p = cfg.path("data_dir") / "worker_heartbeat.json"
    if not p.exists():
        return None
    at = dt.datetime.fromisoformat(json.loads(p.read_text())["at"])
    return (now_ist() - at).total_seconds() / 60
