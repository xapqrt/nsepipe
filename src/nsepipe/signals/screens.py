"""Cross-sectional screens computed on a PointInTimeView.

All screens see only the view, so they inherit its guarantees (no data after T).
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..pit.view import PointInTimeView
from . import indicators as ind


@dataclass(frozen=True)
class UniverseSpec:
    size: int = 100
    liquidity_lookback_days: int = 126
    min_history_days: int = 260
    min_price: float = 20.0
    exclude_etfs: bool = True

    @staticmethod
    def from_cfg(u: dict) -> "UniverseSpec":
        return UniverseSpec(size=int(u.get("size", 100)),
                            liquidity_lookback_days=int(u.get("liquidity_lookback_days", 126)),
                            min_history_days=int(u.get("min_history_days", 260)),
                            min_price=float(u.get("min_price", 20)),
                            exclude_etfs=bool(u.get("exclude_etfs", True)))


def universe(view: PointInTimeView, spec: UniverseSpec) -> np.ndarray:
    key = ("universe", spec)
    if key not in view._memo:
        view._memo[key] = _universe(view, spec)
    return view._memo[key]


def _universe(view: PointInTimeView, spec: UniverseSpec) -> np.ndarray:
    """Column indices of the point-in-time liquid universe, most liquid first.

    Eligible on day T: traded in EQ series on T, not an ETF, price >= min_price,
    at least ~90% of `min_history_days` sessions with a print, ranked by median
    daily traded value over the lookback (missing days count as zero value).
    """
    W = view.close.shape[0]
    eq_today = view.is_eq[-1] & ~np.isnan(view.close[-1])
    ok = eq_today & (view.close[-1] >= spec.min_price)
    if spec.exclude_etfs:
        ok &= ~view.is_etf
    hist = min(spec.min_history_days, W)
    ok &= np.sum(~np.isnan(view.close[-hist:]), axis=0) >= 0.9 * hist
    if spec.min_history_days > W:
        ok &= False  # not enough window to judge history
    lv = view.value[-spec.liquidity_lookback_days:]
    med = np.median(np.where(np.isnan(lv), 0.0, lv), axis=0)
    cand = np.flatnonzero(ok)
    order = cand[np.argsort(-med[cand], kind="stable")]
    return order[: spec.size]


def factor_table(view: PointInTimeView, cols: np.ndarray, index_name: str = "Nifty 50",
                 full: bool = False) -> pd.DataFrame:
    """Memoised per view: every strategy evaluated on the same day shares one table.
    Returns a copy so callers can add columns freely."""
    key = ("factors", tuple(int(c) for c in cols), index_name, full)
    if key not in view._memo:
        view._memo[key] = _factor_table(view, cols, index_name, full)
    return view._memo[key].copy()


def _factor_table(view: PointInTimeView, cols: np.ndarray, index_name: str = "Nifty 50",
                  full: bool = False) -> pd.DataFrame:
    """Per-stock signals for the given columns. Index = symbol.
    `full=True` adds the oscillators shown in reports (RSI, MACD, EMA cross); ranking
    never uses them, so the backtest skips them for speed."""
    adj = view.adj_close[:, cols]
    ret = view.ret[:, cols]
    r1m = ind.total_return(adj, 21)
    r3m = ind.total_return(adj, 63)
    r6m = ind.total_return(adj, 126)
    r12m = ind.total_return(adj, 252)
    r12_1 = ind.total_return(adj, 252, skip=21)
    vol1y = ind.volatility(ret, 252)
    vol6m = ind.volatility(ret, 126)
    hi, lo, pos = ind.range_52w(adj)
    above200 = ind.above_sma(adj, 200)
    nan = np.full(len(cols), np.nan)
    rsi14 = ind.rsi_last(adj, 14) if len(cols) else nan
    # delivery: recent vs long-run share of traded quantity taken into demat (accumulation)
    dv = view.deliv_pct[:, cols].astype("float64")
    with np.errstate(invalid="ignore", divide="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        d20, d250 = np.nanmean(dv[-20:], axis=0), np.nanmean(dv[-250:], axis=0)
        dsd = np.nanstd(dv[-250:], axis=0)
        deliv_z = np.where(dsd > 0, (d20 - d250) / dsd, np.nan)
    # insiders: net market buying in the last 42 sessions (~60 calendar days), scaled by daily liquidity
    ins = view.insider_net[-42:, cols].astype("float64").sum(axis=0)
    ins_sells = (view.insider_net[-42:, cols] < 0).any(axis=0)
    adv_val = np.median(np.nan_to_num(view.value[-126:, cols]), axis=0)
    if full:
        _, _, hist = ind.macd(adj)
        macd_hist = hist[-1]
        ema20 = ind.ema(ind.ffill(adj), 20)[-1]
        ema50 = ind.ema(ind.ffill(adj), 50)[-1]
    else:
        macd_hist = ema20 = ema50 = nan
    nifty = view.index(index_name)
    if len(nifty) >= 253:
        n6 = nifty[-1] / nifty[-127] - 1
        n12 = nifty[-1] / nifty[-253] - 1
    else:
        n6 = n12 = np.nan
    with np.errstate(invalid="ignore", divide="ignore"):
        df = pd.DataFrame({
            "price": view.close[-1, cols],
            "r1m": r1m, "r3m": r3m, "r6m": r6m, "r12m": r12m, "r12_1": r12_1,
            "vol1y": vol1y, "vol6m": vol6m,
            "mom6_va": r6m / vol6m, "mom12_va": r12m / vol1y,
            "rs6_vs_index": (1 + r6m) / (1 + n6) - 1, "rs12_vs_index": (1 + r12m) / (1 + n12) - 1,
            "hi52": hi, "lo52": lo, "pos52": pos, "pct_off_high": 1 - view.close[-1, cols] / hi,
            "above200": above200, "rsi14": rsi14, "macd_hist": macd_hist,
            "ema20_gt_ema50": ema20 > ema50,
            "adv_cr": adv_val / 1e7,
            "deliv20": d20, "deliv250": d250, "deliv_z": deliv_z,
            "insider_net_60d": ins, "insider_buy_rel": np.where(adv_val > 0, ins / adv_val, np.nan),
            "insider_any_sell_60d": ins_sells,
        }, index=pd.Index(view.symbols[cols], name="symbol"))
    # NSE momentum-index style score: mean of the z-scores of 6m and 12m vol-adjusted returns
    df["mom_score"] = (ind.zscore(df["mom6_va"].to_numpy()) + ind.zscore(df["mom12_va"].to_numpy())) / 2 \
        if len(df) else np.array([])
    return df
