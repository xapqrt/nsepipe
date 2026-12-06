"""Institutional Portfolio Math & Macro Risk Controls (#23, #24, #26, #27, #29, #30):
  * #23 Factor crowding / valuation-spread monitor (Momentum P/E vs Nifty P/E)
  * #24 India macro regime overlay (INR, Brent, US 10Y, India VIX)
  * #26 Hierarchical Risk Parity (HRP) across factor fund sleeves
  * #27 Rolling correlation-breakdown detector (systemic liquidity crunch alert)
  * #29 Drawdown-controlled glidepath (CPPI / VIX capitulation re-levering)
  * #30 Money-weighted (XIRR) circular block-bootstrap Monte Carlo stress simulator
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import leaves_list, linkage
from scipy.spatial.distance import squareform

from .. import metrics as M


def factor_crowding_multiplier(
    mom_pe: float,
    nifty_pe: float,
    hist_spreads: np.ndarray | list[float],
    high_pct: float = 0.90,
    crowded_mult: float = 0.50,
) -> dict[str, Any]:
    """Scale down momentum tilt when Momentum-vs-Nifty P/E spread hits extreme crowding."""
    spread = float(mom_pe - nifty_pe)
    h = np.asarray(hist_spreads, dtype=float)
    h = h[np.isfinite(h)]
    if len(h) < 20:
        return {"spread": round(spread, 2), "pct_rank": None, "tilt_mult": 1.0, "crowded": False}
    pct = float(np.mean(h <= spread))
    crowded = pct >= high_pct
    return {
        "spread": round(spread, 2),
        "pct_rank": round(pct, 3),
        "tilt_mult": crowded_mult if crowded else 1.0,
        "crowded": crowded,
    }


def macro_regime_score(
    inr_1m_chg: float,
    brent_1m_chg: float,
    us10y_1m_bps: float,
    india_vix: float,
) -> dict[str, Any]:
    """4-variable India macro stress score in [-1, +1] (+1 = calm/risk-on, -1 = acute FII outflow stress)."""
    stress = 0.0
    if inr_1m_chg > 0.015:      # INR depreciating > 1.5% in 1 month
        stress += 0.30
    if brent_1m_chg > 0.10:     # Oil spiking > 10% in 1 month
        stress += 0.25
    if us10y_1m_bps > 30.0:     # US 10Y jumping > 30 bps in 1 month
        stress += 0.25
    if india_vix > 20.0:        # Elevated India VIX
        stress += 0.20 if india_vix < 28.0 else 0.35
    score = max(-1.0, min(1.0, 1.0 - 2.0 * min(1.0, stress)))
    regime = "macro_stress_defensive" if score < -0.2 else ("macro_caution" if score < 0.3 else "macro_benign")
    return {"macro_score": round(score, 3), "regime": regime, "defensive_boost": round(max(0.0, -score) * 0.15, 3)}


def _cluster_var(cov: pd.DataFrame, items: list[str]) -> float:
    sub = cov.loc[items, items].to_numpy(dtype=float)
    diag = np.diag(sub)
    inv = np.where(diag > 1e-12, 1.0 / diag, 0.0)
    w = inv / max(inv.sum(), 1e-12)
    return float(w @ sub @ w)


def hrp_weights(returns_df: pd.DataFrame) -> dict[str, float]:
    """Hierarchical Risk Parity (Lopez de Prado 2016) across factor fund return columns."""
    df = returns_df.dropna(how="any")
    cols = list(df.columns)
    if len(cols) == 1:
        return {cols[0]: 1.0}
    if len(df) < 20:
        return {c: 1.0 / len(cols) for c in cols}

    cov = df.cov()
    corr = df.corr().fillna(0.0).clip(-1.0, 1.0)
    dist = np.sqrt(np.maximum(0.0, 0.5 * (1.0 - corr.to_numpy(dtype=float))))
    np.fill_diagonal(dist, 0.0)
    link = linkage(squareform(dist, checks=False), method="single")
    order = [cols[i] for i in leaves_list(link)]

    w = pd.Series(1.0, index=order, dtype=float)
    clusters = [order]
    while clusters:
        next_clusters = []
        for cl in clusters:
            if len(cl) <= 1:
                continue
            mid = len(cl) // 2
            left, right = cl[:mid], cl[mid:]
            v_l = _cluster_var(cov, left)
            v_r = _cluster_var(cov, right)
            alpha = 1.0 - v_l / max(v_l + v_r, 1e-12)
            w[left] *= alpha
            w[right] *= (1.0 - alpha)
            next_clusters.extend([left, right])
        clusters = next_clusters

    w /= w.sum()
    return {k: float(w[k]) for k in cols}


def detect_correlation_breakdown(
    returns_df: pd.DataFrame,
    equity_keys: list[str],
    defensive_keys: list[str],
    window: int = 60,
    threshold: float = 0.75,
) -> dict[str, Any]:
    """Alert if rolling correlation between equity and defensive sleeves spikes > threshold."""
    sub = returns_df.tail(window).dropna(how="any")
    if len(sub) < 20:
        return {"breakdown": False, "max_cross_corr": None, "pairs": []}
    corr = sub.corr()
    pairs = []
    max_c = -1.0
    for eq in equity_keys:
        for df_k in defensive_keys:
            if eq in corr.index and df_k in corr.columns:
                c = float(corr.loc[eq, df_k])
                if np.isfinite(c):
                    max_c = max(max_c, c)
                    if c >= threshold:
                        pairs.append({"equity": eq, "defensive": df_k, "corr": round(c, 3)})
    return {
        "breakdown": len(pairs) > 0,
        "max_cross_corr": round(max_c, 3) if max_c > -1.0 else None,
        "pairs": pairs,
    }


def drawdown_glidepath_multiplier(portfolio_dd: float, india_vix: float = 15.0) -> dict[str, Any]:
    """Smooth CPPI drawdown glidepath: de-risk at -10%..-15%, re-lever inflows on >-20% capitulation."""
    dd = abs(float(portfolio_dd))
    if dd >= 0.20 and india_vix >= 22.0:
        return {"equity_mult": 1.25, "mode": "capitulation_reentry"}
    if dd >= 0.15:
        return {"equity_mult": 0.70, "mode": "drawdown_defense_hard"}
    if dd >= 0.10:
        return {"equity_mult": 0.85, "mode": "drawdown_defense_mild"}
    return {"equity_mult": 1.00, "mode": "normal"}


def monte_carlo_xirr_stress(
    weekly_returns: np.ndarray | pd.Series,
    weekly_inr: float = 500.0,
    horizon_weeks: int = 156,
    n_sims: int = 500,
    block_size: int = 8,
    seed: int = 42,
) -> dict[str, Any]:
    """Circular block-bootstrap Monte Carlo stress test for exact Rs 500/week cash flows."""
    r = np.asarray(weekly_returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 26:
        return {"error": "need at least 26 weekly observations"}

    rng = np.random.default_rng(seed)
    n_obs = len(r)
    dates = pd.date_range("2026-12-07", periods=horizon_weeks + 1, freq="W-FRI")
    xirrs, max_dds, finals = [], [], []

    for _ in range(n_sims):
        # Sample circular blocks
        path = []
        while len(path) < horizon_weeks:
            start = int(rng.integers(0, n_obs))
            for k in range(block_size):
                path.append(r[(start + k) % n_obs])
        path_arr = np.array(path[:horizon_weeks], dtype=float)

        val = 0.0
        nav = 1.0
        nav_hist = [1.0]
        flows = [-weekly_inr] * horizon_weeks
        for wk_r in path_arr:
            val = (val + weekly_inr) * (1.0 + wk_r)
            nav *= (1.0 + wk_r)
            nav_hist.append(nav)
        flows.append(val)
        x = M.xirr(list(dates), flows)
        if np.isfinite(x):
            xirrs.append(x)
        max_dds.append(M.max_drawdown(np.array(nav_hist)))
        finals.append(val)

    xa = np.array(xirrs, dtype=float)
    da = np.array(max_dds, dtype=float)
    fa = np.array(finals, dtype=float)
    contributed = weekly_inr * horizon_weeks
    return {
        "horizon_weeks": horizon_weeks,
        "contributed_inr": contributed,
        "n_sims": int(len(xa)),
        "xirr_p10": round(float(np.percentile(xa, 10)), 4),
        "xirr_p50": round(float(np.percentile(xa, 50)), 4),
        "xirr_p90": round(float(np.percentile(xa, 90)), 4),
        "worst_dd_p90": round(float(np.percentile(da, 90)), 4),
        "prob_loss_at_horizon": round(float(np.mean(fa < contributed)), 4),
        "final_value_p50_inr": round(float(np.percentile(fa, 50)), 2),
    }
