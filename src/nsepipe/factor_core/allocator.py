"""Dynamic Multi-Factor Core+ Allocator & Causal Walk-Forward Backtester.

NOT plain SIP:
  1. Computes point-in-time 6m/12m vol-adjusted momentum, 200-DMA trend, and realized vol
     for each Direct Factor Index Fund (Momentum 30, Midcap 150, Low Vol 30, Gold).
  2. Builds dynamic target weights via Inverse-Volatility (Risk Parity) x Momentum Tilt,
     shifting offensive equity weight into defensive sleeves when an equity factor breaks
     below its 200-DMA.
  3. Executes via INFLOW-ONLY REBALANCING: routes 100% of each week's Rs 500 into the most
     underweight eligible fund(s) (respecting Zerodha Coin's minimum lumpsum rules).
     Zero sells -> Rs 0 DP charges -> Rs 0 STCG -> 100% invested every single week.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from .. import metrics as M
from .mf_feed import FactorPanel, FactorPITView


@dataclass
class FactorOrder:
    fund_key: str
    fund_name: str
    isin: str
    mf_code: int | None
    amount_inr: float
    ref_nav: float
    est_units: float
    reason: str


@dataclass
class FactorDecision:
    asof: str
    budget_inr: float
    orders: list[FactorOrder]
    target_weights: dict[str, float]
    current_weights: dict[str, float]
    signals: dict[str, dict[str, Any]]
    regime: str
    explanation: str


def _safe_ret(px: np.ndarray, lb: int) -> float:
    valid = px[np.isfinite(px)]
    if len(valid) <= lb or valid[-1 - lb] <= 0:
        return float("nan")
    return float(valid[-1] / valid[-1 - lb] - 1.0)


def _safe_vol(px: np.ndarray, lb: int) -> float:
    valid = px[np.isfinite(px)]
    if len(valid) < max(20, lb // 2):
        return float("nan")
    sub = valid[-lb:]
    r = np.diff(sub) / sub[:-1]
    r = r[np.isfinite(r)]
    if len(r) < 10:
        return float("nan")
    return float(np.std(r, ddof=1) * math.sqrt(252))


def _above_sma(px: np.ndarray, lb: int = 200) -> bool:
    valid = px[np.isfinite(px)]
    if len(valid) < min(lb, 60):
        return True
    w = min(lb, len(valid))
    return bool(valid[-1] >= float(np.mean(valid[-w:])))


def _drawdown_52w(px: np.ndarray) -> float:
    valid = px[np.isfinite(px)]
    if len(valid) < 5:
        return 0.0
    w = valid[-min(252, len(valid)):]
    pk = float(np.max(w))
    return float(1.0 - valid[-1] / pk) if pk > 0 else 0.0


def _clip_and_norm(raw: dict[str, float], mins: dict[str, float], maxs: dict[str, float]) -> dict[str, float]:
    """Iterative projection onto the bounded simplex {w: sum(w)=1, min_i <= w_i <= max_i}."""
    keys = list(raw.keys())
    w = np.array([max(1e-9, float(raw[k])) for k in keys], dtype=float)
    w /= w.sum()
    lo = np.array([mins[k] for k in keys], dtype=float)
    hi = np.array([maxs[k] for k in keys], dtype=float)
    for _ in range(30):
        w = np.clip(w, lo, hi)
        diff = 1.0 - w.sum()
        if abs(diff) < 1e-9:
            break
        free = (w < hi - 1e-9) if diff > 0 else (w > lo + 1e-9)
        if not np.any(free):
            w /= w.sum()
            break
        w[free] += diff * (w[free] / w[free].sum())
    w = np.clip(w, lo, hi)
    w /= w.sum()
    return {k: float(v) for k, v in zip(keys, w)}


def compute_dynamic_weights(view: FactorPITView, cfg: dict, mode: str = "dynamic") -> tuple[dict[str, float], dict[str, dict[str, Any]], str]:
    """Compute point-in-time target weights and factor diagnostics."""
    fc = cfg["factor_core"]
    tilt_strength = float(fc.get("momentum_tilt_strength", 0.35))
    # v2 fix (OFF by default so factor_core_dynamic_v1 runs exactly as registered): a cash-like
    # fund's ~0.2% volatility makes its vol-adjusted momentum explode (~20 vs ~0.1 for equity
    # funds), so v1's momentum z-score and inverse-vol/HRP weights always max it out. Cash is not
    # a risk asset: v2 holds cash-like funds at their BASE weight and runs risk parity, the
    # momentum tilt and the trend haircut only across the risky sleeves.
    cash_fix = bool(fc.get("cash_like_fix", False))
    inv_vol_blend = float(fc.get("inv_vol_blend", 0.45))
    trend_haircut = float(fc.get("below_200dma_haircut", 0.65))

    signals: dict[str, dict[str, Any]] = {}
    vols: dict[str, float] = {}
    moms: dict[str, float] = {}
    for k in view.keys:
        px = view.series(k)
        r6 = _safe_ret(px, 126)
        r12 = _safe_ret(px, 252)
        v6 = _safe_vol(px, 126)
        v12 = _safe_vol(px, 252)
        vol = v6 if np.isfinite(v6) and v6 > 0 else (v12 if np.isfinite(v12) and v12 > 0 else 0.15)
        m6 = r6 / v6 if (np.isfinite(r6) and np.isfinite(v6) and v6 > 0) else float("nan")
        m12 = r12 / v12 if (np.isfinite(r12) and np.isfinite(v12) and v12 > 0) else float("nan")
        parts = [x for x in (m6, m12) if np.isfinite(x)]
        mom_va = float(np.mean(parts)) if parts else 0.0
        a200 = _above_sma(px, 200)
        dd = _drawdown_52w(px)
        vols[k] = max(vol, 0.05)
        moms[k] = mom_va
        signals[k] = {
            "nav": view.last_nav(k),
            "r6m": None if not np.isfinite(r6) else round(r6, 4),
            "r12m": None if not np.isfinite(r12) else round(r12, 4),
            "vol6m": round(vol, 4),
            "mom_va": round(mom_va, 4),
            "above200": a200,
            "dd52w": round(dd, 4),
            "role": view.specs[k].role,
        }

    base_w = {k: view.specs[k].base_weight for k in view.keys}
    mins = {k: view.specs[k].min_weight for k in view.keys}
    maxs = {k: view.specs[k].max_weight for k in view.keys}

    if mode == "static":
        return _clip_and_norm(base_w, mins, maxs), signals, "static_blend"

    # 1. Risk-parity base (HRP when enabled & enough history, else inverse-volatility)
    use_hrp = bool(fc.get("use_hrp", True))
    rp_w: dict[str, float] | None = None
    if use_hrp and view.navs.shape[0] >= 65:
        from .macro_risk import hrp_weights
        ret_df = pd.DataFrame(view.navs, columns=list(view.keys)).pct_change().dropna()
        if len(ret_df) >= 30:
            rp_w = hrp_weights(ret_df.tail(126))
    cash_keys = [k for k in view.keys if cash_fix and view.specs[k].cash_like]
    if cash_keys:
        risky = [k for k in view.keys if k not in cash_keys]
        inv_r = {k: 1.0 / vols[k] for k in risky}
        cash_w = sum(base_w[k] for k in cash_keys)
        rp_w = {k: (1 - cash_w) * v / sum(inv_r.values()) for k, v in inv_r.items()}
        rp_w.update({k: base_w[k] for k in cash_keys})
    if rp_w is None:
        inv_v = {k: 1.0 / vols[k] for k in view.keys}
        iv_sum = sum(inv_v.values())
        rp_w = {k: v / iv_sum for k, v in inv_v.items()}
    blended = {k: (1.0 - inv_vol_blend) * base_w[k] + inv_vol_blend * rp_w[k] for k in view.keys}

    # 2. Cross-sectional volatility-adjusted momentum tilt (clipped z-score)
    ranked = [k for k in view.keys if not (cash_fix and view.specs[k].cash_like)]
    m_vals = np.array([moms[k] for k in ranked], dtype=float)
    m_std = float(np.std(m_vals)) if len(m_vals) else 0.0
    m_mean = float(np.mean(m_vals)) if len(m_vals) else 0.0
    z = {k: (float(np.clip((moms[k] - m_mean) / m_std, -2.0, 2.0)) if (m_std > 1e-9 and k in ranked) else 0.0)
         for k in view.keys}
    tilted = {k: blended[k] * math.exp(tilt_strength * z[k]) for k in view.keys}

    # 3. 200-DMA defensive regime shift: haircut offensive sleeves below 200-DMA
    off_below = [k for k in view.keys if view.specs[k].role == "offensive" and not signals[k]["above200"]]
    off_all = [k for k in view.keys if view.specs[k].role == "offensive"]
    for k in off_below:
        tilted[k] *= trend_haircut

    if len(off_below) == len(off_all) and off_all:
        regime = "risk_off_defensive"
    elif off_below:
        regime = "mixed_selective"
    else:
        regime = "risk_on_momentum"

    if cash_keys:  # cash stays at its base weight; risky sleeves share the rest within their bounds
        cash_w = sum(base_w[k] for k in cash_keys)
        rk = [k for k in tilted if k not in cash_keys]
        scale = 1.0 - cash_w
        rw = _clip_and_norm({k: tilted[k] for k in rk}, {k: mins[k] / scale for k in rk},
                            {k: min(1.0, maxs[k] / scale) for k in rk})
        weights = {**{k: rw[k] * scale for k in rk}, **{k: base_w[k] for k in cash_keys}}
        return {k: weights[k] for k in view.keys}, signals, regime
    weights = _clip_and_norm(tilted, mins, maxs)
    return weights, signals, regime


def decide_factor_week(
    view: FactorPITView,
    holdings_units: dict[str, float],
    budget_inr: float,
    cfg: dict,
    mode: str = "dynamic",
) -> FactorDecision:
    """Turn (PIT view, current fractional units, weekly Rs 500 budget) into exact buy order(s)."""
    target_w, signals, regime = compute_dynamic_weights(view, cfg, mode=mode)
    fc = cfg["factor_core"]
    allow_split = bool(fc.get("allow_split_buy", False))

    cur_val = {k: max(0.0, float(holdings_units.get(k, 0.0))) * view.last_nav(k) for k in view.keys}
    total_before = sum(cur_val.values())
    cur_w = {k: (cur_val[k] / total_before if total_before > 0 else 0.0) for k in view.keys}
    total_after = total_before + budget_inr

    # Rupee gap to target after this week's contribution
    gaps = {k: target_w[k] * total_after - cur_val[k] for k in view.keys}
    eligible = [
        k for k in view.keys
        if view.specs[k].min_order_inr <= budget_inr and np.isfinite(view.last_nav(k)) and view.last_nav(k) > 0
    ]
    if not eligible:
        raise RuntimeError(f"No factor fund has min_order_inr <= {budget_inr}")

    ranked = sorted(eligible, key=lambda k: (gaps[k], target_w[k]), reverse=True)
    orders: list[FactorOrder] = []

    if (
        allow_split
        and len(ranked) >= 2
        and gaps[ranked[0]] > 0
        and gaps[ranked[1]] > 0
        and view.specs[ranked[0]].min_order_inr <= budget_inr / 2
        and view.specs[ranked[1]].min_order_inr <= budget_inr / 2
    ):
        half = round(budget_inr / 2.0, 2)
        allocs = [(ranked[0], half), (ranked[1], round(budget_inr - half, 2))]
    else:
        allocs = [(ranked[0], round(budget_inr, 2))]

    for k, amt in allocs:
        sp = view.specs[k]
        nav = view.last_nav(k)
        orders.append(FactorOrder(
            fund_key=k,
            fund_name=sp.name,
            isin=sp.isin,
            mf_code=sp.mf_code,
            amount_inr=amt,
            ref_nav=nav,
            est_units=round(amt / nav, 4),
            reason=(f"Most underweight factor sleeve (current {cur_w[k]:.1%} vs dynamic target {target_w[k]:.1%}, "
                    f"gap Rs {gaps[k]:+.0f}; regime={regime})"),
        ))

    top_k = orders[0].fund_key
    expl = (
        f"Regime: {regime}. Dynamic target weights: "
        + ", ".join(f"{k}={target_w[k]:.0%}" for k in view.keys)
        + f". Inflow-only rebalance routes Rs {budget_inr:.0f} to {top_k} (Rs 0 DP charge, Rs 0 STCG, 100% deployed)."
    )
    return FactorDecision(
        asof=str(view.asof.date()),
        budget_inr=budget_inr,
        orders=orders,
        target_weights=target_w,
        current_weights=cur_w,
        signals=signals,
        regime=regime,
        explanation=expl,
    )


def backtest_factor_core(panel: FactorPanel, cfg: dict, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    """Causal walk-forward backtest of Dynamic Factor Core+ vs Static Blend vs Nifty 50 Direct SIP.

    Timeline:
      * Decide at Friday close T using FactorPITView(T) (zero lookahead).
      * Fill at next business day NAV T+1 with 0.005% Indian MF stamp duty.
      * Fractional units, Rs 0 DP charges, zero sells.
    """
    fc = cfg["factor_core"]
    weekly = float(fc.get("weekly_inr", cfg["budget"]["weekly_inr"]))
    stamp = float(fc.get("mf_stamp_duty_rate", 0.00005))
    lookback = int(fc.get("lookback_days", 320))
    warmup = int(fc.get("warmup_days", 60))

    d = panel.dates
    wk = d.to_period("W-FRI")
    s = pd.Series(np.arange(len(d)), index=d)
    last_of_wk = s.groupby(wk).max().to_numpy()

    lo_idx = warmup
    if start is not None:
        lo_idx = max(lo_idx, int(np.searchsorted(d, pd.Timestamp(start))))
    hi_idx = len(d) - 1
    if end is not None:
        hi_idx = min(hi_idx, int(np.searchsorted(d, pd.Timestamp(end), side="right")) - 1)

    ddays = [int(i) for i in last_of_wk if lo_idx <= i < hi_idx]
    if len(ddays) < 10:
        raise ValueError(f"Not enough decision weeks ({len(ddays)}) in factor_core history")

    first, last = ddays[0], ddays[-1] + 1
    n = last - first + 1
    dates_sl = d[first : last + 1].to_numpy()
    dset = set(ddays)

    def _run_mode(mode: str) -> dict[str, Any]:
        units: dict[str, float] = {k: 0.0 for k in panel.keys}
        bench_units = 0.0
        values = np.zeros(n)
        flows = np.zeros(n)
        pending: list[FactorOrder] = []
        pending_t = -1
        n_buys = 0

        for t in range(first, last + 1):
            k_idx = t - first
            if pending and pending_t == t - 1:
                for o in pending:
                    j = panel.keys.index(o.fund_key)
                    nav_fill = float(panel.navs[t, j])
                    if np.isfinite(nav_fill) and nav_fill > 0:
                        net_amt = o.amount_inr * (1.0 - stamp)
                        units[o.fund_key] += net_amt / nav_fill
                        n_buys += 1
                pending = []
            if t in dset:
                flows[k_idx] = weekly
                if mode == "nifty50_sip":
                    nav_b = float(panel.bench[t + 1])
                    if np.isfinite(nav_b) and nav_b > 0:
                        bench_units += (weekly * (1.0 - stamp)) / nav_b
                        n_buys += 1
                else:
                    view = panel.build_view(t, lookback)
                    dec = decide_factor_week(view, units, weekly, cfg, mode=mode)
                    pending = dec.orders
                    pending_t = t
            if mode == "nifty50_sip":
                values[k_idx] = bench_units * float(panel.bench[t])
            else:
                # Include pending cash on decision evening so TWR doesn't dip artificially
                cash_pending = sum(o.amount_inr for o in pending) if pending_t == t else 0.0
                hv = sum(units[fk] * float(panel.navs[t, j]) for j, fk in enumerate(panel.keys))
                values[k_idx] = hv + cash_pending

        stats = M.segment_stats(dates_sl, values, flows).as_dict()
        tw = M.twr_series(values, flows)
        tw[0] = np.nan
        wr = M.weekly_returns(dates_sl, M.nav_from_returns(tw))
        downside = wr[wr < 0]
        sortino = float(wr.mean() / downside.std(ddof=1) * math.sqrt(52)) if len(downside) > 2 and downside.std(ddof=1) > 0 else float("nan")
        calmar = float(stats["twr_cagr"] / stats["max_dd"]) if stats["max_dd"] and stats["max_dd"] > 0 else float("nan")
        return {
            **stats,
            "sortino": sortino,
            "calmar": calmar,
            "n_buys": n_buys,
            "weekly_returns": wr,
            "values": values,
            "flows": flows,
        }

    dyn = _run_mode("dynamic")
    stat = _run_mode("static")
    bench = _run_mode("nifty50_sip")

    # Calendar year excess
    df_wr = pd.concat(
        [dyn["weekly_returns"], stat["weekly_returns"], bench["weekly_returns"]],
        axis=1,
        keys=["dynamic_factor_core", "static_factor_blend", "nifty50_direct_sip"],
    ).dropna()
    cal = (1.0 + df_wr).groupby(df_wr.index.year).prod() - 1.0
    cal["dynamic_vs_nifty"] = cal["dynamic_factor_core"] - cal["nifty50_direct_sip"]

    def _strip(d_in: dict) -> dict:
        return {k: v for k, v in d_in.items() if k not in ("weekly_returns", "values", "flows")}

    return {
        "start": str(pd.Timestamp(dates_sl[0]).date()),
        "end": str(pd.Timestamp(dates_sl[-1]).date()),
        "n_weeks": len(ddays),
        "weekly_inr": weekly,
        "dynamic_factor_core": _strip(dyn),
        "static_factor_blend": _strip(stat),
        "nifty50_direct_sip": _strip(bench),
        "excess_xirr_dynamic_vs_nifty": float(dyn["xirr"] - bench["xirr"]),
        "excess_twr_dynamic_vs_nifty": float(dyn["twr_cagr"] - bench["twr_cagr"]),
        "calendar_years": cal.round(4).reset_index().rename(columns={"index": "year"}).to_dict("records"),
    }
