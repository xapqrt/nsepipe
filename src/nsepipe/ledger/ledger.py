"""Append-only ledger + self-improvement loop.

Files (ledger_dir):
  recommendations.jsonl  one record per OFFICIAL weekly decision (idempotent per date)
  runs.jsonl             one record per run (3-4 a day): data freshness, feed health,
                         recommendation hash, scorecard
  trials.jsonl           every strategy configuration ever evaluated by the gate;
                         its count is the N used by the Deflated Sharpe Ratio, so a
                         self-improvement loop that keeps trying ideas pays for it
  actual_holdings.yaml   OPTIONAL, written by the human/operator: real positions and
                         cash. If present it overrides the assumed-execution replay.

The paper portfolio assumes every official recommendation was executed at the next
session's open with the same fill/cost model as the backtest, so live tracking and
backtest share one definition of "what happened".
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from .. import metrics as M
from ..data.store import Panel
from ..engine.backtest import Backtester
from ..labels.forward import forward_return_close, index_forward_return
from ..strategy.base import Decision, Order, PortfolioState

log = logging.getLogger(__name__)


def _jl_read(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                log.warning("skipping corrupt ledger line in %s", p)
    return out


def _jl_append(p: Path, rec: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps(rec, default=str, sort_keys=True) + "\n")
        f.flush()


def rec_hash(orders: list[dict]) -> str:
    return hashlib.sha256(json.dumps(orders, sort_keys=True).encode()).hexdigest()[:16]


class Ledger:
    def __init__(self, ledger_dir: Path):
        self.dir = Path(ledger_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.recs_p = self.dir / "recommendations.jsonl"
        self.runs_p = self.dir / "runs.jsonl"
        self.trials_p = self.dir / "trials.jsonl"
        self.actual_p = self.dir / "actual_holdings.yaml"

    # ---------------------------------------------------------------- records
    def recommendations(self) -> list[dict]:
        return _jl_read(self.recs_p)

    def runs(self) -> list[dict]:
        return _jl_read(self.runs_p)

    def official_for(self, asof: str) -> dict | None:
        """The official decision of the WEEK containing `asof` (one per week)."""
        from ..weeks import week_key
        wk = week_key(asof)
        for r in self.recommendations():
            if week_key(r["asof"]) == wk:
                return r
        return None

    def append_official(self, rec: dict) -> bool:
        if self.official_for(rec["asof"]):
            return False
        _jl_append(self.recs_p, rec)
        return True

    def append_run(self, rec: dict) -> None:
        _jl_append(self.runs_p, rec)

    # ---------------------------------------------------------------- trials
    def register_trials(self, configs: list[dict]) -> int:
        """Record every configuration evaluated; returns cumulative unique count."""
        seen = {t["hash"] for t in _jl_read(self.trials_p)}
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        for c in configs:
            h = hashlib.sha256(json.dumps(c, sort_keys=True, default=str).encode()).hexdigest()[:16]
            if h not in seen:
                _jl_append(self.trials_p, {"hash": h, "config": c, "first_seen": now})
                seen.add(h)
        return len(seen)

    def n_trials(self) -> int:
        return len({t["hash"] for t in _jl_read(self.trials_p)})

    # ---------------------------------------------------------------- state
    def actual_state(self, panel: Panel | None = None, cfg: dict | None = None) -> PortfolioState | None:
        """Snapshot from actual_holdings.yaml (must carry `asof: YYYY-MM-DD`), rolled
        forward with every later official contribution and recorded fill."""
        if not self.actual_p.exists():
            return None
        d = yaml.safe_load(self.actual_p.read_text()) or {}
        if "asof" not in d:
            raise ValueError("ledger/actual_holdings.yaml needs an `asof: YYYY-MM-DD` line")
        st = PortfolioState(core_cash=float(d.get("core_cash", 0)), play_cash=float(d.get("play_cash", 0)))
        for s, info in (d.get("holdings") or {}).items():
            st.holdings[s] = int(info["qty"])
            st.sleeve[s] = info.get("sleeve", "core")
            st.entry_week[s] = int(info.get("entry_week", 0))
        st.week_no = len(self.recommendations())
        st.contributed = float(d.get("contributed", st.week_no * 0))
        last = self.recommendations()[-1] if self.recommendations() else None
        if last:
            st.play_targets = last.get("play_targets", [])
            st.last_play_rebalance = last.get("last_play_rebalance")
        if panel is not None and cfg is not None:
            st = state_from_fills(self, panel, cfg, start_state=st, start_date=str(d["asof"])) or st
        return st

    def replay_state(self, panel: Panel, cfg: dict) -> tuple[PortfolioState, dict]:
        """Rebuild the paper portfolio by replaying every official recommendation
        through the backtest's own fill + corporate-action logic."""
        recs = self.recommendations()
        bt = Backtester(panel, cfg)
        st = PortfolioState()
        trades = []
        info = {"pending": [], "n_recs": len(recs)}
        if not recs:
            return st, info
        by_t: dict[int, dict] = {}
        for r in recs:
            t = int(np.searchsorted(panel.dates, np.datetime64(r["asof"], "D"), side="right")) - 1
            by_t[t] = r
        t0 = min(by_t)
        series = []
        for t in range(t0, panel.n_days):
            day = str(pd.Timestamp(panel.dates[t]).date())
            bt._apply_corporate_actions(st, t, day, trades)
            if (t - 1) in by_t:
                r = by_t[t - 1]
                dec = Decision(asof=r["asof"], orders=[Order(o["symbol"], int(o["qty"]), o["sleeve"], o["reason"],
                                                             float(o.get("ref_price", 0))) for o in r["orders"]])
                bt._fill(dec, st, t, day, trades)
            if t in by_t:
                r = by_t[t]
                st.week_no = int(r["state_before"]["week_no"])
                st.core_cash += float(r["contribution"]["core"])
                st.play_cash += float(r["contribution"]["play"])
                st.contributed += float(r["contribution"]["core"]) + float(r["contribution"]["play"])
                st.play_targets = r.get("play_targets", [])
                st.last_play_rebalance = r.get("last_play_rebalance")
            hv = sum(q * bt.price_ff(t, s) for s, q in st.holdings.items() if q)
            series.append((panel.dates[t], hv + st.cash,
                           float(by_t[t]["contribution"]["core"] + by_t[t]["contribution"]["play"]) if t in by_t else 0.0))
        last_t = max(by_t)
        if last_t == panel.n_days - 1:
            info["pending"] = by_t[last_t]["orders"]  # not filled yet: fills at the next open
        info["series"] = series
        info["trades"] = trades
        return st, info

    def current_state(self, panel: Panel, cfg: dict) -> tuple[PortfolioState, dict]:
        st, info = self.replay_state(panel, cfg)
        from ..config import is_paper
        if is_paper(cfg):
            info["source"] = ("PAPER TRADING: each weekly decision filled on paper at the next session's open "
                              "with the backtest's cost and slippage model (real fills and holdings ignored)")
            info["mode"] = "paper"
            return st, info
        actual = self.actual_state(panel, cfg)
        if actual is not None:
            info["source"] = "actual_holdings.yaml"
            return actual, info
        real = state_from_fills(self, panel, cfg)
        if real is not None:
            info["source"] = "your recorded fills (ledger/fills.jsonl)"
            return real, info
        info["source"] = "paper replay (assumes each recommendation was executed at the next open)"
        return st, info

    # ---------------------------------------------------------------- scorecard
    def scorecard(self, panel: Panel, cfg: dict, info: dict) -> dict:
        """Outcome of every past official BUY vs the Nifty 50 over the same holding
        period, plus the paper portfolio's XIRR vs the same flows into the index."""
        idx = cfg["instruments"].get("benchmark_index", "Nifty 50")
        rows = []
        for r in self.recommendations():
            t = int(np.searchsorted(panel.dates, np.datetime64(r["asof"], "D"), side="right")) - 1
            h = panel.n_days - 1 - t
            if h < 1:
                continue
            for o in r["orders"]:
                if int(o["qty"]) <= 0:
                    continue
                rs = forward_return_close(panel, o["symbol"], t, h)
                ri = index_forward_return(panel, idx, t, h)
                rows.append({"asof": r["asof"], "symbol": o["symbol"], "sleeve": o["sleeve"], "days": h,
                             "ret": rs, "index_ret": ri,
                             "beat": (rs > ri) if (np.isfinite(rs) and np.isfinite(ri)) else None})
        df = pd.DataFrame(rows)
        out: dict[str, Any] = {"n_scored_buys": int(len(df))}
        for sl in ("core", "play"):
            sub = df[df["sleeve"] == sl] if len(df) else df
            sub = sub[sub["beat"].notna()] if len(sub) else sub
            out[sl] = {"n": int(len(sub)),
                       "hit_rate_vs_index": float(sub["beat"].mean()) if len(sub) else None,
                       "mean_excess": float((sub["ret"] - sub["index_ret"]).mean()) if len(sub) else None}
        ser = info.get("series") or []
        if len(ser) > 5:
            d = np.array([s[0] for s in ser])
            v = np.array([s[1] for s in ser])
            f = np.array([s[2] for s in ser])
            bench = pd.Series(panel.index_close[idx]).ffill().to_numpy()
            t0 = int(np.searchsorted(panel.dates, d[0]))
            b = bench[t0:t0 + len(d)]
            units = np.cumsum(f / b)
            out["paper_xirr"] = M.segment_stats(d, v, f).xirr
            out["index_same_flows_xirr"] = M.segment_stats(d, units * b, f).xirr
            out["paper_value"] = float(v[-1])
            out["contributed"] = float(f.sum())
        return out


