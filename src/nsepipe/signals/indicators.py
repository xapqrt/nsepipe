"""Technical indicators, implemented directly in numpy.

Why not TA-Lib / pandas-ta at runtime: the research crew found pandas-ta's last
release is a pre-release and TA-Lib is excellent but a C dependency. These few
formulas are short, vectorise across the whole universe at once (TA-Lib is
per-series), and are verified against TA-Lib in tests/test_indicators.py when
TA-Lib is installed. Every function uses only rows <= the last row of its input.

Conventions: `x` is 1-D (one series) or 2-D (days x symbols); output has the same
shape; NaN where the indicator is not yet defined.
"""
from __future__ import annotations

import numpy as np

TD = 252


def _2d(x: np.ndarray) -> tuple[np.ndarray, bool]:
    x = np.asarray(x, dtype="float64")
    return (x[:, None], True) if x.ndim == 1 else (x, False)


def _back(y: np.ndarray, was1d: bool) -> np.ndarray:
    return y[:, 0] if was1d else y


def ffill(x: np.ndarray) -> np.ndarray:
    a, one = _2d(x)
    mask = np.isnan(a)
    idx = np.where(~mask, np.arange(a.shape[0])[:, None], 0)
    np.maximum.accumulate(idx, axis=0, out=idx)
    out = a[idx, np.arange(a.shape[1])]
    out[np.cumsum(~mask, axis=0) == 0] = np.nan
    return _back(out, one)


def sma(x: np.ndarray, n: int) -> np.ndarray:
    a, one = _2d(x)
    out = np.full_like(a, np.nan)
    if a.shape[0] >= n:
        c = np.nancumsum(np.vstack([np.zeros((1, a.shape[1])), a]), axis=0)
        cnt = np.cumsum(np.vstack([np.zeros((1, a.shape[1])), ~np.isnan(a)]), axis=0)
        s = c[n:] - c[:-n]
        k = cnt[n:] - cnt[:-n]
        with np.errstate(invalid="ignore", divide="ignore"):
            out[n - 1:] = np.where(k == n, s / n, np.nan)
    return _back(out, one)


def ema(x: np.ndarray, n: int, wilder: bool = False) -> np.ndarray:
    """EMA seeded with the SMA of the first n valid values (TA-Lib convention)."""
    a, one = _2d(x)
    alpha = 1.0 / n if wilder else 2.0 / (n + 1)
    out = np.full_like(a, np.nan)
    for j in range(a.shape[1]):
        col = a[:, j]
        ok = np.flatnonzero(~np.isnan(col))
        if len(ok) < n:
            continue
        start = ok[0]
        seg = col[start:]
        if np.isnan(seg).any():  # gaps: forward fill inside the series
            seg = ffill(seg)
        e = np.empty_like(seg)
        e[: n - 1] = np.nan
        e[n - 1] = seg[:n].mean()
        for i in range(n, len(seg)):
            e[i] = alpha * seg[i] + (1 - alpha) * e[i - 1]
        out[start:, j] = e
    return _back(out, one)


