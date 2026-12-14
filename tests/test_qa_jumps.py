"""Regression: a symbol's first traded day is not a data-jump finding.

ENNATURE and IGLSPIRITS listed 2026-11-04 off the India Glycols demerger;
their listing-day close/prevclose ratios (x0.38, x4.16) were reported as
unexplained jumps because prevclose on a listing day belongs to the
predecessor instrument.
"""
import numpy as np
import pandas as pd
import pytest

from nsepipe.data.qa import unexplained_jumps
from nsepipe.data.store import Panel


def _panel(ratios: list[float], listing_day: int = 0) -> Panel:
    """One symbol whose close/prevclose ratio on each day is `ratios`."""
    n = len(ratios)
    dates = pd.date_range("2026-01-01", periods=n, freq="D").values.astype("datetime64[D]")
    prev = np.full((n, 1), 100.0)
    close = prev * np.array(ratios)[:, None]
    value = np.full((n, 1), 1e8)
    ret = close / prev - 1.0
    return Panel(dates=dates, symbols=np.array(["TEST"]), open=close.copy(), close=close,
                 prevclose=prev, value=value, ret=ret,
                 is_eq=np.ones((n, 1), bool), is_etf=np.zeros(1, bool), events={})


def test_first_day_ratio_not_flagged():
    p = _panel([0.38, 1.0, 1.0])  # x0.38 on the listing day itself
    assert unexplained_jumps(p) == []


def test_mid_history_ratio_still_flagged():
    p = _panel([1.0, 1.0, 4.16, 1.0])  # same magnitude mid-history
    out = unexplained_jumps(p)
    assert len(out) == 1
    assert out[0]["symbol"] == "TEST"
    assert out[0]["raw_ratio"] == pytest.approx(4.16)


def test_event_day_still_exempt():
    p = _panel([1.0, 4.16, 1.0])
    p.events[1] = [(0, 0.25, 0.0, 0.0, False)]
    assert unexplained_jumps(p) == []