def self_review(prev: dict | None, cur: dict) -> list[dict]:
    """Rules that turn this run vs the last run into concrete 'what to change and
    why' items for the operator. Each item: {severity, item, why, action}."""
    items: list[dict] = []

    def add(sev, item, why, action):
        items.append({"severity": sev, "item": item, "why": why, "action": action})

    gate = cur.get("gate", {})
    if not gate.get("exists"):
        add("high", "No gate result", "Recommendations must come from a gate-approved configuration.",
            "Run `nsepipe backtest` now.")
    else:
        if gate.get("age_days", 0) > 35:
            add("medium", f"Gate result is {gate['age_days']} days old",
                "The approval was computed on older data; re-validate monthly.", "Run `nsepipe backtest`.")
        if not gate.get("pass"):
            add("high", "Gate FAILED", "The core did not match the index or a firewall test failed.",
                "Read reports/backtest_report.md, fix, re-run. Until then only core_sip is used.")
    stale = cur.get("data", {}).get("stale_sessions", 0)
    if stale > 1:
        add("high", f"Data is {stale} sessions behind", "Signals are computed on old prices.",
            "Run `nsepipe fetch`; check network / NSE archive availability.")
    for feed, ok in cur.get("feeds", {}).items():
        prev_ok = (prev or {}).get("feeds", {}).get(feed, True)
        if not ok and not prev_ok:
            add("medium", f"Feed '{feed}' failed twice in a row", "Context in the report is missing.",
                "Check endpoint/format; feeds are optional and never block a recommendation.")
    if cur.get("data", {}).get("gaps"):
        add("medium", f"{len(cur['data']['gaps'])} expected sessions missing from history",
            "Gaps distort returns and signals.", "`nsepipe fetch --repair` re-downloads them.")
    sc = cur.get("scorecard", {})
    play = sc.get("play", {})
    if play.get("n", 0) >= 12 and play.get("hit_rate_vs_index") is not None and play["hit_rate_vs_index"] < 0.40:
        add("medium", f"Play hit rate {play['hit_rate_vs_index']:.0%} over {play['n']} buys",
            "Live picks are lagging the index more often than the backtest implied.",
            "Do NOT tweak parameters ad hoc. Re-run the gate; it disables play if it no longer passes.")
    if sc.get("paper_xirr") is not None and sc.get("index_same_flows_xirr") is not None and \
            sc.get("contributed", 0) > 26 * 500:
        gap = sc["paper_xirr"] - sc["index_same_flows_xirr"]
        if gap < -0.03:
            add("medium", f"Paper XIRR trails the index by {-gap:.1%}/yr",
                "Live results diverge from the index more than costs explain.",
                "Compare live fills with assumed fills; check actual_holdings.yaml; re-run gate.")
    if prev and prev.get("rec_hash") and prev.get("asof") == cur.get("asof") and \
            prev.get("rec_hash") != cur.get("rec_hash") and not cur.get("news_changed"):
        add("high", "Same data, different recommendation", "The pipeline must be deterministic apart from news.",
            "Run `nsepipe selfcheck`; inspect config/code changes since the last run.")
    fa = cur.get("fill_audit", {})
    if fa.get("n_matched", 0) >= 4:
        assumed = fa["assumed_slippage_bps"]["etf"]
        if fa.get("median_slip_vs_open_bps", 0) > max(assumed, 1) * 2:
            add("medium", f"Real slippage {fa['median_slip_vs_open_bps']:.0f} bps vs {assumed:g} bps assumed",
                "The backtest under-charges your actual execution.",
                "Raise costs.*slippage_bps in config.yaml to the audited median, then `nsepipe backtest`.")
    if fa.get("fill_rate") is not None and fa["fill_rate"] < 0.8 and fa.get("n_recommended", 0) >= 4:
        add("medium", f"Only {fa['fill_rate']:.0%} of recommended orders were filled",
            "Unfilled orders leave cash idle, which the backtest does not assume.",
            "Check the limit-price rule or record missing fills with `nsepipe fill`.")
    if fa.get("unrecommended_fills"):
        add("low", f"{len(fa['unrecommended_fills'])} fill(s) did not match any recommendation",
            "Trades outside the plan are not tracked by the backtest.", "Fine if intended; otherwise record correctly.")
    wage = cur.get("worker_heartbeat_age_min")
    if wage is not None and wage > 30:
        add("medium", f"Always-on worker silent for {wage:.0f} min",
            "Fresh data, news and the agent inbox are no longer being prepared between runs.",
            "`systemctl --user restart nsepipe-worker`; check `nsepipe worker --status`.")
    if cur.get("missing_official_week"):
        add("high", f"No official decision recorded for week {cur['missing_official_week']}",
            "The weekly plan the human relies on was not produced.",
            "Run `nsepipe run` now; check the timer (`systemctl --user list-timers`) and the fetch log.")
    for j in cur.get("qa", {}).get("unexplained_jumps", [])[:5]:
        add("high", f"Unexplained price jump in {j['symbol']} on {j['date']} (x{j['raw_ratio']:.2f})",
            "Probably a corporate action missing from NSE's feed; returns/holdings may be wrong.",
            "Check the NSE corporate-actions page; re-run `nsepipe fetch`.")
    tests = cur.get("tests", {})
    if tests and tests.get("passed") is False:
        add("high", "Firewall tests failing", "Look-ahead protection is not proven.", "Run `pytest -q`, fix.")
    if prev:
        for k, label in (("n_feeds_ok", "working feeds"),):
            if cur.get(k, 0) < prev.get(k, 0):
                add("low", f"Fewer {label} than last run ({cur.get(k)} vs {prev.get(k)})",
                    "A data source degraded.", "Check the run log.")
    if not items:
        add("info", "No issues", "Data fresh, gate valid, feeds healthy, scorecard within expectations.",
            "Nothing to change. Resist changing what works: every new idea costs a trial in the DSR.")
    return items


