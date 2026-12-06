"""Labels: what happened AFTER a decision. This is the only module that computes
forward-looking quantities. It exists for evaluation (gate statistics, ledger
outcomes). Strategy/signal code is forbidden from importing it.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..data.store import Panel


def forward_return(panel: Panel, symbol: str, t: int, horizon: int) -> float:
    """Return from the OPEN of t+1 (when an order placed at T would fill) to the
    close of t+horizon, corporate-action-correct. NaN if not computable."""
    j = panel.sym_pos.get(symbol)
    if j is None or t + 1 >= panel.n_days:
        return float("nan")
    end = min(panel.n_days - 1, t + horizon)
    o = panel.open[t + 1, j]
    if math.isnan(o) or o <= 0:
        return float("nan")
    # first day: close/open; later days: chained close/prevclose
    c1 = panel.close[t + 1, j]
    if math.isnan(c1):
        return float("nan")
    r = c1 / o
    rr = panel.ret[t + 2:end + 1, j]
    r *= float(np.prod(1 + np.nan_to_num(rr)))
    return r - 1.0


def index_forward_return(panel: Panel, name: str, t: int, horizon: int, total_return: bool = True) -> float:
    """Index return from the close of t to the close of t+horizon; with total_return,
    the published dividend yield accrues daily (same TRI approximation as the gate)."""
    s = panel.index_close.get(name)
    if s is None or t + 1 >= panel.n_days:
        return float("nan")
    end = min(panel.n_days - 1, t + horizon)
    a = pd.Series(s).ffill().to_numpy()
    if not total_return:
        return float(a[end] / a[t] - 1.0)
    dy = pd.Series(panel.index_divy.get(name, np.zeros(len(a)))).ffill().fillna(0).to_numpy()
    lvl = 1.0
    for k in range(t + 1, end + 1):
        lvl *= a[k] / a[k - 1] + dy[k - 1] / 100 / 252
    return float(lvl - 1.0)


def forward_return_close(panel: Panel, symbol: str, t: int, horizon: int) -> float:
    """Stock TOTAL return from the close of t to the close of t+horizon (same base
    as index_forward_return, so comparisons are fair: no overnight-gap or dividend
    asymmetry)."""
    j = panel.sym_pos.get(symbol)
    if j is None or t + 1 >= panel.n_days:
        return float("nan")
    end = min(panel.n_days - 1, t + horizon)
    rr = panel.ret[t + 1:end + 1, j]
    if np.all(np.isnan(rr)):
        return float("nan")
    return float(np.prod(1 + np.nan_to_num(rr)) - 1.0)


def realized_since(panel: Panel, symbol: str, from_date, to_t: int | None = None) -> float:
    t = panel.day_index(from_date)
    h = (to_t if to_t is not None else panel.n_days - 1) - t
    return forward_return(panel, symbol, t, max(1, h))


def buy_outcomes(panel: Panel, trades: list, index_name: str = "Nifty 50", horizon: int = 126) -> pd.DataFrame:
    """For every play BUY in a backtest: stock vs index over the next `horizon` sessions."""
    rows = []
    for tr in trades:
        if tr.qty <= 0 or tr.sleeve != "play":
            continue
        t = panel.day_index(tr.decided)
        if t + horizon >= panel.n_days:
            continue
        rs = forward_return_close(panel, tr.symbol, t, horizon)
        ri = index_forward_return(panel, index_name, t, horizon)
        rows.append({"decided": tr.decided, "symbol": tr.symbol, "ret": rs, "index_ret": ri,
                     "beat": rs > ri if np.isfinite(rs) and np.isfinite(ri) else np.nan})
    return pd.DataFrame(rows)
