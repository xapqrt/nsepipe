"""Builds a PointInTimeView from the full Panel. This is the single choke point
through which market data reaches strategy code. Slices end at row t inclusive;
`PointInTimeView.build` copies and freezes them.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.store import Panel
from ..pit.view import PointInTimeView


def build_view(panel: Panel, t: int, lookback: int = 300) -> PointInTimeView:
    if t < 0 or t >= panel.n_days:
        raise IndexError(t)
    lo = max(0, t - lookback + 1)
    sl = slice(lo, t + 1)
    close = panel.close[sl]
    cols = np.flatnonzero(~np.all(np.isnan(close), axis=0))  # symbols seen in the window
    asof = pd.Timestamp(panel.dates[t]).date()
    return PointInTimeView.build(
        asof=asof,
        dates=panel.dates[sl],
        symbols=panel.symbols[cols],
        close=close[:, cols],
        ret=panel.ret[sl][:, cols],
        value=panel.value[sl][:, cols],
        is_eq=panel.is_eq[sl][:, cols],
        is_etf=panel.is_etf[cols],
        index_close={k: v[: t + 1] for k, v in panel.index_close.items()},
        index_pe={k: v[: t + 1] for k, v in panel.index_pe.items()},
        index_divy={k: v[: t + 1] for k, v in panel.index_divy.items()},
        index_dates=panel.dates[: t + 1],
        deliv_pct=panel.deliv_pct[sl][:, cols] if panel.deliv_pct is not None else None,
        insider_net=panel.insider_net[sl][:, cols] if panel.insider_net is not None else None,
    )