def rsi(x: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder RSI (matches TA-Lib RSI)."""
    a, one = _2d(x)
    out = np.full_like(a, np.nan)
    for j in range(a.shape[1]):
        col = a[:, j]
        ok = np.flatnonzero(~np.isnan(col))
        if len(ok) <= n:
            continue
        seg = ffill(col[ok[0]:])
        d = np.diff(seg)
        up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
        au, ad = up[:n].mean(), dn[:n].mean()
        r = np.full(len(seg), np.nan)
        r[n] = 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
        for i in range(n + 1, len(seg)):
            au = (au * (n - 1) + up[i - 1]) / n
            ad = (ad * (n - 1) + dn[i - 1]) / n
            r[i] = 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
        out[ok[0]:, j] = r
    return _back(out, one)


def macd(x: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9):
    """MACD line, signal line, histogram (TA-Lib-compatible seeding)."""
    a, one = _2d(x)
    # TA-Lib convention: the fast EMA is seeded so its first value lands on the slow
    # EMA's first bar (seed window = the `fast` values ending there).
    f = np.full_like(a, np.nan)
    off = slow - fast
    for j in range(a.shape[1]):
        ok = np.flatnonzero(~np.isnan(a[:, j]))
        if len(ok) >= slow:
            st = ok[0] + off
            f[st:, j] = ema(a[st:, j], fast)
    line = f - ema(a, slow)
    sig = np.full_like(line, np.nan)
    for j in range(line.shape[1]):
        col = line[:, j]
        ok = np.flatnonzero(~np.isnan(col))
        if len(ok) >= signal:
            sig[ok[0]:, j] = ema(col[ok[0]:], signal)
    return _back(line, one), _back(sig, one), _back(line - sig, one)


def total_return(adj: np.ndarray, lookback: int, skip: int = 0) -> np.ndarray:
    """Return over [t-lookback, t-skip] using the last row as t. Shape (S,)."""
    a, one = _2d(adj)
    W = a.shape[0]
    if W <= lookback:
        r = np.full(a.shape[1], np.nan)
    else:
        r = a[W - 1 - skip] / a[W - 1 - lookback] - 1.0
    return r[0] if one else r


def volatility(ret: np.ndarray, n: int = TD, min_frac: float = 0.8) -> np.ndarray:
    """Annualised stdev of the last n daily returns. Shape (S,)."""
    a, one = _2d(ret)
    seg = a[-n:]
    cnt = np.sum(~np.isnan(seg), axis=0)
    with np.errstate(invalid="ignore"):
        v = np.nanstd(seg, axis=0, ddof=1) * np.sqrt(TD)
    v = np.where(cnt >= min_frac * n, v, np.nan)
    return v[0] if one else v


def range_52w(adj: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(52w high, 52w low, position of last price in the range 0..1). Shape (S,)."""
    a, one = _2d(adj)
    seg = a[-TD:]
    hi = np.nanmax(np.where(np.isnan(seg), -np.inf, seg), axis=0)
    lo = np.nanmin(np.where(np.isnan(seg), np.inf, seg), axis=0)
    last = ffill(seg)[-1]
    with np.errstate(invalid="ignore", divide="ignore"):
        pos = (last - lo) / (hi - lo)
    hi = np.where(np.isfinite(hi), hi, np.nan)
    lo = np.where(np.isfinite(lo), lo, np.nan)
    if one:
        return hi[0], lo[0], pos[0]
    return hi, lo, pos


def drawdown_from_high(x: np.ndarray, n: int = TD) -> float:
    """1-D: fractional fall of the last value from the max of the last n values."""
    seg = np.asarray(x, dtype="float64")[-n:]
    seg = seg[~np.isnan(seg)]
    if len(seg) == 0:
        return float("nan")
    return float(1.0 - seg[-1] / seg.max())


def above_sma(x: np.ndarray, n: int = 200) -> np.ndarray:
    a, one = _2d(x)
    f = ffill(a)
    s = sma(f, n)
    with np.errstate(invalid="ignore"):
        r = f[-1] > s[-1]
    r = np.where(np.isnan(s[-1]), False, r)
    return r[0] if one else r


def zscore(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype="float64")
    if np.sum(~np.isnan(x)) < 2:
        return np.zeros_like(x)
    m, s = np.nanmean(x), np.nanstd(x)
    return (x - m) / s if s > 0 else np.zeros_like(x)


def percentile_rank(history: np.ndarray, value: float) -> float:
    h = np.asarray(history, dtype="float64")
    h = h[~np.isnan(h)]
    if len(h) == 0 or np.isnan(value):
        return float("nan")
    return float(np.mean(h <= value))


def rsi_last(adj: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder RSI of the LAST row for every column at once (shape (S,)).
    Seeded at each column's first valid row inside the window, exactly like `rsi`
    applied to that window, but vectorised across columns (one pass over rows)."""
    a = ffill(np.asarray(adj, dtype="float64"))
    W, S = a.shape
    out = np.full(S, np.nan)
    first = np.where(np.isnan(a).all(axis=0), W, np.argmax(~np.isnan(a), axis=0))
    for f0 in np.unique(first):
        if W - f0 <= n:
            continue
        cols = np.flatnonzero(first == f0)
        seg = a[f0:, cols]
        d = np.diff(seg, axis=0)
        up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
        au, ad = up[:n].mean(axis=0), dn[:n].mean(axis=0)
        for i in range(n, d.shape[0]):
            au = (au * (n - 1) + up[i]) / n
            ad = (ad * (n - 1) + dn[i]) / n
        with np.errstate(divide="ignore", invalid="ignore"):
            out[cols] = np.where(ad == 0, 100.0, 100 - 100 / (1 + au / ad))
    return out