# ====================================================================== fills
def _fills_path(led: "Ledger") -> Path:
    return led.dir / "fills.jsonl"


def record_fill(led: "Ledger", date: str, symbol: str, qty: int, price: float, side: str = "BUY",
                charges: float | None = None, note: str = "") -> dict:
    """Append one REAL execution reported by the human (never an order: just a record)."""
    side = side.upper()
    if side not in ("BUY", "SELL") or qty <= 0 or price <= 0:
        raise ValueError("fill needs side BUY/SELL, qty > 0 and price > 0")
    rec = {"date": str(pd.Timestamp(date).date()), "symbol": symbol.upper(), "side": side, "qty": int(qty),
           "price": float(price), "charges": charges, "note": note,
           "recorded_at": dt.datetime.now().isoformat(timespec="seconds")}
    _jl_append(_fills_path(led), rec)
    return rec


def fills(led: "Ledger") -> list[dict]:
    return _jl_read(_fills_path(led))


def fill_audit(led: "Ledger", panel: Panel, cfg: dict, window_days: int = 7) -> dict:
    """Recommended vs actual. Slippage in bps is signed so that positive = worse for
    you (paid more on a buy, received less on a sell)."""
    from ..engine.costs import CostModel
    costs = CostModel.from_cfg(cfg["costs"])
    recs = led.recommendations()
    fl = fills(led)
    rows, matched_fill_ids = [], set()
    for r in recs:
        fs = pd.Timestamp(r.get("fill_session") or r["asof"])
        for o in r["orders"]:
            side = "BUY" if int(o["qty"]) > 0 else "SELL"
            cand = [(i, f) for i, f in enumerate(fl) if i not in matched_fill_ids and f["symbol"] == o["symbol"]
                    and f["side"] == side and fs <= pd.Timestamp(f["date"]) <= fs + pd.Timedelta(days=window_days)]
            row = {"asof": r["asof"], "fill_session": str(fs.date()), "symbol": o["symbol"], "side": side,
                   "rec_qty": abs(int(o["qty"])), "ref_close": float(o.get("ref_price") or np.nan)}
            j = panel.sym_pos.get(o["symbol"])
            t = int(np.searchsorted(panel.dates, np.datetime64(fs.date(), "D")))
            opn = float(panel.open[t, j]) if (j is not None and t < panel.n_days and
                                              panel.dates[t] == np.datetime64(fs.date(), "D")) else float("nan")
            etf = bool(panel.is_etf[j]) if j is not None else False
            model_px = opn * (1 + (1 if side == "BUY" else -1) * costs.slip(etf)) if np.isfinite(opn) else float("nan")
            row.update(next_open=opn, model_price=model_px)
            if cand:
                i, f = cand[0]
                matched_fill_ids.add(i)
                sgn = 1 if side == "BUY" else -1
                row.update(filled=True, fill_date=f["date"], fill_qty=f["qty"], fill_price=f["price"],
                           slip_vs_open_bps=sgn * (f["price"] / opn - 1) * 1e4 if np.isfinite(opn) else np.nan,
                           slip_vs_close_bps=sgn * (f["price"] / row["ref_close"] - 1) * 1e4,
                           slip_vs_model_bps=sgn * (f["price"] / model_px - 1) * 1e4 if np.isfinite(model_px) else np.nan)
            else:
                judged = panel.dates[-1] >= np.datetime64((fs + pd.Timedelta(days=window_days)).date(), "D")
                row.update(filled=False if judged else None)
            rows.append(row)
    unrec = [f for i, f in enumerate(fl) if i not in matched_fill_ids]
    df = pd.DataFrame(rows)
    out: dict[str, Any] = {"n_recommended": int(len(df)), "n_fills": len(fl), "unrecommended_fills": unrec,
                           "rows": df.to_dict("records") if len(df) else []}
    if len(df):
        judged = df[df["filled"].notna()]
        out["fill_rate"] = float(judged["filled"].astype(bool).mean()) if len(judged) else None
        m = df[df["filled"] == True]  # noqa: E712
        if len(m):
            out["median_slip_vs_open_bps"] = float(m["slip_vs_open_bps"].median())
            out["median_slip_vs_model_bps"] = float(m["slip_vs_model_bps"].median())
            out["n_matched"] = int(len(m))
            wk = m.assign(week=pd.to_datetime(m["fill_date"]).dt.to_period("W-FRI").astype(str))
            out["weekly"] = wk.groupby("week").agg(fills=("symbol", "count"),
                                                  median_slip_vs_open_bps=("slip_vs_open_bps", "median"),
                                                  median_slip_vs_model_bps=("slip_vs_model_bps", "median")
                                                  ).reset_index().to_dict("records")
    out["assumed_slippage_bps"] = {"stock": costs.slippage_bps, "etf": costs.etf_slippage_bps}
    return out


