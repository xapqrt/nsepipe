"""The four jobs: fetch, analyze, backtest, report.

Every job is idempotent and resumable: a VM that sleeps mid-run simply redoes the
unfinished part next time (atomic file writes, append-only ledger, per-day cache).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from . import config as C
from .data import calendar as cal
from .data import extras
from .data.bhavcopy import EodFetcher
from .data.store import consolidate, load_panel
from .engine.costs import CostModel
from .engine.viewbuilder import build_view
from .ledger.ledger import Ledger, rec_hash, self_review
from .signals import indicators as ind
from .signals.screens import UniverseSpec, factor_table, universe
from .strategy.portfolio import decide, holdings_value

log = logging.getLogger("nsepipe")


def _write_atomic(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(p)


def _jdefault(o):
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, pd.DataFrame):
        return o.reset_index().to_dict("records")
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return str(o)


# ======================================================================= FETCH
def fetch(cfg: C.Config, repair: bool = False, full_extras: bool = True) -> dict:
    d = cfg.path("data_dir")
    t0 = time.time()
    f = cfg["fetch"]
    status: dict[str, Any] = {}
    fe = EodFetcher(d / "raw", workers=int(f.get("workers", 4)))
    start = C.to_date(f["history_start"])
    today = dt.date.today()
    status["eod"] = fe.run(start, today)
    # weekend special sessions (e.g. Budget-day Saturdays) in the last 60 days
    try:
        import exchange_calendars as xc  # type: ignore
        xb = xc.get_calendar("XBOM")
        lo = max(today - dt.timedelta(days=60), xb.first_session.date())
        hi = min(today, xb.last_session.date())
        wk = [x.date() for x in xb.sessions_in_range(pd.Timestamp(lo), pd.Timestamp(hi)) if x.weekday() >= 5]
        wk = [x for x in wk if f"{x:%Y%m%d}" not in fe.nontrading]
        if wk:
            status["weekend_sessions"] = fe.run_dates(wk)
    except Exception as e:
        log.debug("weekend session check skipped: %s", e)
    if repair:
        cal_p = d / "panel" / "calendar.parquet"
        if cal_p.exists():
            observed = [x.date() for x in pd.read_parquet(cal_p)["date"]]
            gaps = cal.missing_sessions(d, observed, ignore_confirmed=False)
            for g in gaps:  # forget "non-trading" verdicts for expected sessions and retry
                fe.nontrading.discard(f"{g:%Y%m%d}")
            status["repair"] = {"gaps": len(gaps), **fe.run_dates(gaps)} if gaps else {"gaps": 0}
    feeds: dict[str, bool] = {}
    want = set(f.get("extras", []))
    jobs = {
        "symbol_changes": lambda: extras.fetch_symbol_changes(d),
        "equity_lists": lambda: extras.fetch_equity_list(d),
        "mf_nav": lambda: {"ok": extras.fetch_mf_nav(d, cfg["instruments"]["core_etf_mf_code"])["ok"] and
                           extras.fetch_mf_nav(d, cfg["instruments"]["index_fund_mf_code"])["ok"]},
        "holidays": lambda: extras.fetch_holidays(d),
        "fii_dii": lambda: extras.fetch_fii_dii(d),
        "corporate_actions": lambda: _fetch_corp_actions(d, start),
        "adrs": lambda: extras.fetch_adrs(d),
    }
    for name, fn in jobs.items():
        if name in want or name in ("symbol_changes", "equity_lists", "corporate_actions"):
            try:
                feeds[name] = bool(fn().get("ok"))
            except Exception as e:
                log.warning("extra %s failed: %s", name, e)
                feeds[name] = False
    status["feeds"] = feeds
    status["consolidate"] = consolidate(d, include_sme=bool(f.get("include_sme", False)))
    # special sessions (Muhurat Sundays, Budget Saturdays, DR sessions) found from prices
    from .data.disclosures import fetch_delivery, fetch_disclosures
    from .data.qa import candidate_days, missing_sessions_by_prevclose
    pr = pd.read_parquet(d / "panel" / "prices.parquet", columns=["date", "symbol", "series", "close", "prevclose"])
    gaps = missing_sessions_by_prevclose(pr[pr["date"] >= pr["date"].max() - pd.Timedelta(days=400)]
                                         if not repair else pr)
    cands = [x for x in candidate_days(gaps) if f"{x:%Y%m%d}" not in fe.nontrading or repair]
    if cands:
        for x in cands:
            fe.nontrading.discard(f"{x:%Y%m%d}")
        status["special_sessions"] = fe.run_dates(cands)
        status["consolidate"] = consolidate(d, include_sme=bool(f.get("include_sme", False)))
    status["qa_gaps_after"] = len(missing_sessions_by_prevclose(
        pd.read_parquet(d / "panel" / "prices.parquet", columns=["date", "symbol", "series", "close", "prevclose"])))
    # alternative data: delivery % for every session, disclosures (insider, SAST, deals)
    sessions = [x.date() for x in pd.read_parquet(d / "panel" / "calendar.parquet")["date"]]
    status["delivery"] = fetch_delivery(d / "raw", sessions)
    try:
        status["disclosures"] = fetch_disclosures(d / "raw")
        feeds["disclosures"] = all(v.get("missing", 1) == 0 for v in status["disclosures"].values())
    except Exception as e:
        log.warning("disclosures failed: %s", e)
        feeds["disclosures"] = False
    if "yf_crosscheck" in want:
        try:
            p = pd.read_parquet(d / "panel" / "prices.parquet", columns=["date", "symbol", "close"])
            last = p[p["date"] == p["date"].max()].set_index("symbol")["close"]
            syms = [s for s in ["RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "ITC", "SBIN", "LT",
                                cfg["instruments"]["core_etf"]] if s in last.index]
            feeds["yf_crosscheck"] = bool(extras.yf_crosscheck(d, syms, last.to_dict()).get("ok"))
        except Exception as e:
            log.warning("yf cross-check failed: %s", e)
            feeds["yf_crosscheck"] = False
    status["seconds"] = round(time.time() - t0, 1)
    _write_atomic(d / "fetch_status.json", json.dumps(status, indent=2, default=_jdefault))
    return status


def _fetch_corp_actions(d: Path, start: dt.date) -> dict:
    """History once (one call per year), then refresh the current and previous year."""
    from .data.http import get_nse_api
    out = d / "raw" / "extras" / "corpactions"
    out.mkdir(parents=True, exist_ok=True)
    this = dt.date.today().year
    ok = True
    for y in range(start.year, this + 1):
        p = out / f"{y}.json"
        if p.exists() and y < this - 1:
            continue
        to = dt.date(y, 12, 31) if y < this else dt.date.today() + dt.timedelta(days=60)
        raw = get_nse_api("https://www.nseindia.com/api/corporates-corporateActions?index=equities"
                          f"&from_date=01-01-{y}&to_date={to:%d-%m-%Y}")
        if raw and raw.strip().startswith(b"["):
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(raw)
            tmp.replace(p)
        else:
            ok = ok and p.exists()
        time.sleep(0.5)
    return {"ok": ok}


# ===================================================================== ANALYZE
def load_gate(cfg: C.Config) -> dict:
    p = cfg.path("reports_dir") / "gate_result.json"
    if not p.exists():
        return {"exists": False, "selected": {"core": "core_sip", "play": None}}
    g = json.loads(p.read_text())
    age = (dt.datetime.now() - dt.datetime.fromisoformat(g["generated"])).days
    sel_p = cfg.path("ledger_dir") / "selection.json"
    if sel_p.exists():  # the ENACTED selection (annual cadence + hysteresis), not the raw proposal
        sel = json.loads(sel_p.read_text())["enacted"]
    else:
        sel = {"core": "core_sip", "play": None}
    if not g.get("gate_pass"):
        sel = {"core": "core_sip", "play": None}
    return {"exists": True, "pass": g.get("gate_pass"), "age_days": age, "selected": sel,
            "proposed": g.get("selected"),
            "generated": g["generated"], "data_last_day": g.get("data_last_day"),
            "firewall": g.get("firewall_tests", {}).get("summary")}


def market_context(view, cfg: C.Config, data_dir: Path) -> dict:
    idx = cfg["instruments"].get("benchmark_index", "Nifty 50")
    px = ind.ffill(np.asarray(view.index(idx), dtype=float))
    pe = ind.ffill(np.asarray(view.index_pe.get(idx, []), dtype=float))
    ctx: dict[str, Any] = {"index": idx}
    if len(px):
        ctx.update(level=float(px[-1]), chg_1w=float(px[-1] / px[-6] - 1) if len(px) > 6 else None,
                   chg_1y=float(px[-1] / px[-253] - 1) if len(px) > 253 else None,
                   above_200dma=bool(ind.above_sma(px, 200)), off_52w_high=ind.drawdown_from_high(px, 252))
    if len(pe) and not np.isnan(pe[-1]):
        ctx.update(pe=float(pe[-1]), pe_pct_5y=ind.percentile_rank(pe[-1260:], pe[-1]))
    vix = view.index("India VIX")
    if len(vix):
        v = ind.ffill(np.asarray(vix, dtype=float))
        ctx.update(vix=float(v[-1]), vix_pct_1y=ind.percentile_rank(v[-252:], v[-1]))
    adr = extras.load_json(data_dir, "adrs.json")
    if adr:
        ctx["adrs"] = adr
    fp = data_dir / "raw" / "extras" / "fii_dii.csv"
    if fp.exists():
        try:
            df = pd.read_csv(fp)
            ctx["fii_dii"] = df.tail(4).to_dict("records")
        except Exception:
            pass
    ca = data_dir / "raw" / "extras" / "corporate_actions_upcoming.csv"
    if ca.exists():
        ctx["upcoming_actions_file"] = str(ca)
    return ctx


def _company_names(data_dir: Path) -> dict[str, str]:
    p = data_dir / "raw" / "extras" / "EQUITY_L.csv"
    if not p.exists():
        return {}
    df = pd.read_csv(p, dtype=str)
    df.columns = [c.strip() for c in df.columns]
    return dict(zip(df["SYMBOL"].str.strip(), df["NAME OF COMPANY"].str.strip()))


def alerts(d: Path, panel, view, st, table: pd.DataFrame, asof, names: dict, days: int = 7) -> dict:
    """What happened in the last `days` that a human should see first: disclosures,
    deals and delivery spikes in the liquid universe, plus held-name issues.
    Context only: nothing here changes an order."""
    from .data.disclosures import load_disclosures
    from .data.qa import unexplained_jumps
    from .data.store import insider_frame
    univ = set(table.index)
    held = {s for s, q in st.holdings.items() if q > 0}
    focus = univ | held
    since = pd.Timestamp(asof) - pd.Timedelta(days=days)
    out: dict = {}
    try:
        ins = insider_frame(d)
        if len(ins):
            x = ins[(ins["avail_date"] > since) & ins["symbol"].isin(focus)]
            g = x.groupby("symbol")["signed"].sum().sort_values(key=abs, ascending=False).head(10)
            out["insider"] = [{"symbol": k, "net_value_cr": round(v / 1e7, 2), "name": names.get(k, k)} for k, v in g.items()]
    except Exception as e:
        log.warning("insider alerts failed: %s", e)
    for kind in ("sast", "bulk", "block"):
        try:
            x = load_disclosures(d, kind)
            if len(x):
                x = x[(x["avail_date"] > since) & x["symbol"].isin(focus)]
                if kind == "sast":
                    out["sast"] = [{"symbol": r.symbol, "acquirer": r.acquirer[:60], "pct_change": r.pct_change,
                                    "promoter": bool(r.promoter), "date": str(r.avail_date.date())}
                                   for r in x.sort_values("avail_date").itertuples()][-10:]
                else:
                    x = x.assign(val_cr=x["qty"] * x["price"] / 1e7)
                    out[kind] = [{"symbol": r.symbol, "client": r.client[:50], "side": r.side,
                                  "value_cr": round(r.val_cr, 2), "date": str(r.avail_date.date())}
                                 for r in x.sort_values("val_cr", ascending=False).head(10).itertuples()]
        except Exception as e:
            log.warning("%s alerts failed: %s", kind, e)
    if "deliv_z" in table:
        sp = table[table["deliv_z"] > 2].sort_values("deliv_z", ascending=False).head(8)
        out["delivery_spikes"] = [{"symbol": k, "deliv20": round(float(r["deliv20"]), 1),
                                   "deliv250": round(float(r["deliv250"]), 1), "z": round(float(r["deliv_z"]), 2)}
                                  for k, r in sp.iterrows()]
    ca = d / "raw" / "extras" / "corporate_actions_upcoming.csv"
    if ca.exists() and held:
        try:
            u = pd.read_csv(ca)
            u = u[u["symbol"].isin(held)]
            out["upcoming_actions_held"] = u[["symbol", "subject", "exDate"]].to_dict("records")
        except Exception:
            pass
    out["unexplained_jumps_held"] = unexplained_jumps(panel, sorted(held), 30) if held else []
    return out


def missing_official_week(led: Ledger, asof) -> str | None:
    """If the weekend has started and the week that just ended has no official
    decision, return that week (monitoring rule)."""
    from .weeks import week_key
    now = dt.datetime.now()
    if now.weekday() < 5 and not (now.weekday() == 4 and now.hour >= 20):
        return None
    last_fri = (now - dt.timedelta(days=(now.weekday() - 4) % 7)).date()
    wk = week_key(last_fri)
    if any(week_key(r["asof"]) == wk for r in led.recommendations()):
        return None
    return wk


def analyze(cfg: C.Config, with_news: bool = True) -> dict:
    t0 = time.time()
    d = cfg.path("data_dir")
    panel = load_panel(d)
    led = Ledger(cfg.path("ledger_dir"))
    gate = load_gate(cfg)
    core_name, play_name = gate["selected"]["core"], gate["selected"]["play"]
    from . import registry as R
    cfg = R.strategy_cfg(cfg)
    T = panel.n_days - 1
    asof = pd.Timestamp(panel.dates[T]).date()
    nxt = cal.next_session(d, asof)
    from .weeks import week_key
    official = week_key(nxt) != week_key(asof)  # same W-FRI week definition as the backtest
    stale = max(0, len([x for x in cal.future_sessions(d, asof + dt.timedelta(1), (dt.date.today() - asof).days)
                        if x < dt.date.today()]) if dt.date.today() > asof else 0)

    state, info = led.current_state(panel, cfg)
    existing = led.official_for(str(asof))
    weekly = float(cfg["budget"]["weekly_inr"])
    core_share = float(cfg["budget"]["core_share"]) if play_name else 1.0
    st = state.copy()
    if existing:
        st = type(state).from_json(existing["state_before"])
    else:
        st.week_no += 1
        st.contributed += weekly
        st.core_cash += weekly * core_share
        st.play_cash += weekly * (1 - core_share)

    view = build_view(panel, T, int(cfg["backtest"]["lookback_days"]))
    names = _company_names(d)

    # -- news (the only non-deterministic input; it can only demote play buys)
    news_scores, news_items, feeds_ok = {}, [], {}
    spec = UniverseSpec.from_cfg(cfg["universe"])
    cols = universe(view, spec)
    table = factor_table(view, cols, cfg["instruments"]["benchmark_index"], full=True)
    table = table.sort_values("mom_score", ascending=False)
    if with_news and cfg.get("news", {}).get("enabled", True):
        try:
            from .news.feeds import fetch_all
            from .news.score import score_symbols
            watch = list(table.index[: int(cfg["report"]["top_watchlist"])])
            held = [s for s, q in st.holdings.items() if q > 0 and st.sleeve.get(s) == "play"]
            focus = list(dict.fromkeys(held + st.play_targets + watch))
            focus = [s for s in focus if s in names]
            queries = {s: f"{names[s].replace('Limited', '').strip()} share" for s in focus} \
                if cfg["news"].get("google_news_per_symbol", True) else {}
            items = fetch_all(list(cfg["news"]["feeds"]), queries, float(cfg["news"]["max_age_hours"]))
            news_scores, scored = score_symbols(items, {s: names[s] for s in focus},
                                                use_finbert=cfg["news"].get("use_finbert", "auto"))
            feeds_ok["news"] = len(items) > 0
            news_items = [{"symbol": x.symbol, "title": x.item.title, "source": x.item.source,
                           "published": x.item.published.isoformat(timespec="minutes"), "sentiment": round(x.sentiment, 2),
                           "relevance": round(x.relevance, 2), "red_flag": x.red_flag, "link": x.item.link}
                          for x in sorted(scored, key=lambda x: -x.weight)[:40]]
        except Exception as e:
            log.warning("news failed: %s", e)
            feeds_ok["news"] = False

    dec = decide(view, st, cfg, core_name, play_name, news_scores=news_scores or None, full_table=True)
    costs = CostModel.from_cfg(cfg["costs"])
    orders = []
    for o in dec.orders:
        etf = bool(view.is_etf[view.col(o.symbol)]) if view.has(o.symbol) else False
        val = abs(o.qty) * o.ref_price
        ch = costs.charges(o.side, val, etf)
        orders.append({"symbol": o.symbol, "qty": o.qty, "side": o.side, "sleeve": o.sleeve, "reason": o.reason,
                       "ref_price": round(o.ref_price, 2), "est_value": round(val, 2), "est_charges": ch,
                       "limit_price": round(o.ref_price * (1.01 if o.qty > 0 else 0.99), 2),
                       "name": names.get(o.symbol, o.symbol)})
    rh = rec_hash([{k: o[k] for k in ("symbol", "qty", "sleeve")} for o in orders])

    if official and not existing:
        led.append_official({
            "asof": str(asof), "fill_session": str(nxt), "orders": orders, "rec_hash": rh,
            "core": core_name, "play": play_name, "state_before": st.to_json(),
            "contribution": {"core": weekly * core_share, "play": weekly * (1 - core_share)},
            "play_targets": dec.state_after_intent.play_targets if dec.state_after_intent else [],
            "last_play_rebalance": dec.state_after_intent.last_play_rebalance if dec.state_after_intent else None,
            "news_scores_used": news_scores, "config_digest": cfg.digest(),
            "created": dt.datetime.now().isoformat(timespec="seconds")})
    elif existing and existing["rec_hash"] != rh:
        log.warning("official recommendation for %s already recorded with a different hash "
                    "(news changed or config changed); the ledger keeps the first one", asof)
        orders, rh = existing["orders"], existing["rec_hash"]

    # -- portfolio snapshot
    hold = []
    tv = holdings_value(view, st) + st.cash
    for s, q in sorted(st.holdings.items()):
        if q <= 0:
            continue
        px = view.last_close(s)
        hold.append({"symbol": s, "qty": q, "sleeve": st.sleeve.get(s), "price": px, "value": q * px,
                     "weight": q * px / tv if tv else 0})
    play_v = holdings_value(view, st, "play")
    scorecard = led.scorecard(panel, cfg, info)
    from .ledger.ledger import fill_audit
    if C.is_paper(cfg):
        faudit = {"mode": "paper", "note": "paper trading: no real fills to audit"}
    else:
        try:
            faudit = fill_audit(led, panel, cfg)
        except Exception as e:  # never block a recommendation on the audit
            log.warning("fill audit failed: %s", e)
            faudit = {}
    paper_trades = [{"date": t.date, "decided": t.decided, "symbol": t.symbol, "qty": int(t.qty),
                     "price": round(float(t.price), 4), "value": round(float(t.value), 2),
                     "charges": round(float(t.charges), 2), "sleeve": t.sleeve, "reason": t.reason}
                    for t in (info.get("trades") or [])]
    fs = {}
    fsp = d / "fetch_status.json"
    if fsp.exists():
        fs = json.loads(fsp.read_text()).get("feeds", {})
    feeds = {**fs, **feeds_ok}
    cal_obs = [pd.Timestamp(x).date() for x in panel.dates[-400:]]
    gaps = cal.missing_sessions(d, cal_obs)
    analysis = {
        "generated": dt.datetime.now().isoformat(timespec="seconds"), "asof": str(asof), "official": bool(official),
        "fill_session": str(nxt), "week_no": st.week_no, "gate": gate, "core": core_name, "play": play_name,
        "orders": orders, "rec_hash": rh, "notes": {k: v for k, v in dec.notes.items() if k != "play_table"},
        "state": st.to_json(), "state_source": info.get("source"), "pending_from_last_week": info.get("pending"),
        "holdings": hold, "total_value": tv, "play_value": play_v,
        "play_weight": play_v / tv if tv else 0.0, "play_cap": float(cfg["budget"]["play_cap"]),
        "market": market_context(view, cfg, d),
        "watchlist": table.head(int(cfg["report"]["top_watchlist"])).round(4).reset_index().to_dict("records"),
        "news_scores": news_scores, "news": news_items, "scorecard": scorecard, "fill_audit": faudit,
        "trading_mode": C.trading_mode(cfg), "paper_trades": paper_trades if C.is_paper(cfg) else [],
        "alerts": alerts(d, panel, view, st, table, asof, names),
        "data": {"last_day": str(asof), "stale_sessions": stale, "gaps": [str(g) for g in gaps],
                 "symbols": int(len(panel.symbols)), "days": int(panel.n_days)},
        "feeds": feeds, "n_feeds_ok": int(sum(bool(v) for v in feeds.values())),
        "news_changed": bool(news_scores), "config_digest": cfg.digest(), "seconds": round(time.time() - t0, 1),
    }
    runs = led.runs()
    prev = runs[-1] if runs else None
    analysis["missing_official_week"] = missing_official_week(led, asof)
    from .worker import heartbeat_age_min
    analysis["worker_heartbeat_age_min"] = heartbeat_age_min(cfg)
    from .data.qa import unexplained_jumps
    analysis["qa"] = {"unexplained_jumps": unexplained_jumps(panel, [h["symbol"] for h in hold], 30)}
    analysis["self_review"] = self_review(prev, analysis)
    rd = cfg.path("reports_dir") / "latest"
    _write_atomic(rd / "analysis.json", json.dumps(analysis, indent=2, default=_jdefault))
    led.append_run({k: analysis[k] for k in ("generated", "asof", "official", "rec_hash", "feeds", "n_feeds_ok",
                                              "config_digest", "core", "play", "total_value", "play_weight",
                                              "news_changed")}
                   | {"gate": {k: gate.get(k) for k in ("exists", "pass", "age_days")},
                      "data": {"stale_sessions": stale, "n_gaps": len(gaps)},
                      "scorecard": scorecard, "self_review": analysis["self_review"]})
    return analysis


# ===================================================================== BACKTEST
def backtest(cfg: C.Config, run_tests: bool = True) -> dict:
    from .engine.gate import run_gate
    from .report.backtest_md import render_backtest
    d = cfg.path("data_dir")
    panel = load_panel(d)
    led = Ledger(cfg.path("ledger_dir"))
    from . import registry as R
    from .ledger.ledger import _jl_read
    reg = R.by_id()
    st = cfg["strategies"]
    pre = R.verify(trials=_jl_read(led.trials_p), active=list(st["active_core"]) + list(st["active_play"]))
    if not pre["ok"]:
        raise SystemExit("pre-registration check failed: " + "; ".join(pre["problems"]))
    cdig = code_digest()
    ctx = {k: cfg[k] for k in ("universe", "costs", "backtest", "budget", "execution", "tax") if k in cfg}
    trials = [{"hypothesis": i, "family": reg[i]["family"], "class": reg[i]["class"], "params": reg[i]["params"],
               "code": cdig, "context": ctx}
              for i in list(st["active_core"]) + list(st["active_play"]) + [st.get("chooser", "chooser_v1")]]
    n_cum = led.register_trials(trials)
    allt = _jl_read(led.trials_p)
    # cumulative distinct play ideas ever tested (old-format entries name the play directly)
    n_play = len({t["config"].get("hypothesis") or t["config"].get("play") for t in allt
                  if t["config"].get("family") == "play" or t["config"].get("play")})
    stats_p = led.dir / "trial_stats.jsonl"
    hist = _jl_read(stats_p)
    sr_history: dict[str, list[float]] = {"play": [], "core": [], "chooser": []}
    latest: dict[tuple, float] = {}
    active_ids = set(list(st["active_core"]) + list(st["active_play"]))
    for h in hist:  # latest Sharpe per (family, hypothesis, code) ever recorded
        # Avoid double-counting active strategies from the SAME code digest (their current Sharpe is
        # passed in separately); every OTHER trial ever run stays in the variance, failures included.
        if h.get("code") == cdig and h.get("id") in active_ids:
            continue
        latest[(h["family"], h["id"], h.get("code"))] = h["sr"]
    for (fam, _, _), v in latest.items():
        if v is not None and np.isfinite(v):
            sr_history.setdefault(fam, []).append(v)
    res = run_gate(panel, cfg, cfg.path("reports_dir"), run_tests=run_tests, data_dir=d,
                   n_play_trials_total=n_play, trials=allt, sr_history=sr_history)
    res["cumulative_trials_ever"] = n_cum
    now = dt.datetime.now().isoformat(timespec="seconds")
    from .ledger.ledger import _jl_append
    for fam in ("play", "core"):
        for i, v in res.get("trial_sharpes", {}).get(fam, {}).items():
            _jl_append(stats_p, {"family": fam, "id": i, "code": cdig, "sr": v, "at": now})
    if res.get("trial_sharpes", {}).get("chooser") is not None:
        _jl_append(stats_p, {"family": "chooser", "id": st.get("chooser"), "code": cdig,
                             "sr": res["trial_sharpes"]["chooser"], "at": now})
    res["enactment"] = enact_selection(cfg, res)
    _write_atomic(cfg.path("reports_dir") / "gate_result.json", json.dumps(res, indent=2, default=_jdefault))
    md = render_backtest(res, cfg)
    _write_atomic(cfg.path("reports_dir") / "backtest_report.md", md)
    return res


def code_digest() -> str:
    """Hash of every source file that can change a backtest result. Part of each
    trial's identity, so editing strategy/signal/engine code counts as a NEW trial
    (closing the 'tweak the code, not the params' loophole)."""
    import hashlib
    root = Path(__file__).resolve().parent
    h = hashlib.sha256()
    files = sorted([*root.glob("strategy/*.py"), *root.glob("signals/*.py"), *root.glob("pit/*.py"),
                    root / "engine" / "backtest.py", root / "engine" / "costs.py", root / "engine" / "tax.py",
                    root / "engine" / "viewbuilder.py", root / "engine" / "chooser.py",
                    root / "data" / "store.py", root / "data" / "corpactions.py"])
    for f in files:
        if f.exists():
            h.update(f.name.encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


def enact_selection(cfg: C.Config, res: dict) -> dict:
    """Annual cadence with hysteresis (chooser_v2). The gate PROPOSES; this decides
    what analyze actually uses (ledger/selection.json):
      * a proposal that REDUCES risk (index-only) is enacted immediately;
      * a proposal that adds or changes a stock sleeve / tilt is enacted only in the
        registered enactment month AND if the previous gate run (>= 21 days earlier)
        proposed exactly the same thing;
      * a failed gate always means index-only.
    """
    from . import registry as R
    led_dir = cfg.path("ledger_dir")
    sel_p = led_dir / "selection.json"
    hist_p = led_dir / "gate_history.jsonl"
    from .ledger.ledger import _jl_append, _jl_read
    chooser = R.by_id().get(cfg["strategies"].get("chooser", "chooser_v1"), {}).get("params", {})
    month = int(chooser.get("enact_month", 0) or 0)
    need = int(chooser.get("hysteresis_gates", 1) or 1)
    proposed = res["selected"] if res.get("gate_pass") else {"core": "core_sip", "play": None}
    safe = {"core": "core_sip", "play": None}
    cur = json.loads(sel_p.read_text()) if sel_p.exists() else {"enacted": safe, "since": None}
    hist = _jl_read(hist_p)
    now = dt.datetime.now()
    decision, why = cur["enacted"], "unchanged"
    if proposed == cur["enacted"]:
        why = "proposal equals the enacted selection"
    elif proposed == safe:
        decision, why = safe, "risk-reducing change enacted immediately"
    else:
        prev = [h for h in hist if (now - dt.datetime.fromisoformat(h["at"])).days >= 21]
        agree = len(prev) >= need - 1 and all(h["proposed"] == proposed for h in prev[-(need - 1):]) if need > 1 else True
        in_month = (not month) or now.month == month
        if agree and in_month:
            decision, why = proposed, f"enacted: month {now.month} and {need} consecutive gates agree"
        else:
            why = (f"pending: needs month {month} (now {now.month}) and {need} agreeing gates "
                   f"(have {1 + sum(1 for h in prev[-(need - 1):] if h['proposed'] == proposed) if need > 1 else 1})")
    _jl_append(hist_p, {"at": now.isoformat(timespec="seconds"), "proposed": proposed,
                        "gate_pass": bool(res.get("gate_pass"))})
    out = {"enacted": decision, "since": cur.get("since") if decision == cur["enacted"] else now.isoformat(timespec="seconds"),
           "last_proposal": proposed, "reason": why}
    _write_atomic(sel_p, json.dumps(out, indent=2))
    return out


# ======================================================================= REPORT
def report(cfg: C.Config) -> Path:
    from .report.recommend import render_recommendation
    rd = cfg.path("reports_dir") / "latest"
    a = json.loads((rd / "analysis.json").read_text())
    md = render_recommendation(a, cfg)
    out = rd / "recommendation.md"
    _write_atomic(out, md)
    review = render_self_review(a)
    _write_atomic(rd / "self_review.md", review)
    if a.get("trading_mode", "paper") != "live":
        cols = ["date", "decided", "symbol", "qty", "price", "value", "charges", "sleeve", "reason"]
        pt = pd.DataFrame(a.get("paper_trades") or [], columns=cols)
        _write_atomic(rd / "paper_trades.csv", pt.to_csv(index=False))
    arch = cfg.path("reports_dir") / "archive" / f"{a['asof']}_{'official' if a['official'] else 'provisional'}.md"
    _write_atomic(arch, md)
    return out


def render_self_review(a: dict) -> str:
    lines = [f"# Self-review — run {a['generated']} (data {a['asof']})", "",
             "Read this before the next run. Items are produced by fixed rules comparing this run with the last.", ""]
    if a.get("trading_mode", "paper") != "live":
        lines += ["**Mode: PAPER TRADING.** Real money is off; decisions are filled on paper at the next open.", ""]
    for it in a["self_review"]:
        lines += [f"- **[{it['severity'].upper()}] {it['item']}** — {it['why']}  ", f"  Action: {it['action']}"]
    sc = a.get("scorecard", {})
    lines += ["", "## Scorecard (live, since first recommendation)", "",
              f"- Scored buys: {sc.get('n_scored_buys', 0)}"]
    for sl in ("core", "play"):
        s = sc.get(sl, {})
        if s.get("n"):
            lines.append(f"- {sl}: {s['n']} buys, hit rate vs Nifty 50 {s['hit_rate_vs_index']:.0%}, "
                         f"mean excess {s['mean_excess']:+.2%}")
    if sc.get("paper_xirr") is not None:
        lines.append(f"- Paper XIRR {sc['paper_xirr']:.2%} vs same flows into Nifty 50 "
                     f"{sc['index_same_flows_xirr']:.2%} (value ₹{sc['paper_value']:,.0f} on ₹{sc['contributed']:,.0f})")
    lines += ["", "## Guardrails for the operator", "",
              "- Never edit strategy parameters to chase recent results; propose changes as new gate candidates.",
              "- Every candidate ever evaluated is counted in ledger/trials.jsonl and deflates future Sharpe tests.",
              "- The pipeline never places orders; output is these files only."]
    return "\n".join(lines) + "\n"
