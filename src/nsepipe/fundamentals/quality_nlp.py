"""Alpha & Accounting Quality Filters (#21, #22, #25):
  * #21 Earnings-call transcript guidance-delta NLP scorer (sanitized against prompt injection)
  * #22 Beneish M-Score (accounting manipulation detector) & Piotroski F-Score (0..9 quality)
  * #25 Institutional-only bulk/block deal filter (strips HFT/prop-desk churn)
"""
from __future__ import annotations

import re
from typing import Any

import pandas as pd

from ..security import sanitize_untrusted_text

_POS_GUIDANCE = (
    "raised guidance", "raising guidance", "margin expansion", "strong order book",
    "record order inflow", "capacity expansion", "operating leverage", "beat expectations",
    "accelerating growth", "upgraded outlook", "debt reduction", "free cash flow positive",
)
_NEG_GUIDANCE = (
    "lowered guidance", "cut guidance", "margin pressure", "margin contraction",
    "demand slowdown", "inventory buildup", "pricing pressure", "headwinds",
    "delayed capex", "auditor", "working capital stretch", "muted outlook",
)

_HFT_PROP_PATTERNS = (
    "GRAVITON", "QE SECURITIES", "HRT", "JUMP TRADING", "ALPHA GREP",
    "NK SECURITIES", "MANSI SHARE", "SETU SECURITIES", "JAINAM", "TOWER RESEARCH",
    "OPTIVER", "CITADEL", "JANE STREET", "MILLENNIUM", "AARAV", "PROP",
)

_LONG_ONLY_INST_PATTERNS = (
    "MUTUAL FUND", "GOVERNMENT OF", "SOVEREIGN", "PENSION", "INSURANCE",
    "LIFE INSURANCE", "PROMOTER", "TRUST", "ENDOWMENT", "VANGUARD", "BLACKROCK",
    "MORGAN STANLEY", "GOLDMAN SACHS", "FIDELITY", "SMALLCAP WORLD", "CAPITAL GROUP",
    "SBI ", "HDFC ", "ICICI PRUDENTIAL", "NIPPON ", "KOTAK ", "UTI ", "AXIS ", "MOTILAL OSWAL",
)


def _guidance_tone(text: str) -> tuple[float, list[str]]:
    clean, _ = sanitize_untrusted_text(text, max_len=50_000)
    low = clean.lower()
    hits_pos = [p for p in _POS_GUIDANCE if p in low]
    hits_neg = [n for n in _NEG_GUIDANCE if n in low]
    total = len(hits_pos) + len(hits_neg)
    if total == 0:
        return 0.0, []
    score = (len(hits_pos) - len(hits_neg)) / total
    return float(score), [f"+{p}" for p in hits_pos] + [f"-{n}" for n in hits_neg]


def score_concall_delta(prev_transcript: str, curr_transcript: str) -> dict[str, Any]:
    """Score quarter-over-quarter management guidance tone change in [-1, +1]."""
    s_prev, _ = _guidance_tone(prev_transcript)
    s_curr, phrases = _guidance_tone(curr_transcript)
    delta = max(-1.0, min(1.0, s_curr - s_prev))
    return {
        "prev_tone": round(s_prev, 3),
        "curr_tone": round(s_curr, 3),
        "guidance_delta": round(delta, 3),
        "matched_phrases": phrases[:10],
    }


def beneish_m_score(
    rev_t: float, rev_t1: float,
    cogs_t: float, cogs_t1: float,
    rec_t: float, rec_t1: float,
    ca_t: float, ca_t1: float,
    ppe_t: float, ppe_t1: float,
    ta_t: float, ta_t1: float,
    dep_t: float, dep_t1: float,
    sga_t: float, sga_t1: float,
    debt_t: float, debt_t1: float,
    pat_t: float, ocf_t: float,
) -> dict[str, Any]:
    """Compute Beneish 8-variable M-Score. M > -1.78 signals elevated earnings-manipulation risk."""
    eps = 1e-9
    dsri = (rec_t / max(rev_t, eps)) / max(rec_t1 / max(rev_t1, eps), eps)
    gm_t = (rev_t - cogs_t) / max(rev_t, eps)
    gm_t1 = (rev_t1 - cogs_t1) / max(rev_t1, eps)
    gmi = gm_t1 / max(gm_t, eps)
    aq_t = 1.0 - (ca_t + ppe_t) / max(ta_t, eps)
    aq_t1 = 1.0 - (ca_t1 + ppe_t1) / max(ta_t1, eps)
    aqi = aq_t / max(aq_t1, eps) if abs(aq_t1) > eps else 1.0
    sgi = rev_t / max(rev_t1, eps)
    depr_t = dep_t / max(dep_t + ppe_t, eps)
    depr_t1 = dep_t1 / max(dep_t1 + ppe_t1, eps)
    depi = depr_t1 / max(depr_t, eps)
    sgai = (sga_t / max(rev_t, eps)) / max(sga_t1 / max(rev_t1, eps), eps)
    lvgi = (debt_t / max(ta_t, eps)) / max(debt_t1 / max(ta_t1, eps), eps)
    tata = (pat_t - ocf_t) / max(ta_t, eps)

    m = (
        -4.84
        + 0.920 * dsri
        + 0.528 * gmi
        + 0.404 * aqi
        + 0.892 * sgi
        + 0.115 * depi
        - 0.172 * sgai
        + 4.679 * tata
        - 0.327 * lvgi
    )
    return {"m_score": round(float(m), 3), "manipulation_flag": bool(m > -1.78), "tata": round(float(tata), 4)}


def piotroski_f_score(
    roa_t: float, roa_t1: float,
    ocf_t: float, pat_t: float,
    lev_t: float, lev_t1: float,
    cr_t: float, cr_t1: float,
    shares_t: float, shares_t1: float,
    gm_t: float, gm_t1: float,
    at_t: float, at_t1: float,
) -> dict[str, Any]:
    """Compute Piotroski F-Score (0..9). Score >= 7 = high quality; <= 3 = weak."""
    checks = {
        "roa_pos": roa_t > 0,
        "ocf_pos": ocf_t > 0,
        "roa_up": roa_t > roa_t1,
        "accrual_quality": ocf_t > pat_t,
        "leverage_down": lev_t < lev_t1,
        "liquidity_up": cr_t > cr_t1,
        "no_dilution": shares_t <= shares_t1,
        "gross_margin_up": gm_t > gm_t1,
        "asset_turnover_up": at_t > at_t1,
    }
    score = int(sum(checks.values()))
    return {"f_score": score, "quality_pass": score >= 5, "checks": checks}


def filter_institutional_deals(deals_df: pd.DataFrame) -> pd.DataFrame:
    """Keep only delivery-settled institutional/promoter buys; strip HFT/prop-desk churn."""
    if deals_df.empty:
        return deals_df.copy()
    df = deals_df.copy()
    client_col = next((c for c in df.columns if "client" in c.lower()), None)
    side_col = next((c for c in df.columns if "side" in c.lower() or "buy" in c.lower()), None)
    if not client_col:
        return df.iloc[0:0]

    names = df[client_col].astype(str).str.upper()
    is_hft = names.apply(lambda s: any(p in s for p in _HFT_PROP_PATTERNS))
    is_inst = names.apply(lambda s: any(p in s for p in _LONG_ONLY_INST_PATTERNS))
    mask = (~is_hft) & is_inst
    if side_col:
        mask &= df[side_col].astype(str).str.upper().str.contains("BUY")
    return df[mask].reset_index(drop=True)
