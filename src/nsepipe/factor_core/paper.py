"""Dry paper-trading engine for the Dynamic Multi-Factor Core+ strategy.

Built so your AI agent (Fo) can run a 1-week (or multi-week) dry paper test right now:
  1. `nsepipe paper plan`     -> fetches live Direct MF NAVs, computes today's Rs 500 order,
                                 writes reports/paper/paper_plan.md + .json
  2. `nsepipe paper buy`      -> executes the DRY PAPER BUY into ledger/paper_portfolio.jsonl
                                 AND logs a matched Shadow Nifty 50 SIP buy for apples-to-apples alpha
  3. `nsepipe paper status`   -> marks both portfolios to live NAVs, prints exact Rs P&L and
                                 alpha vs Nifty 50, writes reports/paper/paper_scorecard.md
  4. `nsepipe paper backtest` -> runs the causal walk-forward backtest on real mfapi NAV history

Hard rule: NEVER places real orders or touches broker credentials.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..execution_ops import coin_nav_cutoff_status, resolve_capital_tier
from ..security import check_circuit_breakers
from .allocator import FactorDecision, backtest_factor_core, decide_factor_week
from .macro_risk import detect_correlation_breakdown
from .mf_feed import FactorPanel, load_factor_panel


def _jl_read(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def _jl_append(p: Path, rec: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as fh:
        fh.write(json.dumps(rec, sort_keys=True, default=str) + "\n")


def _paper_ledger_path(cfg: dict) -> Path:
    return Path(cfg.path("ledger_dir")) / "paper_portfolio.jsonl"


def _paper_reports_dir(cfg: dict) -> Path:
    d = Path(cfg.path("reports_dir")) / "paper"
    d.mkdir(parents=True, exist_ok=True)
    return d


BOOKS = ("factor_core", "static_blend", "shadow_nifty50")


def _settle_pending(ledger_path: Path, panel: FactorPanel) -> int:
    """Fill every pending paper order at the FIRST NAV dated strictly after the plan's
    as-of date (a real Coin order placed after seeing NAV(T) gets NAV(T+1) or later).
    Settlements are appended, so the ledger stays append-only. Returns # settled."""
    rows = _jl_read(ledger_path)
    done = {r["settles"] for r in rows if r.get("status") == "settled"}
    n = 0
    for r in rows:
        if r.get("status") != "pending" or r["id"] in done:
            continue
        after = panel.dates > pd.Timestamp(r["date"])
        if r["book"] == "shadow_nifty50":
            series = pd.Series(panel.bench, index=panel.dates)
        else:
            series = pd.Series(panel.navs[:, panel.keys.index(r["fund_key"])], index=panel.dates)
        nxt = series[after].dropna()
        if nxt.empty:
            continue  # next NAV not published yet: stays pending (counted as cash at cost)
        nav = float(nxt.iloc[0])
        _jl_append(ledger_path, {"status": "settled", "settles": r["id"], "book": r["book"],
                                 "fund_key": r["fund_key"], "nav": nav, "nav_date": str(nxt.index[0].date()),
                                 "units": float(r["net_amount_inr"]) / nav,
                                 "at": dt.datetime.now().isoformat(timespec="seconds")})
        n += 1
    return n


def _load_books(ledger_path: Path) -> dict[str, dict[str, Any]]:
    """Per book: settled units by fund, invested rupees, pending rupees."""
    rows = _jl_read(ledger_path)
    out = {b: {"units": {}, "invested": 0.0, "pending": 0.0, "n_orders": 0, "first": None} for b in BOOKS}
    settled = {r["settles"]: r for r in rows if r.get("status") == "settled"}
    for r in rows:
        if r.get("status") != "pending" or r.get("book") not in out:
            continue
        bk = out[r["book"]]
        bk["invested"] += float(r["amount_inr"])
        bk["n_orders"] += 1
        bk["first"] = bk["first"] or r["date"]
        st = settled.get(r["id"])
        if st:
            bk["units"][r["fund_key"]] = bk["units"].get(r["fund_key"], 0.0) + float(st["units"])
        else:
            bk["pending"] += float(r["amount_inr"])
    return out


