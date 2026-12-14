"""Data-quality checks that run on every fetch.

missing_sessions_by_prevclose
    If, between two stored sessions d0 < d1, most stocks' PREVCLOSE on d1 differs
    from their stored CLOSE on d0, NSE held a session in between that we do not have
    (Saturday budget sessions, Sunday Muhurat trading, special DR sessions...). The
    exchange calendar does not list most of these, so the prices themselves are the
    detector. Every calendar day strictly between d0 and d1 is a fetch candidate.

unexplained_jumps
    Held or universe stocks whose raw close/prevclose sits outside 0.55..1.9 on a day
    with no corporate-action event: a missed split/consolidation/bonus.
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd


def missing_sessions_by_prevclose(prices: pd.DataFrame, min_share: float = 0.5,
                                  min_names: int = 200) -> list[tuple[dt.date, dt.date, float]]:
    """Returns (d0, d1, share_mismatched) for every suspicious gap."""
    p = prices[prices["series"] == "EQ"][["date", "symbol", "close", "prevclose"]]
    w_close = p.pivot_table(index="date", columns="symbol", values="close")
    w_prev = p.pivot_table(index="date", columns="symbol", values="prevclose")
    dates = w_close.index
    out = []
    c = w_close.to_numpy()
    pv = w_prev.to_numpy()
    for i in range(1, len(dates)):
        a, b = c[i - 1], pv[i]
        ok = np.isfinite(a) & np.isfinite(b)
        if ok.sum() < min_names:
            continue
        mism = np.abs(b[ok] / a[ok] - 1) > 0.001
        share = float(mism.mean())
        if share >= min_share:
            out.append((dates[i - 1].date(), dates[i].date(), share))
    return out


def candidate_days(gaps: list[tuple[dt.date, dt.date, float]]) -> list[dt.date]:
    days = []
    for d0, d1, _ in gaps:
        d = d0 + dt.timedelta(days=1)
        while d < d1:
            days.append(d)
            d += dt.timedelta(days=1)
    return sorted(set(days))


def unexplained_jumps(panel, symbols: list[str] | None = None, lookback: int = 260) -> list[dict]:
    t0 = max(0, panel.n_days - lookback)
    if symbols is not None and len(symbols) == 0:
        return []  # nothing held: nothing to check (None means "every symbol")
    cols = range(len(panel.symbols)) if symbols is None else [panel.sym_pos[s] for s in symbols if s in panel.sym_pos]
    ev = {(t, e[0]) for t, es in panel.events.items() if t >= t0 for e in es}
    out = []
    with np.errstate(invalid="ignore", divide="ignore"):
        r = panel.close[t0:] / panel.prevclose[t0:]
    # A symbol's first ever traded day is exempt: prevclose there belongs to the
    # predecessor instrument (a listing, a demerger spin-off or a resumption),
    # not to this symbol, so close/prevclose says nothing about a data glitch.
    # Real case: ENNATURE and IGLSPIRITS, listed 2026-11-04 off the India Glycols
    # demerger, were flagged at x0.38 and x4.16.
    first_day = {}
    for j in cols:
        traded = np.flatnonzero(np.isfinite(panel.close[:, j]))
        if traded.size:
            first_day[j] = int(traded[0])
    for j in cols:
        bad = np.flatnonzero((r[:, j] < 0.55) | (r[:, j] > 1.9))
        for k in bad:
            if t0 + k == first_day.get(j):
                continue
            if (t0 + k, j) not in ev:
                out.append({"date": str(pd.Timestamp(panel.dates[t0 + k]).date()), "symbol": panel.symbols[j],
                            "raw_ratio": float(r[k, j])})
    return out
