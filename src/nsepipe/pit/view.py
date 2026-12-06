"""The point-in-time view: the ONLY market data a strategy ever receives.

Guarantees (each one is tested in tests/test_firewall.py):
  1. Every array ends at `asof` (the decision day T). Nothing dated after T exists
     inside the object.
  2. Every array is a fresh copy (`.base is None`) -- not a numpy view into the full
     history, so `arr.base` cannot be used to reach future rows.
  3. Every array is read-only (`writeable=False`), so strategy code cannot corrupt
     shared state that a later decision would read.
  4. Adjusted prices are rebuilt *inside the window* from point-in-time returns and
     anchored at the last known close. A split that happens after T can therefore
     never rescale prices seen at T (the classic back-adjusted-close leak).
  5. Only whitelisted fields are exposed. Labels / forward returns live in
     `nsepipe.labels`, which strategy code is forbidden to import.

This module deliberately imports nothing from nsepipe.data, nsepipe.engine or
nsepipe.labels.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np

TRADING_DAYS = 252


def _ro(a: np.ndarray) -> np.ndarray:
    a = np.array(a, copy=True)  # own memory: a.base is None
    a.setflags(write=False)
    return a


@dataclass(frozen=True)
class PointInTimeView:
    asof: dt.date
    dates: np.ndarray          # (W,) datetime64[D], last element == asof
    symbols: np.ndarray        # (S,)
    close: np.ndarray          # (W,S) raw close, NaN if not traded
    adj_close: np.ndarray      # (W,S) split/bonus-adjusted, anchored at last raw close
    ret: np.ndarray            # (W,S) daily returns close/prevclose-1 (NaN if no trade)
    value: np.ndarray          # (W,S) traded value in rupees
    is_eq: np.ndarray          # (W,S) traded in EQ series
    is_etf: np.ndarray         # (S,)
    index_close: dict          # name -> (H,) full history up to asof
    index_pe: dict
    index_divy: dict
    index_dates: np.ndarray    # (H,)
    deliv_pct: np.ndarray      # (W,S) delivery % (NaN if unknown)
    insider_net: np.ndarray    # (W,S) net insider market-buy value, Rs, on the day it became public
    _pos: dict = field(default_factory=dict, repr=False, compare=False)
    # per-view cache for derived screens (universe, factor table). Lives and dies with
    # this view object, which only ever holds data <= asof.
    _memo: dict = field(default_factory=dict, repr=False, compare=False)

    @staticmethod
    def build(asof: dt.date, dates, symbols, close, ret, value, is_eq, is_etf,
              index_close, index_pe, index_divy, index_dates, deliv_pct=None,
              insider_net=None) -> "PointInTimeView":
        dates = np.asarray(dates, dtype="datetime64[D]")
        if len(dates) == 0:
            raise ValueError("empty view")
        if dates[-1] > np.datetime64(asof, "D"):
            raise AssertionError("view contains data after asof")  # defence in depth
        if len(index_dates) and np.asarray(index_dates, dtype="datetime64[D]")[-1] > np.datetime64(asof, "D"):
            raise AssertionError("index history contains data after asof")
        adj = adjusted_from_returns(np.asarray(close), np.asarray(ret))
        v = PointInTimeView(
            asof=asof, dates=_ro(dates), symbols=_ro(np.asarray(symbols)),
            close=_ro(close), adj_close=_ro(adj), ret=_ro(ret), value=_ro(value),
            is_eq=_ro(is_eq), is_etf=_ro(is_etf),
            index_close={k: _ro(v) for k, v in index_close.items()},
            index_pe={k: _ro(v) for k, v in index_pe.items()},
            index_divy={k: _ro(v) for k, v in index_divy.items()},
            index_dates=_ro(np.asarray(index_dates, dtype="datetime64[D]")),
            deliv_pct=_ro(deliv_pct if deliv_pct is not None else np.full(np.shape(close), np.nan, dtype="float32")),
            insider_net=_ro(insider_net if insider_net is not None else np.zeros(np.shape(close), dtype="float32")),
        )
        object.__setattr__(v, "_pos", {s: i for i, s in enumerate(v.symbols)})
        return v

    # -------------------------------------------------------------- helpers
    def has(self, symbol: str) -> bool:
        return symbol in self._pos

    def col(self, symbol: str) -> int:
        return self._pos[symbol]

    def last_close(self, symbol: str) -> float:
        """Last known raw close at or before asof (NaN if never traded in window)."""
        if symbol not in self._pos:
            return float("nan")
        c = self.close[:, self._pos[symbol]]
        ok = np.flatnonzero(~np.isnan(c))
        return float(c[ok[-1]]) if len(ok) else float("nan")

    def traded_on_asof(self, symbol: str) -> bool:
        return symbol in self._pos and not np.isnan(self.close[-1, self._pos[symbol]])

    def series(self, symbol: str, adjusted: bool = True) -> np.ndarray:
        m = self.adj_close if adjusted else self.close
        return m[:, self._pos[symbol]]

    def index(self, name: str) -> np.ndarray:
        return self.index_close.get(name, np.array([]))


def adjusted_from_returns(close: np.ndarray, ret: np.ndarray) -> np.ndarray:
    """Rebuild an adjusted price matrix from daily returns, anchored at each
    column's last observed close. Missing days carry the level forward.

    level_t = prod_{u<=t}(1+r_u); adj_t = level_t * last_close / level_last.
    Only returns inside the window are used, so the result depends on nothing
    after the window's last row.
    """
    r = np.where(np.isnan(ret), 0.0, ret)
    level = np.cumprod(1.0 + r, axis=0)
    W, S = close.shape
    adj = np.full((W, S), np.nan)
    traded = ~np.isnan(close)
    any_tr = traded.any(axis=0)
    # index of last traded row per column
    last_idx = np.where(any_tr, W - 1 - np.argmax(traded[::-1], axis=0), 0)
    cols = np.arange(S)
    anchor_close = close[last_idx, cols]
    anchor_level = level[last_idx, cols]
    scale = np.where(any_tr, anchor_close / anchor_level, np.nan)
    adj = level * scale
    # before a symbol's first trade inside the window, there is no price
    first_idx = np.where(any_tr, np.argmax(traded, axis=0), W)
    rows = np.arange(W)[:, None]
    adj[rows < first_idx[None, :]] = np.nan
    return adj