def _load_paper_holdings(ledger_path: Path) -> tuple[dict[str, float], float, float, float]:
    """Back-compat view: (dynamic units, dynamic invested, shadow units, shadow invested)."""
    b = _load_books(ledger_path)
    shadow_units = b["shadow_nifty50"]["units"].get("nifty50_shadow", 0.0)
    return (b["factor_core"]["units"], b["factor_core"]["invested"], shadow_units,
            b["shadow_nifty50"]["invested"])


def paper_plan(cfg: dict, panel: FactorPanel | None = None, refresh: bool = True) -> dict[str, Any]:
    """Generate today's dry paper-run Rs 500 allocation plan (markdown + JSON)."""
    data_dir = cfg.path("data_dir")
    panel = panel or load_factor_panel(cfg, data_dir, refresh=refresh)
    units, invested, _, _ = _load_paper_holdings(_paper_ledger_path(cfg))
    fc = cfg["factor_core"]
    weekly = float(fc.get("weekly_inr", cfg["budget"]["weekly_inr"]))

    _settle_pending(_paper_ledger_path(cfg), panel)
    units, invested, _, _ = _load_paper_holdings(_paper_ledger_path(cfg))
    static_units = _load_books(_paper_ledger_path(cfg))["static_blend"]["units"]
    view = panel.build_view(panel.n_days - 1, int(fc.get("lookback_days", 320)))
    dec = decide_factor_week(view, units, weekly, cfg, mode="dynamic")
    dec_static = decide_factor_week(view, static_units, weekly, cfg, mode="static")
    bench_nav = float(panel.bench[-1])

    cb = check_circuit_breakers(panel.dates, panel.navs, panel.keys, today=pd.Timestamp(dec.asof).date())
    cutoff = coin_nav_cutoff_status()
    cur_total = sum(units.get(k, 0.0) * float(panel.navs[-1, j]) for j, k in enumerate(panel.keys))
    tier = resolve_capital_tier(max(cur_total, invested))
    ret_df = pd.DataFrame(panel.navs, columns=list(panel.keys)).pct_change().dropna()
    eq_keys = [k for k in panel.keys if panel.specs[k].role == "offensive"]
    def_keys = [k for k in panel.keys if panel.specs[k].role == "defensive"]
    corr_bd = detect_correlation_breakdown(ret_df, eq_keys, def_keys)

    out = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "mode": "DRY_PAPER_RUN",
        "status": ("PAPER ONLY - NOT GATE-APPROVED. Factor Core+ is a forward experiment; the real weekly plan "
                   "is reports/latest/recommendation.md. Needs >= 52 weeks of forward paper record beating the "
                   "shadow Nifty 50 SIP (and the static blend) before it may be proposed for real money."),
        "asof": dec.asof,
        "budget_inr": dec.budget_inr,
        "regime": dec.regime,
        "explanation": dec.explanation,
        "circuit_breaker": {"ok": cb.ok, "alerts": cb.alerts},
        "coin_cutoff": cutoff,
        "capital_tier": tier,
        "correlation_breakdown": corr_bd,
        "orders": [] if not cb.ok else [asdict(o) for o in dec.orders],
        "static_orders": [] if not cb.ok else [asdict(o) for o in dec_static.orders],
        "target_weights": dec.target_weights,
        "current_weights": dec.current_weights,
        "signals": dec.signals,
        "benchmark_shadow": {
            "name": fc["benchmark"]["name"],
            "mf_code": fc["benchmark"]["mf_code"],
            "nav": bench_nav,
        },
        "paper_invested_so_far": invested,
    }

    rdir = _paper_reports_dir(cfg)
    (rdir / "paper_plan.json").write_text(json.dumps(out, indent=2, default=str))
    (rdir / "paper_plan.md").write_text(_render_plan_md(dec, out))
    return out


