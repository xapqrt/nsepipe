from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nsepipe import config as C  # noqa: E402
from nsepipe.data.store import Panel  # noqa: E402


def synthetic_panel(n_days: int = 700, n_sym: int = 60, seed: int = 7, start: str = "2015-01-01") -> Panel:
    """Random-walk market with an ETF, gaps, a split and a dividend: enough to
    exercise every code path without network or real data."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=n_days).values.astype("datetime64[D]")
    syms = np.array([f"S{i:03d}" for i in range(n_sym - 1)] + ["NIFTYBEES"])
    mu = rng.normal(0.0004, 0.0004, n_sym)
    r = rng.normal(mu, 0.018, (n_days, n_sym))
    r[:, -1] = rng.normal(0.0004, 0.01, n_days)
    close = 100 * np.cumprod(1 + r, axis=0)
    prev = np.vstack([close[:1] / (1 + r[:1]), close[:-1]])
    opn = prev * (1 + rng.normal(0, 0.004, (n_days, n_sym)))
    value = rng.lognormal(18, 1, (n_days, n_sym))
    # gaps: one stock stops trading (delisting) and some random holes
    close[n_days // 2:, 3] = np.nan
    holes = rng.random((n_days, n_sym)) < 0.01
    close[holes] = np.nan
    opn[np.isnan(close)] = np.nan
    value[np.isnan(close)] = np.nan
    ret = close / prev - 1
    is_eq = ~np.isnan(close)
    is_etf = np.array([False] * (n_sym - 1) + [True])
    idx = 8000 * np.cumprod(1 + np.nanmean(r[:, :-1], axis=1))
    pe = 20 + np.cumsum(rng.normal(0, 0.05, n_days))
    deliv = np.where(np.isnan(close), np.nan, rng.uniform(20, 80, (n_days, n_sym))).astype("float32")
    insider = np.zeros((n_days, n_sym), dtype="float32")
    hits = rng.random((n_days, n_sym)) < 0.004
    insider[hits] = rng.normal(5e6, 2e7, hits.sum())
    p = Panel(dates=dates, symbols=syms, open=opn, high=np.fmax(opn, close), low=np.fmin(opn, close),
              close=close, prevclose=prev, value=value, ret=ret, is_eq=is_eq, is_etf=is_etf,
              index_close={"Nifty 50": idx}, index_pe={"Nifty 50": pe},
              index_divy={"Nifty 50": np.full(n_days, 1.3)}, deliv_pct=deliv, insider_net=insider)
    return p


@pytest.fixture(scope="session")
def cfg():
    c = C.load()
    c = C.Config(C.deep_merge(c, {"backtest": {"start": "2016-01-01", "end": None, "lookback_days": 300},
                                  "universe": {"size": 20, "min_history_days": 120, "min_price": 1}}))
    from nsepipe import registry as R
    return R.strategy_cfg(c, with_neighbours=True)


@pytest.fixture(scope="session")
def panel():
    return synthetic_panel()


def real_panel_or_skip():
    d = ROOT / "data" / "panel" / "prices.parquet"
    if not d.exists():
        pytest.skip("real NSE data not downloaded (run `nsepipe fetch`)")
    from nsepipe.data.store import load_panel
    return load_panel(ROOT / "data")
