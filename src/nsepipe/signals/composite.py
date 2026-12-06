"""Sector-neutral multi-factor composite scoring & capital scale-gating."""
from __future__ import annotations

import numpy as np
import pandas as pd


def winsorized_zscore(s: pd.Series, clip: float = 3.0) -> pd.Series:
    x = pd.to_numeric(s, errors="coerce").astype(float)
    valid = x.dropna()
    if len(valid) < 3 or valid.std(ddof=1) == 0:
        return pd.Series(0.0, index=s.index)
    z = (x - valid.mean()) / valid.std(ddof=1)
    return z.clip(-clip, clip)


def sector_neutral_composite(
    df: pd.DataFrame,
    factor_weights: dict[str, float] | None = None,
    sector_col: str = "sector",
    min_sector_size: int = 3,
    clip: float = 3.0,
) -> pd.Series:
    """Compute a sector-neutral composite z-score across orthogonal factors.

    Default weights combine Momentum, Earnings Surprise (PEAD), Quality (ROE), and Low Volatility.
    If a sector has fewer than `min_sector_size` stocks, falls back to universe-wide z-score
    for that sector so tiny sectors don't get degenerate zero scores.
    """
    weights = factor_weights or {
        "mom_score": 0.35,
        "pat_yoy": 0.25,
        "roe": 0.20,
        "vol1y": -0.20,  # negative weight = prefer lower volatility
    }
    present = {k: w for k, w in weights.items() if k in df.columns}
    if not present or df.empty:
        return pd.Series(np.nan, index=df.index, name="composite_score")

    use_sectors = sector_col in df.columns and df[sector_col].notna().any()
    total_score = pd.Series(0.0, index=df.index, dtype=float)
    total_w = pd.Series(0.0, index=df.index, dtype=float)

    for col, w in present.items():
        if use_sectors:
            univ_z = winsorized_zscore(df[col], clip=clip)
            z = pd.Series(np.nan, index=df.index, dtype=float)
            for _, grp in df.groupby(sector_col, dropna=False):
                if len(grp) >= min_sector_size and grp[col].notna().sum() >= min_sector_size:
                    z.loc[grp.index] = winsorized_zscore(grp[col], clip=clip)
                else:
                    z.loc[grp.index] = univ_z.loc[grp.index]
        else:
            z = winsorized_zscore(df[col], clip=clip)

        mask = z.notna()
        total_score[mask] += w * z[mask]
        total_w[mask] += abs(w)

    out = np.where(total_w > 0, total_score / total_w, np.nan)
    res = pd.Series(out, index=df.index, name="composite_score")
    if "governance_veto" in df.columns:
        res = res.mask(df["governance_veto"].astype(bool), np.nan)
    return res


def scale_gate_active(portfolio_value_inr: float, min_scale_inr: float = 250_000.0) -> tuple[bool, str]:
    """Scale gate: single-stock delivery sleeve stays in shadow mode until portfolio >= min_scale_inr."""
    if portfolio_value_inr >= min_scale_inr:
        return True, f"Portfolio ₹{portfolio_value_inr:,.0f} >= ₹{min_scale_inr:,.0f} scale threshold: single-stock sleeve eligible."
    return False, (
        f"Portfolio ₹{portfolio_value_inr:,.0f} < ₹{min_scale_inr:,.0f} scale threshold: "
        f"keeping single-stock sleeve in shadow mode to avoid DP-charge & whole-share drag."
    )