def paper_buy(
    cfg: dict,
    panel: FactorPanel | None = None,
    refresh: bool = True,
    note: str = "",
) -> dict[str, Any]:
    """Log this week's DRY paper orders for three books (dynamic Factor Core+, static blend,
    shadow Nifty 50 SIP) as PENDING; they fill at the next published NAV. One paper buy
    per W-FRI week (re-running is a no-op). No real money, no broker."""
    from ..weeks import week_key
    data_dir = cfg.path("data_dir")
    panel = panel or load_factor_panel(cfg, data_dir, refresh=refresh)
    plan = paper_plan(cfg, panel=panel, refresh=False)
    if not plan["circuit_breaker"]["ok"]:
        raise RuntimeError("Circuit breaker halted paper buy: " + "; ".join(plan["circuit_breaker"]["alerts"]))
    led_p = _paper_ledger_path(cfg)
    asof = plan["asof"]
    wk = week_key(asof)
    existing = [r for r in _jl_read(led_p) if r.get("status") == "pending" and r.get("week") == wk]
    if existing:
        return {"asof": asof, "week": wk, "already_logged": True,
                "fills": [r for r in existing if r["book"] == "factor_core"],
                "shadow_fill": next((r for r in existing if r["book"] == "shadow_nifty50"), None), "ledger": str(led_p)}
    stamp = float(cfg["factor_core"].get("mf_stamp_duty_rate", 0.00005))
    now = dt.datetime.now().isoformat(timespec="seconds")

    def rec(book: str, fund_key: str, name: str, amt: float, extra: dict) -> dict:
        r = {"status": "pending", "id": f"{wk}:{book}:{fund_key}", "week": wk, "at": now, "date": asof,
             "book": book, "mode": "DRY_PAPER_RUN", "fund_key": fund_key, "fund_name": name,
             "amount_inr": amt, "stamp_duty_inr": round(amt * stamp, 4), "net_amount_inr": amt * (1.0 - stamp),
             "note": note, **extra}
        _jl_append(led_p, r)
        return r

    fills = [rec("factor_core", o["fund_key"], o["fund_name"], float(o["amount_inr"]),
                 {"isin": o["isin"], "mf_code": o["mf_code"], "ref_nav_at_decision": o["ref_nav"],
                  "regime": plan["regime"]}) for o in plan["orders"]]
    static = [rec("static_blend", o["fund_key"], o["fund_name"], float(o["amount_inr"]),
                  {"isin": o["isin"], "mf_code": o["mf_code"], "ref_nav_at_decision": o["ref_nav"]})
              for o in plan["static_orders"]]
    b = plan["benchmark_shadow"]
    shadow = rec("shadow_nifty50", "nifty50_shadow", b["name"], float(plan["budget_inr"]),
                 {"mf_code": b["mf_code"], "ref_nav_at_decision": b["nav"]})
    settled_now = _settle_pending(led_p, panel)
    return {"asof": asof, "week": wk, "fills": fills, "static_fills": static, "shadow_fill": shadow,
            "settled_now": settled_now, "ledger": str(led_p),
            "note": "orders fill at the next published NAV; `nsepipe paper status` settles them"}


def paper_status(cfg: dict, panel: FactorPanel | None = None, refresh: bool = True) -> dict[str, Any]:
    """Settle pending paper orders, mark all three books to the latest NAVs, write scorecard."""
    data_dir = cfg.path("data_dir")
    panel = panel or load_factor_panel(cfg, data_dir, refresh=refresh)
    led_p = _paper_ledger_path(cfg)
    _settle_pending(led_p, panel)
    books = _load_books(led_p)
    asof = str(panel.dates[-1].date())

    def mark(book: str) -> dict[str, Any]:
        bk = books[book]
        holdings, val = [], 0.0
        for k, u in bk["units"].items():
            nav = float(panel.bench[-1]) if book == "shadow_nifty50" else float(panel.navs[-1, panel.keys.index(k)])
            val += u * nav
            holdings.append({"fund_key": k, "units": round(u, 4), "latest_nav": round(nav, 4), "value_inr": round(u * nav, 2)})
        total = val + bk["pending"]  # pending orders counted at cost until their NAV is published
        inv = bk["invested"]
        return {"invested_inr": round(inv, 2), "value_inr": round(total, 2), "pending_inr": round(bk["pending"], 2),
                "pnl_inr": round(total - inv, 2), "return_pct": round((total / inv - 1) * 100, 2) if inv > 0 else 0.0,
                "holdings": holdings}

    fc, stc, sh = mark("factor_core"), mark("static_blend"), mark("shadow_nifty50")
    weeks = books["factor_core"]["n_orders"] and len({r.get("week") for r in _jl_read(led_p)
                                                       if r.get("status") == "pending" and r.get("book") == "factor_core"})
    out = {
        "asof": asof,
        "status": "PAPER ONLY - NOT GATE-APPROVED",
        "started": books["factor_core"]["first"],
        "n_paper_buys": books["factor_core"]["n_orders"],
        "weeks_of_forward_record": int(weeks or 0),
        "weeks_needed_before_proposal": 52,
        "factor_core": fc,
        "static_blend": stc,
        "shadow_nifty50": {**sh, "latest_nav": round(float(panel.bench[-1]), 4)},
        "alpha_vs_nifty50_bps": round((fc["return_pct"] - sh["return_pct"]) * 100.0, 1),
        "alpha_vs_nifty50_inr": round(fc["pnl_inr"] - sh["pnl_inr"], 2),
        "static_alpha_vs_nifty50_bps": round((stc["return_pct"] - sh["return_pct"]) * 100.0, 1),
        "dynamic_vs_static_bps": round((fc["return_pct"] - stc["return_pct"]) * 100.0, 1),
    }

    rdir = _paper_reports_dir(cfg)
    (rdir / "paper_scorecard.json").write_text(json.dumps(out, indent=2, default=str))
    (rdir / "paper_scorecard.md").write_text(_render_scorecard_md(out))
    return out


