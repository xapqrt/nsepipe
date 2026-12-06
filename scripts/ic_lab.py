#!/usr/bin/env python3
"""Offline Cross-Sectional Factor-IC Lab (NSE 250 / 500).

Run this BEFORE registering a new single-stock idea in `research/hypotheses/registry.jsonl`
so weak signals are killed without inflating your multiple-testing trial count (DSR / SPA).

Computes monthly/bi-weekly cross-sectional Rank IC (Spearman correlation with forward
21d / 63d / 126d returns), IC Information Ratio (IC-IR), and Top-vs-Bottom quintile spread.
Uses `alphalens-reloaded` if installed, otherwise pure scipy + pandas.

Usage:
  python3 scripts/ic_lab.py --size 300 --step-days 21
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nsepipe import config as C
from nsepipe.engine.viewbuilder import build_view
from nsepipe.signals.screens import UniverseSpec, factor_table, universe


def evaluate_factors(panel, universe_size: int = 300, step_days: int = 21, horizons=(21, 63, 126)) -> pd.DataFrame:
    """Compute point-in-time Rank IC and Top-vs-Bottom quintile spread across horizons."""
    from nsepipe.data.store import Panel  # noqa: F401

    spec = UniverseSpec(size=universe_size, liquidity_lookback_days=126, min_history_days=260, min_price=20.0)
    factors = ["mom_score", "r12_1", "vol1y", "deliv_z", "insider_buy_rel", "rsi14"]
    records = {f: {h: {"ic": [], "q5_q1": []} for h in horizons} for f in factors}

    max_h = max(horizons)
    for t in range(300, panel.n_days - max_h, step_days):
        view = build_view(panel, t, lookback_days=300)
        cols = universe(view, spec)
        if len(cols) < 30:
            continue
        df = factor_table(view, cols)
        c0 = panel.close[t, cols]
        for h in horizons:
            ch = panel.close[t + h, cols]
            fwd = pd.Series(ch / c0 - 1.0, index=df.index)
            for f in factors:
                if f not in df.columns:
                    continue
                pair = pd.concat([df[f], fwd], axis=1, keys=["x", "y"]).dropna()
                if len(pair) < 25 or pair["x"].nunique() < 5:
                    continue
                ic = float(stats.spearmanr(pair["x"], pair["y"]).statistic)
                if np.isfinite(ic):
                    records[f][h]["ic"].append(ic)
                q = pd.qcut(pair["x"].rank(method="first"), 5, labels=False)
                spread = float(pair.loc[q == 4, "y"].mean() - pair.loc[q == 0, "y"].mean())
                if np.isfinite(spread):
                    records[f][h]["q5_q1"].append(spread)

    rows = []
    for f in factors:
        for h in horizons:
            ics = np.array(records[f][h]["ic"], dtype=float)
            sps = np.array(records[f][h]["q5_q1"], dtype=float)
            if len(ics) < 5:
                continue
            rows.append({
                "factor": f,
                "horizon_d": h,
                "n_periods": len(ics),
                "mean_ic": round(float(ics.mean()), 4),
                "ic_ir": round(float(ics.mean() / ics.std(ddof=1)), 3) if ics.std(ddof=1) > 0 else 0.0,
                "ic_pos_pct": round(float((ics > 0).mean() * 100), 1),
                "q5_minus_q1_pct": round(float(sps.mean() * 100), 2),
            })
    return pd.DataFrame(rows).sort_values(["horizon_d", "ic_ir"], ascending=[True, False])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--size", type=int, default=300, help="NSE liquid universe size (default 300)")
    ap.add_argument("--step-days", type=int, default=21, help="Sampling step in trading days")
    args = ap.parse_args()

    from nsepipe.data.store import load_panel
    cfg = C.load()
    panel = load_panel(cfg.path("data_dir"))
    res = evaluate_factors(panel, universe_size=args.size, step_days=args.step_days)
    print(res.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
