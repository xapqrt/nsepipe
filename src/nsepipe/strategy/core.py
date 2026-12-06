"""Core sleeve: Nifty 50 ETF accumulation (boring by design).

Each core strategy answers one question: how many rupees of the core reserve to
put into the ETF this week. Units are always whole; the remainder waits.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..pit.view import PointInTimeView
from ..signals import indicators as ind

BUY_BUFFER = 1.003  # size orders as if the next open is 0.3% above today's close


@dataclass
class CoreResult:
    spend: float
    multiplier: float
    explanation: str
    change_mind: str
    signals: dict


class CoreSIP:
    name = "core_sip"

    def __init__(self, index_name: str = "Nifty 50", **_):
        self.index_name = index_name

    def multiplier(self, view: PointInTimeView) -> tuple[float, str, str, dict]:
        return 1.0, "Plain weekly accumulation: every core rupee goes into the Nifty 50 ETF.", \
            "Nothing short of the ETF itself breaking (tracking error, liquidity) changes this.", {}

    def plan(self, view: PointInTimeView, reserve: float, base: float, max_reserve_weeks: float = 26) -> CoreResult:
        mult, why, change, sig = self.multiplier(view)
        if self.name == "core_sip":
            target = reserve  # spend everything; rounding leftovers roll into next week
        else:
            target = base * mult
            # Never let the reserve grow without bound when a tilt says "wait".
            target = max(target, reserve - max_reserve_weeks * base)
        return CoreResult(max(0.0, target), mult, why, change, sig)


class CoreValueTilt(CoreSIP):
    """Buy more when Nifty 50 P/E is low relative to its own trailing history."""
    name = "core_value_tilt"

    def __init__(self, lookback_years: float = 5, cheap_pct: float = 0.33, rich_pct: float = 0.67,
                 cheap_mult: float = 1.5, rich_mult: float = 0.5, index_name: str = "Nifty 50", **_):
        super().__init__(index_name)
        self.lb = int(lookback_years * 252)
        self.cheap, self.rich = cheap_pct, rich_pct
        self.cm, self.rm = cheap_mult, rich_mult

    def multiplier(self, view):
        pe = np.asarray(view.index_pe.get(self.index_name, []), dtype=float)
        pe = ind.ffill(pe) if len(pe) else pe
        hist = pe[-self.lb:]
        if len(hist[~np.isnan(hist)]) < 250 or np.isnan(pe[-1]):
            return 1.0, "Not enough P/E history yet; buying the base amount.", "-", {"pe": None}
        p = ind.percentile_rank(hist, pe[-1])
        if p <= self.cheap:
            m, tag = self.cm, "cheap"
        elif p >= self.rich:
            m, tag = self.rm, "expensive"
        else:
            m, tag = 1.0, "fair"
        why = (f"Nifty 50 P/E {pe[-1]:.1f} sits at the {p:.0%} percentile of its trailing "
               f"{self.lb // 252}y range ({tag}) -> buy {m:.2g}x the base amount.")
        change = (f"Multiplier moves to {self.cm:g}x below the {self.cheap:.0%} percentile and "
                  f"{self.rm:g}x above the {self.rich:.0%} percentile.")
        return m, why, change, {"pe": float(pe[-1]), "pe_pct": p}


class CoreDrawdownTilt(CoreSIP):
    """Buy more after the index has fallen from its 52-week high."""
    name = "core_drawdown_tilt"

    def __init__(self, dd1: float = 0.10, dd2: float = 0.20, mult_dd1: float = 1.5, mult_dd2: float = 2.0,
                 mult_normal: float = 0.75, index_name: str = "Nifty 50", **_):
        super().__init__(index_name)
        self.dd1, self.dd2, self.m1, self.m2, self.m0 = dd1, dd2, mult_dd1, mult_dd2, mult_normal

    def multiplier(self, view):
        px = view.index(self.index_name)
        if len(px) < 60:
            return 1.0, "Not enough index history yet.", "-", {}
        dd = ind.drawdown_from_high(px, 252)
        m = self.m2 if dd >= self.dd2 else self.m1 if dd >= self.dd1 else self.m0
        why = f"Nifty 50 is {dd:.1%} below its 52-week high -> buy {m:.2g}x the base amount."
        change = f"{self.m1:g}x once the fall exceeds {self.dd1:.0%}, {self.m2:g}x beyond {self.dd2:.0%}."
        return m, why, change, {"drawdown": dd}


class CoreRSITilt(CoreSIP):
    """Buy more when the Nifty 50 is oversold on its 14-day RSI, less when overbought."""
    name = "core_rsi_tilt"

    def __init__(self, rsi_low: float = 35, rsi_high: float = 70, mult_low: float = 1.5, mult_high: float = 0.5,
                 index_name: str = "Nifty 50", **_):
        super().__init__(index_name)
        self.lo, self.hi, self.ml, self.mh = rsi_low, rsi_high, mult_low, mult_high

    def multiplier(self, view):
        px = np.asarray(view.index(self.index_name), dtype=float)
        if len(px) < 60:
            return 1.0, "Not enough index history yet.", "-", {}
        r = float(ind.rsi(ind.ffill(px[-300:]), 14)[-1])
        m = self.ml if r < self.lo else self.mh if r > self.hi else 1.0
        why = f"Nifty 50 14-day RSI is {r:.0f} -> buy {m:.2g}x the base amount."
        change = f"{self.ml:g}x below RSI {self.lo:g}, {self.mh:g}x above RSI {self.hi:g}."
        return m, why, change, {"nifty_rsi14": r}


CORE_STRATEGIES = {c.name: c for c in (CoreSIP, CoreValueTilt, CoreDrawdownTilt, CoreRSITilt)}


def etf_units(target: float, price: float, reserve: float, nearest: bool) -> int:
    """Whole ETF units. `nearest` rounds the target to the closest unit (so tilts
    average out to their intended rupee amount); never exceeds the reserve."""
    if not price or math.isnan(price) or price <= 0:
        return 0
    p = price * BUY_BUFFER
    affordable = int(reserve // p)
    want = int(round(target / p)) if nearest else int(target // p)
    return max(0, min(affordable, want))