def paper_backtest(cfg: dict, panel: FactorPanel | None = None, refresh: bool = True) -> dict[str, Any]:
    """Run causal walk-forward backtest of Dynamic Factor Core+ vs Nifty 50 Direct SIP."""
    data_dir = cfg.path("data_dir")
    panel = panel or load_factor_panel(cfg, data_dir, refresh=refresh)
    res = backtest_factor_core(panel, cfg)
    rdir = _paper_reports_dir(cfg)
    (rdir / "factor_backtest.json").write_text(json.dumps(res, indent=2, default=str))
    (rdir / "factor_backtest.md").write_text(_render_backtest_md(res))
    return res


def _render_plan_md(dec: FactorDecision, out: dict) -> str:
    lines = [
        f"# DRY PAPER RUN — Weekly Factor Core+ Plan ({dec.asof})",
        "",
        f"> **{out['status']}**",
        "",
        f"**Mode:** DRY PAPER RUN · **Budget:** ₹{dec.budget_inr:.0f} · **Regime:** `{dec.regime}` · **Tier:** {out['capital_tier']['label']} · **DP Charges:** ₹0",
        f"**Circuit Breaker:** {'PASS' if out['circuit_breaker']['ok'] else 'HALTED — ' + '; '.join(out['circuit_breaker']['alerts'])} · **Coin Cut-off:** {out['coin_cutoff']['message']}",
        "",
        "## Buy Order (for Fo / Zerodha Coin dry run)",
        "",
        "| Fund Key | Scheme Name | ISIN | Amount ₹ | Ref NAV | Est. Units | Why |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for o in dec.orders:
        lines.append(
            f"| `{o.fund_key}` | {o.fund_name} | `{o.isin}` | ₹{o.amount_inr:.0f} | ₹{o.ref_nav:.4f} | {o.est_units:.4f} | {o.reason} |"
        )
    lines += [
        "",
        f"> {dec.explanation}",
        "",
        "## Dynamic Factor Signals & Weights",
        "",
        "| Fund | Role | NAV | 6m | 12m | Vol 6m | Mom VA | >200DMA | DD 52w | Current Wt | Target Wt |",
        "|---|---|---:|---:|---:|---:|---:|:---:|---:|---:|---:|",
    ]
    for k, s in dec.signals.items():
        r6 = f"{s['r6m']*100:+.1f}%" if s["r6m"] is not None else "–"
        r12 = f"{s['r12m']*100:+.1f}%" if s["r12m"] is not None else "–"
        lines.append(
            f"| `{k}` | {s['role']} | ₹{s['nav']:.2f} | {r6} | {r12} | {s['vol6m']*100:.1f}% | {s['mom_va']:+.2f} | "
            f"{'yes' if s['above200'] else 'no'} | {s['dd52w']*100:.1f}% | {dec.current_weights[k]:.1%} | **{dec.target_weights[k]:.1%}** |"
        )
    lines += [
        "",
        "## Next Step for Fo",
        "Run `nsepipe paper buy` to record this dry paper fill (and the matched Nifty 50 shadow fill), then check `nsepipe paper status` after 1 week.",
    ]
    return "\n".join(lines) + "\n"


def _render_scorecard_md(out: dict) -> str:
    fc, st, bm = out["factor_core"], out["static_blend"], out["shadow_nifty50"]
    lines = [
        f"# DRY PAPER RUN — Scorecard (as of {out['asof']})",
        "",
        f"> **{out['status']}** · forward record: {out['weeks_of_forward_record']} / "
        f"{out['weeks_needed_before_proposal']} weeks. The real plan is `reports/latest/recommendation.md`.",
        "",
        f"Started: `{out['started'] or 'not started'}` · paper buys logged: **{out['n_paper_buys']}** "
        "(orders fill at the next published NAV; unfilled ones are counted at cost)",
        "",
        "| Book | Invested ₹ | Value ₹ | Pending ₹ | P&L ₹ | Return % |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, b in (("Dynamic Factor Core+", fc), ("Static factor blend", st), ("Shadow Nifty 50 SIP", bm)):
        lines.append(f"| {name} | ₹{b['invested_inr']:.2f} | ₹{b['value_inr']:.2f} | ₹{b['pending_inr']:.2f} | "
                     f"₹{b['pnl_inr']:+.2f} | {b['return_pct']:+.2f}% |")
    lines += ["", f"Dynamic vs Nifty: **{out['alpha_vs_nifty50_bps']:+.1f} bps** (₹{out['alpha_vs_nifty50_inr']:+.2f}) · "
                  f"static vs Nifty: {out['static_alpha_vs_nifty50_bps']:+.1f} bps · dynamic vs static: "
                  f"{out['dynamic_vs_static_bps']:+.1f} bps", "", "## Dynamic book holdings", "",
              "| Fund | Units | Latest NAV | Value ₹ |", "|---|---:|---:|---:|"]
    for h in fc["holdings"]:
        lines.append(f"| `{h['fund_key']}` | {h['units']:.4f} | ₹{h['latest_nav']:.4f} | ₹{h['value_inr']:.2f} |")
    return "\n".join(lines) + "\n"


def _render_backtest_md(res: dict) -> str:
    lines = [
        f"# Dynamic Factor Core+ — Causal Walk-Forward Backtest ({res['start']} → {res['end']})",
        "",
        f"Weekly budget: ₹{res['weekly_inr']:.0f} · {res['n_weeks']} weeks · T+1 NAV fills · 0.005% MF stamp duty · ₹0 DP charges · ₹0 STCG (inflow-only rebalancing).",
        "",
        "| Strategy | XIRR | TWR CAGR | Max DD | Sharpe | Sortino | Calmar | Final Value | Contributed |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, label in [
        ("dynamic_factor_core", "**Dynamic Factor Core+**"),
        ("static_factor_blend", "Static Factor Blend"),
        ("nifty50_direct_sip", "Nifty 50 Direct SIP"),
    ]:
        s = res[key]
        lines.append(
            f"| {label} | {s['xirr']*100:.2f}% | {s['twr_cagr']*100:.2f}% | {s['max_dd']*100:.2f}% | "
            f"{s['sharpe']:.2f} | {s['sortino']:.2f} | {s['calmar']:.2f} | ₹{s['final_value']:,.0f} | ₹{s['contributed']:,.0f} |"
        )
    lines += [
        "",
        f"**Excess XIRR vs Nifty 50 Direct SIP:** `{res['excess_xirr_dynamic_vs_nifty']*100:+.2f}%/yr` · "
        f"**Excess TWR CAGR:** `{res['excess_twr_dynamic_vs_nifty']*100:+.2f}%/yr`",
        "",
        "## Calendar Years (TWR)",
        "",
        "| Year | Dynamic Factor Core+ | Static Factor Blend | Nifty 50 Direct SIP | Dynamic vs Nifty |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in res["calendar_years"]:
        lines.append(
            f"| {row['year']} | {row['dynamic_factor_core']*100:+.2f}% | {row['static_factor_blend']*100:+.2f}% | "
            f"{row['nifty50_direct_sip']*100:+.2f}% | {row['dynamic_vs_nifty']*100:+.2f}% |"
        )
    return "\n".join(lines) + "\n"