def state_from_fills(led: "Ledger", panel: Panel, cfg: dict, start_state: PortfolioState | None = None,
                     start_date: str | None = None) -> PortfolioState | None:
    """Actual account: contributions from official recommendations + REAL fills
    (+ corporate actions). Used instead of the paper replay once fills exist.
    With start_state/start_date, rolls a snapshot forward from (after) that date."""
    fl = fills(led)
    if start_date:
        fl = [f for f in fl if f["date"] > start_date]
    if not fl and start_state is None:
        return None
    from ..engine.costs import CostModel
    costs = CostModel.from_cfg(cfg["costs"])
    bt = Backtester(panel, cfg)
    recs = {r["asof"]: r for r in led.recommendations() if not start_date or r["asof"] > start_date}
    by_day_fill: dict[str, list[dict]] = {}
    for f in fl:
        by_day_fill.setdefault(f["date"], []).append(f)
    st = start_state.copy() if start_state is not None else PortfolioState()
    keys = [pd.Timestamp(d) for d in list(recs) + list(by_day_fill)]
    if not keys:
        return st
    first = pd.Timestamp(start_date) + pd.Timedelta(days=1) if start_date else min(keys)
    t0 = int(np.searchsorted(panel.dates, np.datetime64(first.date(), "D")))
    for t in range(t0, panel.n_days):
        day = str(pd.Timestamp(panel.dates[t]).date())
        bt._apply_corporate_actions(st, t, day, [])
        for f in by_day_fill.get(day, []):
            j = panel.sym_pos.get(f["symbol"])
            etf = bool(panel.is_etf[j]) if j is not None else False
            val = f["qty"] * f["price"]
            ch = f["charges"] if f.get("charges") is not None else costs.charges(f["side"], val, etf)
            sleeve = "core" if f["symbol"] == cfg["instruments"]["core_etf"] else st.sleeve.get(f["symbol"], "play")
            if f["side"] == "BUY":
                if sleeve == "core":
                    st.core_cash -= val + ch
                else:
                    st.play_cash -= val + ch
                st.holdings[f["symbol"]] = st.qty(f["symbol"]) + f["qty"]
                st.sleeve[f["symbol"]] = sleeve
                st.entry_week.setdefault(f["symbol"], st.week_no)
            else:
                q = min(f["qty"], st.qty(f["symbol"]))
                st.holdings[f["symbol"]] = st.qty(f["symbol"]) - q
                if sleeve == "core":
                    st.core_cash += q * f["price"] - ch
                else:
                    st.play_cash += q * f["price"] - ch
        r = recs.get(day)
        if r:
            st.week_no = int(r["state_before"]["week_no"])
            st.core_cash += float(r["contribution"]["core"])
            st.play_cash += float(r["contribution"]["play"])
            st.contributed += float(r["contribution"]["core"]) + float(r["contribution"]["play"])
            st.play_targets = r.get("play_targets", [])
            st.last_play_rebalance = r.get("last_play_rebalance")
    st.holdings = {k: v for k, v in st.holdings.items() if v > 0}
    return st
