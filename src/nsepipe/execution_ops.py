"""Indian Execution, Microstructure & Capital-Tier Operations (#31–#35, #40):
  * #31 Zerodha Coin 2:00 PM IST NAV cut-off guard
  * #32 SEBI ASM / GSM surveillance hard-veto list parser
  * #33 MFCentral / CAMS / KFintech CAS statement text parser
  * #34 T-3 corporate action calendar pre-alerts
  * #35 Implementation shortfall attribution (gap vs limit-miss vs delay)
  * #40 Automated 4-tier Capital Milestone Playbook (<50k, 50k-2.5L, 2.5L-10L, >10L)
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

import pandas as pd

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def coin_nav_cutoff_status(now: dt.datetime | None = None) -> dict[str, Any]:
    """Check Zerodha Coin 2:00 PM IST same-day NAV cut-off (recommend payment by 1:45 PM IST)."""
    now_ist = (now or dt.datetime.now(IST)).astimezone(IST)
    cutoff_warn = now_ist.replace(hour=13, minute=45, second=0, microsecond=0)
    cutoff_hard = now_ist.replace(hour=14, minute=0, second=0, microsecond=0)
    is_weekend = now_ist.weekday() >= 5

    if is_weekend:
        return {"same_day_nav": False, "status": "WEEKEND", "message": "Market closed; Coin order will get Monday NAV if funded before 1:45 PM IST."}
    if now_ist <= cutoff_warn:
        mins = int((cutoff_hard - now_ist).total_seconds() // 60)
        return {"same_day_nav": True, "status": "SAME_DAY_OK", "minutes_to_cutoff": mins,
                "message": f"Fund Zerodha Coin UPI within {mins} min (before 1:45 PM IST) for today's NAV."}
    if now_ist <= cutoff_hard:
        return {"same_day_nav": True, "status": "CUTOFF_IMMINENT", "minutes_to_cutoff": int((cutoff_hard - now_ist).total_seconds() // 60),
                "message": "URGENT: < 15 min to 2:00 PM IST Coin NAV cut-off; UPI settlement may slip to T+1."}
    return {"same_day_nav": False, "status": "AFTER_CUTOFF", "minutes_to_cutoff": 0,
            "message": "Past 2:00 PM IST cut-off; order will receive next business day (T+1) NAV."}


def parse_sebi_surveillance_csv(csv_path: str | Path) -> set[str]:
    """Parse NSE ASM or GSM surveillance CSV into an uppercase symbol veto set."""
    df = pd.read_csv(csv_path)
    sym_col = next((c for c in df.columns if "symbol" in c.lower()), None)
    if not sym_col:
        return set()
    return {str(s).strip().upper() for s in df[sym_col].dropna() if str(s).strip()}


def is_surveillance_vetoed(symbol: str, asm_symbols: set[str], gsm_symbols: set[str]) -> tuple[bool, str]:
    s = symbol.strip().upper()
    if s in gsm_symbols:
        return True, f"{s} is on SEBI GSM (Graded Surveillance Measure) list — hard veto."
    if s in asm_symbols:
        return True, f"{s} is on SEBI ASM (Additional Surveillance Measure) list — hard veto."
    return False, "clear"


_CAS_LINE_RE = re.compile(
    r"(?P<date>\d{2}-[A-Za-z]{3}-\d{4})\s+(?P<desc>Purchase|Systematic Investment|SIP).*?"
    r"(?P<amt>[\d,]+\.\d{2})\s+(?P<units>[\d,]+\.\d{3,4})\s+(?P<nav>[\d,]+\.\d{2,4})",
    re.I,
)


def parse_mfcentral_cas_text(text: str) -> list[dict[str, Any]]:
    """Extract Direct MF purchase rows from MFCentral / CAMS / KFintech CAS text."""
    rows = []
    for m in _CAS_LINE_RE.finditer(text):
        d = dt.datetime.strptime(m.group("date"), "%d-%b-%Y").date()
        rows.append({
            "date": str(d),
            "type": m.group("desc").strip(),
            "amount_inr": float(m.group("amt").replace(",", "")),
            "units": float(m.group("units").replace(",", "")),
            "nav": float(m.group("nav").replace(",", "")),
        })
    return rows


def upcoming_corporate_action_alerts(
    ca_df: pd.DataFrame,
    held_symbols: set[str],
    asof: dt.date,
    lookahead_days: int = 3,
) -> list[dict[str, Any]]:
    """Emit T-3 pre-alerts for upcoming splits, bonuses, rights, or dividends on held stocks."""
    if ca_df.empty or not held_symbols:
        return []
    df = ca_df.copy()
    df["ex_date"] = pd.to_datetime(df["ex_date"]).dt.date
    held = {s.upper() for s in held_symbols}
    end = asof + dt.timedelta(days=lookahead_days)
    hit = df[df["symbol"].str.upper().isin(held) & (df["ex_date"] >= asof) & (df["ex_date"] <= end)]
    alerts = []
    for _, r in hit.iterrows():
        alerts.append({
            "symbol": str(r["symbol"]).upper(),
            "ex_date": str(r["ex_date"]),
            "days_away": (r["ex_date"] - asof).days,
            "action": str(r.get("purpose", "corporate action")),
        })
    return alerts


def attribute_implementation_shortfall(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Decompose live-vs-backtest drag into open-gap, limit-miss, and delay components (bps).
    Each row: {ref_close, next_open, fill_price, filled, next_week_close, delay_days}."""
    gap_bps, delay_bps, miss_bps = [], [], []
    for r in rows:
        rc = float(r["ref_close"])
        op = float(r["next_open"])
        if rc <= 0 or op <= 0:
            continue
        gap_bps.append((op / rc - 1.0) * 1e4)
        if r.get("filled", True) and r.get("fill_price"):
            fp = float(r["fill_price"])
            delay_bps.append((fp / op - 1.0) * 1e4)
        elif r.get("next_week_close"):
            nwc = float(r["next_week_close"])
            miss_bps.append((nwc / op - 1.0) * 1e4)
    return {
        "n_orders": len(rows),
        "avg_open_gap_bps": round(float(sum(gap_bps) / len(gap_bps)), 1) if gap_bps else 0.0,
        "avg_execution_delay_bps": round(float(sum(delay_bps) / len(delay_bps)), 1) if delay_bps else 0.0,
        "avg_limit_miss_opp_cost_bps": round(float(sum(miss_bps) / len(miss_bps)), 1) if miss_bps else 0.0,
    }


