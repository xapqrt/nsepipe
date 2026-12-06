"""Render gate_result.json (v2) as the human-readable backtest report."""
from __future__ import annotations

import math


def f(x, fmt="{:.2%}"):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "–"
    try:
        return fmt.format(x)
    except (ValueError, TypeError):
        return str(x)


def render_backtest(r: dict, cfg) -> str:
    L = []
    sel = r["selected"]
    ch = r["chooser"]
    en = r.get("enactment", {})
    L += ["# Backtest gate report (v2: nested walk-forward chooser)", "",
          f"Generated {r['generated']} on NSE data through {r['data_last_day']}. {r.get('n_simulations', '?')} "
          f"simulations in lockstep (every registered candidate, every ±20% parameter neighbour, rebalance "
          f"phases, the chooser, robustness). All numbers after Zerodha charges, slippage, limit orders, whole "
          f"shares, dividends, corporate actions and **capital-gains tax** (FIFO, historical regimes).", "",
          f"## Verdict: gate {'PASS' if r['gate_pass'] else 'FAIL'} · proposed core `{sel['core']}`, play "
          f"`{sel['play'] or 'DISABLED'}` · enacted core `{en.get('enacted', {}).get('core', '?')}`, play "
          f"`{en.get('enacted', {}).get('play') or 'DISABLED'}`", ""]
    if en:
        L.append(f"- Enactment: {en.get('reason')}")
    reg = r["registry"]
    L.append(f"- Pre-registration: {'intact' if reg['ok'] else 'PROBLEMS: ' + '; '.join(reg['problems'])} "
             f"({reg['n_entries']} hypotheses; retro-registered: {', '.join(reg['retro']) or 'none'})")
    c = r["verdict"]["core"]["core_sip_matches_index"]
    L.append(f"- core_sip tracks the index: OOS XIRR {f(c['oos_xirr'])} vs Nifty 50 TRI {f(c['bench_oos_xirr'])} "
             f"(tolerance {f(c['tolerance'])}) → {'yes' if c['pass'] else 'NO'}")
    L.append(f"- Firewall + chooser proof suite: {r['firewall_tests'].get('summary')}")
    L += ["", "## The walk-forward chooser", "",
          f"Each January from {ch['params']['first_selection_year']} the chooser picks core and play using only data "
          f"up to that day: trailing excess over core_sip > 0, Deflated Sharpe ≥ {ch['params']['min_dsr']}, and flat "
          f"under ±{ch['params']['flat_frac']:.0%} parameter wiggles. Otherwise it keeps the base.", "",
          "| Selection date | Core | Play | Why (core / play) |", "|---|---|---|---|"]
    for p in ch["picks"]:
        L.append(f"| {p['date']} | {p['core']} | {p['play'] or '–'} | {p['core_reason']} / {p['play_reason']} |")
    np_ = ch["now_pick"]
    L += [f"| **now** | **{np_['core']}** | **{np_['play'] or '–'}** | {np_['core_reason']} / {np_['play_reason']} |", ""]
    o = ch["outer"]
    L += [f"**Chooser out-of-sample ({r['windows']['chooser_outer'][0]} → {r['windows']['chooser_outer'][1]}):** "
          f"XIRR {f(o['chooser'].get('xirr'))} vs core_sip {f(o['core_sip'].get('xirr'))} "
          f"(excess {f(o.get('excess_xirr'))}); DSR of weekly excess {f(o['dsr'].get('dsr'), '{:.2f}')}; "
          f"stationary-bootstrap p = {f(o['bootstrap'].get('p'), '{:.3f}')}, 90% CI of mean weekly excess "
          f"{f((o['bootstrap'].get('ci90') or [None])[0], '{:.4%}')} … {f((o['bootstrap'].get('ci90') or [None, None])[1], '{:.4%}')}.",
          ""]
    spa = ch.get("spa", {})
    if spa and "consistent" in spa:
        L.append(f"**Hansen SPA** (H0: nothing tested beats core_sip) over {spa['n_models']} weekly series: "
                 f"p = {spa['consistent']:.3f} (consistent), {spa['lower']:.3f} (lower), {spa['upper']:.3f} (upper).")
        L.append("")
    L += ["Adoption checks: " + ", ".join(f"{k} = {'✓' if v else '✗'}" for k, v in ch["adopt_checks"].items())
          + f" → chooser **{'ADOPTED' if ch['adopted'] else 'NOT adopted'}**.", ""]

    L += ["## Flatness (full sample, ±20% one-at-a-time)", "",
          "| Family | Candidate | Ann. excess vs core_sip | DSR | Flat? | Eligible? | Reason |", "|---|---|---|---|---|---|---|"]
    for fam in ("core", "play"):
        for k, v in r["flatness_full_sample"][fam].items():
            L.append(f"| {fam} | {k} | {f(v['ann_excess'])} | {f(v['dsr'], '{:.2f}')} | {'yes' if v['flat'] else 'no'} | "
                     f"{'yes' if v['eligible'] else 'no'} | {v['reason']} |")
    L += [""]

    fw = r.get("forward_shadow", {})
    if fw:
        L += ["## Forward shadow record (the only genuinely unseen data)", "",
              "| Candidate | Registered | Weeks since | Ann. excess vs core_sip |", "|---|---|---|---|"]
        for k, v in fw.items():
            L.append(f"| {k} | {v['registered']} | {v['weeks']} | {f(v.get('ann_excess'))} |")
        L += ["", f"A play pick needs ≥ {ch['params'].get('min_forward_weeks', 0)} forward weeks with positive excess "
                  f"before it can be adopted.", ""]

    def table(window: str, title: str):
        L.extend([f"### {title}", "",
                  "| Strategy | XIRR | TWR CAGR | Max DD | Sharpe | Vol | Hit rate vs TRI | Final value | Contributed |",
                  "|---|---|---|---|---|---|---|---|---|"])
        rows = [("**Nifty 50 TRI (same flows, frictionless, untaxed)**", r["benchmark_nifty50_tri"][window], None),
                ("Nifty 50 price index (same flows)", r["benchmark_nifty50_price"][window], None)]
        bf = r.get("benchmark_index_fund", {}).get(window)
        if bf:
            rows.append(("UTI Nifty 50 index fund NAV (same flows)", bf, None))
        for name, s in r["runs"].items():
            if window not in s:
                continue
            hr = s["hit_rate_weekly_vs_tri"] if window == "full" else s.get("hit_rate_oos") if window == "oos" else None
            rows.append((name, s[window], hr))
        for name, s, hr in rows:
            L.append(f"| {name} | {f(s.get('xirr'))} | {f(s.get('twr_cagr'))} | {f(s.get('max_dd'))} | "
                     f"{f(s.get('sharpe'), '{:.2f}')} | {f(s.get('vol'))} | {f(hr, '{:.0%}')} | "
                     f"₹{f(s.get('final_value'), '{:,.0f}')} | ₹{f(s.get('contributed'), '{:,.0f}')} |")
        L.append("")

    L += ["## Transparency tables (v1 single split: select on 2013–19, check 2020+)", ""]
    table("is", "In-sample 2013–2019")
    table("oos", "Out-of-sample 2020–today")
    table("full", "Full period")
    L += ["### Costs, tax and turnover", "",
          "| Strategy | Charges ₹ | % of contributions | Annual sell turnover | Buys | Sells | Play buys beating Nifty TRI over 26w |",
          "|---|---|---|---|---|---|---|"]
    for name, s in r["runs"].items():
        t = s["turnover"]
        L.append(f"| {name} | {f(t.get('charges'), '{:,.0f}')} | {f(t.get('charges_pct_of_contrib'))} | "
                 f"{f(t.get('sell_turnover_annual'), '{:.1%}')} | {t.get('n_buys')} | {t.get('n_sells')} | "
                 f"{f(s.get('play_buy_hit_rate_26w'), '{:.0%}')} |")
    L += ["", "### Play candidates (phase-averaged)", "",
          "| Candidate | IS XIRR | OOS XIRR | Beats core IS | Beats core OOS | Ann. excess | Phase spread | DSR (all trials ever) | Flat |",
          "|---|---|---|---|---|---|---|---|---|"]
    for pl, cnd in r["verdict"]["play"]["candidates"].items():
        ps = cnd.get("phase_spread_ann_excess", {})
        L.append(f"| {pl} | {f(cnd['is_xirr'])} | {f(cnd['oos_xirr'])} | {cnd['beats_core_is']} | {cnd['beats_core_oos']} | "
                 f"{f(cnd['excess_ann_mean'])} | {f(ps.get('min'))} … {f(ps.get('max'))} | "
                 f"{f(cnd['dsr'].get('dsr'), '{:.2f}')} | {'yes' if cnd.get('flat_full_sample') else 'no'} |")
    pf, pa = r["verdict"]["play"]["pbo_play_family"], r["verdict"]["play"]["pbo_all_trials"]
    L += ["", f"- PBO (CSCV) play family {f(pf.get('pbo'), '{:.2f}')}, all centres {f(pa.get('pbo'), '{:.2f}')}. "
              f"Cumulative trials ever (code-aware): {r.get('cumulative_trials_ever', '–')}.", ""]
    rb = r["robustness"]
    L += ["### Robustness of the final configuration", "",
          f"- Cost stress (3× slippage, 2× DP): full XIRR {f(rb['cost_stress']['full']['xirr'])}, OOS "
          f"{f(rb['cost_stress']['oos']['xirr'])}.",
          f"- Fresh start at the OOS date: XIRR {f(rb['fresh_start_oos']['strategy']['xirr'])} vs Nifty 50 TRI "
          f"{f(rb['fresh_start_oos']['nifty50_tri']['xirr'])}.",
          f"- Determinism: {rb['determinism']['identical_decisions']} (hash `{rb['determinism']['hash'][:16]}`).", "",
          "### Calendar years (final configuration, TWR, after tax)", "", "| Year | Strategy | Nifty 50 TRI | Excess |",
          "|---|---|---|---|"]
    for y in r["calendar_years"]:
        L.append(f"| {y['year']} | {f(y['strategy'])} | {f(y['nifty50_tri'])} | {f(y['excess'])} |")
    L += ["", "## What 14 years of data can and cannot show", "",
          "The best stock sleeve's excess return has an information ratio around 0.3 a year. Proving an edge that "
          "small at the usual t ≈ 2 would take decades of data, and every extra candidate raises the bar. So the "
          "default is the index, and a stock sleeve can only be switched on with a forward (post-registration) "
          "record, at the annual enactment date, after two agreeing gate runs.", "",
          "## Data limitations", "",
          "- Universe rebuilt weekly from NSE bhavcopies (delisted names included); suspended-then-delisted stocks "
          "are liquidated at their last price.",
          "- Corporate actions from NSE's history; demergers approximated by crediting the opening gap; bonus shares "
          "taxed as if they were a split (slightly under-states tax for sleeves that sell bonus shares).",
          "- Benchmark TRI approximated from price + published dividend yield (a real index fund is shown as a check); "
          "the benchmark is untaxed because it never sells — the same holds for core_sip.",
          "- Delivery % and insider data are lagged one session (both publish in the evening). Insider history "
          "starts mid-2015 (SEBI PIT 2015), so insider_buy has a shorter record. MF flows are not integrated "
          "(AMFI reports are not machine-readable from a script).",
          "- The builder (an LLM) knows market history to mid-2026. Registration timestamps cannot rule out "
          "hindsight in a candidate's design; only the forward shadow record is clean.", ""]
    return "\n".join(L)
