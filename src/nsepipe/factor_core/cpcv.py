"""Combinatorial Purged Cross-Validation (CPCV) for Multi-Factor Core+ (#7).

Tests factor-core robustness across all C(n_splits, n_test_splits) purged regime
combinations (with embargo gap to prevent autocorrelation leakage), rather than
relying on a single historical timeline.
"""
from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np
import pandas as pd

from .allocator import compute_dynamic_weights
from .mf_feed import FactorPanel


def run_factor_cpcv(
    panel: FactorPanel,
    cfg: dict,
    n_splits: int = 6,
    n_test_splits: int = 2,
    embargo_weeks: int = 2,
) -> dict[str, Any]:
    """Evaluate dynamic factor weights across C(n_splits, n_test_splits) purged OOS blocks."""
    lookback = int(cfg["factor_core"].get("lookback_days", 320))
    warmup = int(cfg["factor_core"].get("warmup_days", 60))

    d = panel.dates
    wk = d.to_period("W-FRI")
    s = pd.Series(np.arange(len(d)), index=d)
    ddays = [int(i) for i in s.groupby(wk).max().to_numpy() if warmup <= i < len(d) - 1]
    if len(ddays) < n_splits * 6:
        return {"error": f"not enough weekly observations ({len(ddays)}) for {n_splits}-split CPCV"}

    # Precompute weekly causal returns for dynamic factor core vs Nifty 50 benchmark
    dyn_rets, bench_rets = [], []
    for k_i in range(len(ddays) - 1):
        t0, t1 = ddays[k_i], ddays[k_i + 1]
        view = panel.build_view(t0, lookback)
        w, _, _ = compute_dynamic_weights(view, cfg, mode="dynamic")
        r_vec = panel.navs[t1] / panel.navs[t0] - 1.0
        r_dyn = float(sum(w[fk] * r_vec[j] for j, fk in enumerate(panel.keys)))
        r_bm = float(panel.bench[t1] / panel.bench[t0] - 1.0)
        if np.isfinite(r_dyn) and np.isfinite(r_bm):
            dyn_rets.append(r_dyn)
            bench_rets.append(r_bm)

    dyn_arr = np.array(dyn_rets, dtype=float)
    bm_arr = np.array(bench_rets, dtype=float)
    blocks = np.array_split(np.arange(len(dyn_arr)), n_splits)

    path_sharpes, path_excess = [], []
    for test_combo in itertools.combinations(range(n_splits), n_test_splits):
        test_set = set(test_combo)
        oos_idx_parts = []
        for b_idx in test_combo:
            blk = blocks[b_idx]
            # Purge/embargo edges touching a training block
            start = embargo_weeks if (b_idx - 1 >= 0 and (b_idx - 1) not in test_set) else 0
            end = len(blk) - embargo_weeks if (b_idx + 1 < n_splits and (b_idx + 1) not in test_set) else len(blk)
            if end > start:
                oos_idx_parts.append(blk[start:end])
        if not oos_idx_parts:
            continue
        oos_idx = np.concatenate(oos_idx_parts)
        r_oos = dyn_arr[oos_idx]
        b_oos = bm_arr[oos_idx]
        ex = r_oos - b_oos
        sr = float(r_oos.mean() / r_oos.std(ddof=1) * math.sqrt(52)) if len(r_oos) > 2 and r_oos.std(ddof=1) > 0 else float("nan")
        path_sharpes.append(sr)
        path_excess.append(float(ex.mean() * 52))

    ps = np.array([x for x in path_sharpes if np.isfinite(x)])
    pe = np.array([x for x in path_excess if np.isfinite(x)])
    return {
        "n_splits": n_splits,
        "n_test_splits": n_test_splits,
        "embargo_weeks": embargo_weeks,
        "n_paths": int(len(pe)),
        "median_oos_sharpe": round(float(np.median(ps)), 3) if len(ps) else None,
        "p10_oos_sharpe": round(float(np.percentile(ps, 10)), 3) if len(ps) else None,
        "median_ann_excess_vs_nifty": round(float(np.median(pe)), 4) if len(pe) else None,
        "pct_paths_beating_nifty": round(float((pe > 0).mean() * 100.0), 1) if len(pe) else 0.0,
    }