def resolve_capital_tier(portfolio_value_inr: float) -> dict[str, Any]:
    """Capital milestones (#40). A tier says which RESEARCH tracks become worth evaluating
    at that size (e.g. single stocks only once DP charges stop dominating). It never
    selects what real money buys: that is always the gate-ENACTED selection
    (ledger/selection.json, shown in reports/latest/recommendation.md)."""
    v = float(portfolio_value_inr)
    rule = "real money follows the gate-enacted selection only; tiers never override it"
    if v < 50_000:
        return {"tier": 1, "label": "Tier 1 (< ₹50k)", "active_vehicle": rule,
                "research_tracks": ["Factor Core+ paper (dynamic + static)", "registered stock ideas in forward shadow"],
                "single_stock_sleeve": "shadow_only", "tax_loss_harvesting": False}
    if v < 250_000:
        return {"tier": 2, "label": "Tier 2 (₹50k–₹2.5L)", "active_vehicle": rule,
                "research_tracks": ["Factor Core+ paper", "52-week forward shadow of registered stock ideas"],
                "single_stock_sleeve": "shadow_52w_record", "tax_loss_harvesting": False}
    if v < 1_000_000:
        return {"tier": 3, "label": "Tier 3 (₹2.5L–₹10L)", "active_vehicle": rule,
                "research_tracks": ["single-stock sleeve becomes cost-viable IF a candidate passes the gate"],
                "single_stock_sleeve": "eligible_if_gate_passes", "tax_loss_harvesting": True}
    return {"tier": 4, "label": "Tier 4 (> ₹10L)", "active_vehicle": rule,
            "research_tracks": ["tax-loss harvesting on gate-approved holdings"],
            "single_stock_sleeve": "eligible_if_gate_passes", "tax_loss_harvesting": True}
