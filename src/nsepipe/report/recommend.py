"""The weekly recommendation, written for a human who has two minutes."""
from __future__ import annotations

import math


def _r(x, fmt="{:,.0f}", none="–"):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return none
    return fmt.format(x)


def _pct(x, d=1):
    return _r(x, "{:+.%df}%%" % d if False else "{:.%d%%}" % d)


def conviction(o: dict, a: dict) -> str:
    if o["sleeve"] == "core":
        return "High (index)"
    wl = {w["symbol"]: w for w in a.get("watchlist", [])}
    w = wl.get(o["symbol"])
    if o["qty"] < 0:
        return "Rule-based exit"
    if not w:
        return "Medium"
    sc = w.get("mom_score") or 0
    trend = w.get("above200")
    if sc > 1.0 and trend:
        return "Medium-high"
    if sc > 0.5:
        return "Medium"
    return "Low"


PAPER_BANNER = ("> 🧪 **PAPER TRADING ONLY — do NOT place this order on Zerodha.** The pipeline fills it on paper "
                "at the next session's open with modelled costs and slippage. Real money is switched off "
                "(`trading_mode: paper` in config/config.yaml; only you can change it).")


def render_recommendation(a: dict, cfg) -> str:
    n = a["notes"]
    L = []
    paper = a.get("trading_mode", "paper") != "live"
    status = "OFFICIAL weekly decision" if a["official"] else "PROVISIONAL (week not closed yet; may change)"
    g = a["gate"]
    gate_txt = (f"gate {'PASSED' if g.get('pass') else 'FAILED'} {g.get('age_days', '?')} days ago"
                if g.get("exists") else "NO GATE RESULT (run `nsepipe backtest`) - defaulting to index only")
    prop = g.get("proposed") or {}
    if g.get("exists") and prop and (prop.get("core"), prop.get("play")) != (a["core"], a["play"]):
        gate_txt += (f" · latest gate PROPOSES core `{prop.get('core')}` / play `{prop.get('play') or 'none'}` "
                     f"(not enacted yet: annual cadence + hysteresis)")
    title = (f"# Paper trade — fills on paper at the {a['fill_session']} open (prices as of close {a['asof']})" if paper
             else f"# Weekly plan — buy on {a['fill_session']} (prices as of close {a['asof']})")
    L += [title, "", *([PAPER_BANNER, ""] if paper else []),
          f"**{status}** · week #{a['week_no']} · core = `{a['core']}` · play = `{a['play'] or 'disabled'}` · {gate_txt}",
          "", *([] if paper else ["> Research output only. Nothing here places orders. You decide and you execute on Zerodha.", ""])]

    # -------------------------------------------------- the 2-minute part
    L += ["## Paper orders" if paper else "## Do this", ""]
    buys = [o for o in a["orders"] if o["qty"] > 0]
    sells = [o for o in a["orders"] if o["qty"] < 0]
    if not a["orders"]:
        L += ["**No trade this week.** Cash is carried forward (whole-share prices exceed what is available, "
              "or every rule says wait).", ""]
    else:
        L += ["| # | Action | Symbol | Qty | Limit ≤/≥ | ≈ Value | ≈ Charges | Sleeve | Conviction |",
              "|---|---|---|---|---|---|---|---|---|"]
        for i, o in enumerate(sells + buys, 1):
            L.append(f"| {i} | {'PAPER ' + o['side'] if paper else o['side']} | **{o['symbol']}** | {abs(o['qty'])} | ₹{o['limit_price']:,.2f} | "
                     f"₹{o['est_value']:,.0f} | ₹{o['est_charges']:,.2f} | {o['sleeve']} | {conviction(o, a)} |")
        L.append("")
        spend = sum(o["est_value"] + o["est_charges"] for o in buys)
        if paper:
            L.append(f"Estimated paper spend ₹{spend:,.0f}. Filled on paper at the next open if within the "
                     f"limit (1% from the last close), exactly as the backtest would; otherwise skipped.")
        else:
            L.append(f"Estimated spend ₹{spend:,.0f}. Use a LIMIT order at or better than the limit shown "
                     f"(1% from the last close); if it does not fill, skip it — next week's plan accounts for cash.")
        if sells:
            L.append("Sells first (CNC/delivery). Each scrip sold costs a ₹15.34 DP charge regardless of size.")
        L.append("")
    st = a["state"]
    L += [f"{'Paper cash after this plan' if paper else 'Cash after this plan stays in your Zerodha balance'}: core reserve ≈ ₹{st['core_cash'] - sum(o['est_value'] + o['est_charges'] for o in buys if o['sleeve']=='core'):,.0f}, "
          f"play ≈ ₹{n.get('play_cash_left', st['play_cash']):,.0f}.", ""]

    # -------------------------------------------------- why
    L += ["## Why", "", f"- **Core:** {n.get('core_explanation', '')}"]
    if a["play"]:
        L.append(f"- **Play:** {n.get('play_explanation', '')}")
        tg = n.get("play_targets") or []
        if tg:
            L.append(f"- Current play targets: {', '.join(tg)}"
                     + (" (reviewed this week)" if n.get("play_rebalanced") else ""))
        if tg and not any(o["sleeve"] == "play" and o["qty"] > 0 for o in a["orders"]) and n.get("play_market_ok", True):
            wl = {w["symbol"]: w.get("price") for w in a.get("watchlist", [])}
            prices = [wl[s] for s in tg if wl.get(s)]
            cheapest = f" (cheapest target ≈ ₹{min(prices):,.0f})" if prices else ""
            L.append(f"- No stock bought this week: play cash ₹{n.get('play_cash_left', 0):,.0f} is below one whole "
                     f"share of an under-weight target{cheapest}, or the 20% cap is full. It accumulates.")
        if not n.get("play_market_ok", True):
            L.append("- Play buys are paused: the market trend filter is off (Nifty 50 below its 200-day average).")
        for s, why in (n.get("play_sells") or {}).items():
            L.append(f"- Exit {s}: {why}")
        for s, sc in (n.get("news_vetoed") or {}).items():
            L.append(f"- {s} skipped this week: news score {sc:+.2f} is below the veto threshold.")
        for s, why in (n.get("play_no_buy") or {}).items():
            L.append(f"- {s} not bought this week: {why}.")
        for s, sc in (n.get("news_shadow_vetoes") or {}).items():
            L.append(f"- (shadow) news would veto {s} (score {sc:+.2f}); not acted on — the veto is untested.")
    else:
        L.append("- **Play:** disabled — no stock-picking rule passed the backtest gate after costs. "
                 "All money goes to the index ETF.")
    L += ["", "## What would change its mind", "", f"- Core: {n.get('core_change_mind', '')}"]
    if a["play"]:
        pc = cfg["strategies"]["play_candidates"].get(a["play"], {})
        k, buf = pc.get("top_k", 5), pc.get("hold_buffer", 3)
        L += [f"- A holding is sold only at a review if its rank falls below top {int(k * buf)} or it leaves the "
              f"liquid universe; reviews every {pc.get('rebalance_weeks', 26)} weeks.",
              f"- Play is hard-capped at {a['play_cap']:.0%} of the portfolio; currently {a['play_weight']:.1%}.",
              "- Strongly negative, relevant news (fraud, SEBI order, default, auditor exit) demotes a pick.",
              "- A failed monthly gate re-run disables play automatically."]
    L.append("")

    # -------------------------------------------------- portfolio
    L += ["## Portfolio — " + (a.get("state_source") or ""), ""]
    if a["holdings"]:
        L += ["| Symbol | Sleeve | Qty | Price | Value | Weight |", "|---|---|---|---|---|---|"]
        for h in a["holdings"]:
            L.append(f"| {h['symbol']} | {h['sleeve']} | {h['qty']} | ₹{_r(h['price'], '{:,.2f}')} | "
                     f"₹{_r(h['value'])} | {_r(h['weight'], '{:.1%}')} |")
        L.append("")
    L.append(f"Total ≈ ₹{a['total_value']:,.0f} incl. cash; contributed ₹{st['contributed']:,.0f}.")
    if a.get("pending_from_last_week"):
        L.append(f"Note: last week's orders ({len(a['pending_from_last_week'])}) are assumed to fill at the next open.")
    L.append("")

    # -------------------------------------------------- market
    m = a["market"]
    L += ["## Market context", ""]
    if "level" in m:
        L.append(f"- Nifty 50 {m['level']:,.0f} ({_r(m.get('chg_1w'), '{:+.1%}')} 1w, {_r(m.get('chg_1y'), '{:+.1%}')} 1y), "
                 f"{'above' if m.get('above_200dma') else 'BELOW'} its 200-day average, "
                 f"{_r(m.get('off_52w_high'), '{:.1%}')} below its 52-week high.")
    if "pe" in m:
        L.append(f"- P/E {m['pe']:.1f} = {_r(m.get('pe_pct_5y'), '{:.0%}')} percentile of the last 5 years.")
    if "vix" in m:
        L.append(f"- India VIX {m['vix']:.1f} ({_r(m.get('vix_pct_1y'), '{:.0%}')} percentile of the last year).")
    if m.get("adrs"):
        ad = m["adrs"]["adrs"]
        L.append("- US ADRs last session: " + ", ".join(f"{k} {v['last_change']:+.1%}" for k, v in ad.items()))
    if m.get("fii_dii"):
        L.append("- FII/DII (latest NSE print): " + "; ".join(
            f"{r.get('category', '')} net {r.get('netValue', '')} cr ({r.get('date', '')})" for r in m["fii_dii"][-2:]))
    L.append("")

    # -------------------------------------------------- alerts
    al = a.get("alerts") or {}
    if any(al.get(k) for k in al):
        L += ["## Alerts (last 7 days, liquid universe + your holdings — context, not orders)", ""]
        for x in al.get("unexplained_jumps_held", []):
            L.append(f"- ⚠️ {x['symbol']}: unexplained raw price jump ×{x['raw_ratio']:.2f} on {x['date']} — check corporate actions")
        for x in al.get("upcoming_actions_held", []):
            L.append(f"- 📅 {x['symbol']}: {x['subject']} (ex-date {x['exDate']})")
        for x in al.get("insider", []):
            L.append(f"- 👤 Insiders {'BOUGHT' if x['net_value_cr'] > 0 else 'SOLD'} {x['symbol']}: net ₹{abs(x['net_value_cr']):.2f} cr in the open market")
        for x in al.get("sast", [])[-5:]:
            L.append(f"- 🏛️ SAST {x['symbol']}: {x['acquirer']} {'(promoter-flagged) ' if x['promoter'] else ''}{x['pct_change']:+.2f}% stake ({x['date']})")
        for kind in ("block", "bulk"):
            for x in al.get(kind, [])[:5]:
                L.append(f"- 💼 {kind} deal {x['symbol']}: {x['client']} {x['side']} ₹{x['value_cr']:.1f} cr ({x['date']})")
        for x in al.get("delivery_spikes", []):
            L.append(f"- 📦 {x['symbol']}: delivery {x['deliv20']}% (20d) vs {x['deliv250']}% norm (z {x['z']:+.1f})")
        L.append("")

    # -------------------------------------------------- watchlist
    if a.get("watchlist"):
        L += ["## Watchlist — top of the liquid universe by momentum score", "",
              "| Symbol | Price | 6m | 12m | Vol 1y | Score | RSI14 | >200DMA | Off 52w high | Deliv z | Insider 60d ₹cr | News |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for w in a["watchlist"]:
            ns = a.get("news_scores", {}).get(w["symbol"])
            L.append(f"| {w['symbol']} | {_r(w['price'], '{:,.1f}')} | {_r(w['r6m'], '{:+.0%}')} | "
                     f"{_r(w['r12m'], '{:+.0%}')} | {_r(w['vol1y'], '{:.0%}')} | {_r(w['mom_score'], '{:.2f}')} | "
                     f"{_r(w.get('rsi14'), '{:.0f}')} | {'yes' if w.get('above200') else 'no'} | "
                     f"{_r(w.get('pct_off_high'), '{:.0%}')} | {_r(w.get('deliv_z'), '{:+.1f}')} | "
                     f"{_r((w.get('insider_net_60d') or 0) / 1e7, '{:+.2f}')} | {_r(ns, '{:+.2f}')} |")
        L.append("")
    if a.get("news"):
        L += ["## News flags (relevance-weighted, last few days)", ""]
        flagged = [x for x in a["news"] if x["red_flag"] or abs(x["sentiment"]) >= 0.5][:8]
        for x in flagged or a["news"][:5]:
            L.append(f"- {'🚩 ' if x['red_flag'] else ''}**{x['symbol']}** ({x['sentiment']:+.2f}) "
                     f"{x['title']} ([link]({x['link']}))")
        L.append("")

    # -------------------------------------------------- health
    L += ["## Data & system health", "",
          f"- Data through {a['data']['last_day']} ({a['data']['symbols']} symbols, {a['data']['days']} sessions); "
          f"{a['data']['stale_sessions']} session(s) behind; {len(a['data']['gaps'])} gap(s) in the last 400 sessions.",
          "- Feeds: " + ", ".join(f"{k} {'ok' if v else 'FAILED'}" for k, v in a["feeds"].items()),
          f"- Recommendation hash `{a['rec_hash']}` · config `{a['config_digest']}`",
          "- See `self_review.md` for what to change before the next run.", ""]
    fa = a.get("fill_audit") or {}
    if paper:
        sc = a.get("scorecard") or {}
        L += ["## Paper book", "",
              f"- Paper value ₹{a['total_value']:,.0f} on ₹{st['contributed']:,.0f} contributed"
              + (f"; paper XIRR {_r(sc.get('paper_xirr'), '{:.1%}')} vs Nifty 50 with the same cash flows "
                 f"{_r(sc.get('index_same_flows_xirr'), '{:.1%}')}" if sc.get("paper_xirr") is not None else
                 " (XIRR shown once there are a few weeks of history)") + ".",
              f"- {len(a.get('paper_trades') or [])} paper trade(s) so far; full log in `reports/latest/paper_trades.csv`.",
              "- To go live later: you (not an agent) set `trading_mode: live`, then record real buys with "
              "`nsepipe fill`.", ""]
        return "\n".join(L)
    if fa.get("n_fills"):
        L += ["## Execution audit (your recorded fills vs the plan)", "",
              f"- Fill rate {_r(fa.get('fill_rate'), '{:.0%}')} of judged orders; median slippage vs the next open "
              f"{_r(fa.get('median_slip_vs_open_bps'), '{:+.0f}')} bps (backtest assumes "
              f"{fa['assumed_slippage_bps']['etf']:g} bps for the ETF); {len(fa.get('unrecommended_fills', []))} unplanned fill(s).", ""]
    else:
        L += ["Record each real buy with `nsepipe fill NIFTYBEES 1 <price>` so slippage and fill rate get audited.", ""]
    return "\n".join(L)
