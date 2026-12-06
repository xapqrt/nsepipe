"""Play sleeve: individual stocks from the point-in-time liquid universe.

Design constraints that come straight from the cost research:
  * A sell costs Rs 15.34 DP charge per scrip per day + 0.1% STT. On a Rs 1,000
    position that is ~1.6% per exit, so turnover must be tiny: semi-annual
    rebalances with a wide hold buffer (like the NSE momentum indices).
  * Whole shares only: new money buys the most under-weight target that it can
    actually afford; otherwise it waits.

A play strategy returns (targets, sell_list, explanation). The allocator in
portfolio.py turns that into orders subject to the hard 20% cap.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..pit.view import PointInTimeView
from ..signals import indicators as ind
from ..signals.screens import UniverseSpec, factor_table, universe
from .base import PortfolioState


@dataclass
class PlayPlan:
    targets: list[str]
    sells: dict[str, str]          # symbol -> reason
    rebalanced: bool
    table: pd.DataFrame            # factor table of the universe (for the report)
    explanation: str
    allow_buys: bool = True
    no_buy: dict = None            # target -> reason it is not bought this week (still held/targeted)


class _RankedPlay:
    """Rank the universe by a score; hold the top_k; keep a holding while its rank
    stays within top_k * hold_buffer; rebalance every `rebalance_weeks`."""
    name = "ranked"
    score_col = "mom_score"
    ascending = False
    describe = ""

    def __init__(self, top_k: int = 5, hold_buffer: float = 3, rebalance_weeks: int = 26,
                 index_name: str = "Nifty 50", full_table: bool = False, rebalance_phase: int = 1, **_):
        self.k, self.buf, self.rw = int(top_k), float(hold_buffer), int(rebalance_weeks)
        self.index_name = index_name
        self.full = full_table
        # Reviews happen on weeks where (week_no - phase) % rebalance_weeks == 0 (plus the very
        # first week). The phase is an execution detail, not part of the hypothesis: the gate
        # averages every semi-annual book over several phases to remove calendar luck.
        self.phase = int(rebalance_phase)

    def eligible(self, df: pd.DataFrame, view: PointInTimeView) -> pd.Series:
        return df[self.score_col].notna()

    def market_ok(self, view: PointInTimeView) -> bool:
        return True

    def plan(self, view: PointInTimeView, state: PortfolioState, spec: UniverseSpec) -> PlayPlan:
        cols = universe(view, spec)
        df = factor_table(view, cols, self.index_name, full=self.full)
        elig = self.eligible(df, view)
        ranked = df[elig].sort_values(self.score_col, ascending=self.ascending)
        ranks = {s: i + 1 for i, s in enumerate(ranked.index)}
        df["rank"] = [ranks.get(s, np.nan) for s in df.index]
        held = [s for s, sl in state.sleeve.items() if sl == "play" and state.qty(s) > 0]
        due = state.last_play_rebalance is None or (
            (state.week_no - self.phase) % self.rw == 0 and state.week_no != state.last_play_rebalance)
        sells: dict[str, str] = {}
        targets = list(state.play_targets)
        if due:
            limit = self.k * self.buf
            for s in held:
                r = ranks.get(s)
                if r is None:
                    sells[s] = "left the liquid universe or lost eligibility"
                elif r > limit:
                    sells[s] = f"rank {r} fell outside the hold buffer (top {int(limit)})"
            keep = [s for s in held if s not in sells]
            new = [s for s in ranked.index if s not in keep][: max(0, self.k - len(keep))]
            targets = keep + new
        else:
            # between rebalances: drop targets that vanished from the universe (delisting etc.)
            targets = [s for s in targets if s in ranks or state.qty(s) > 0]
        expl = f"{self.describe} Universe: {len(cols)} most liquid NSE stocks as of {view.asof}."
        return PlayPlan(targets=targets, sells=sells, rebalanced=due, table=df, explanation=expl,
                        allow_buys=self.market_ok(view))


class MomentumVolAdj(_RankedPlay):
    name = "mom_vol_adj"
    describe = ("Momentum: average z-score of 6- and 12-month volatility-adjusted returns "
                "(the NSE Momentum-index recipe), top names held, semi-annual review.")


class MomentumTrend(MomentumVolAdj):
    name = "mom_trend"
    describe = ("Momentum with a trend filter: only stocks above their 200-day average, and no "
                "new buys while the Nifty 50 itself is below its 200-day average.")

    def eligible(self, df, view):
        return df[self.score_col].notna() & df["above200"].astype(bool)

    def market_ok(self, view):
        px = view.index(self.index_name)
        return bool(len(px) > 200 and ind.above_sma(px, 200))


class LowVol(_RankedPlay):
    name = "low_vol"
    score_col = "vol1y"
    ascending = True
    describe = "Low volatility: the calmest liquid stocks by 1-year daily volatility, semi-annual review."


class Reversal4W:
    """Short-term reversal: buy the biggest 4-week losers that are still above their
    200-day average; sell after `hold_weeks`. Included because the literature
    documents weekly reversal in India -- and to show the cost model kill it."""
    name = "reversal_4w"

    def __init__(self, top_k: int = 5, hold_weeks: int = 4, index_name: str = "Nifty 50",
                 full_table: bool = False, **_):
        self.k, self.hw, self.index_name, self.full = int(top_k), int(hold_weeks), index_name, full_table

    def plan(self, view, state, spec):
        cols = universe(view, spec)
        df = factor_table(view, cols, self.index_name, full=self.full)
        elig = df["r1m"].notna() & df["above200"].astype(bool)
        ranked = df[elig].sort_values("r1m")
        df["rank"] = np.nan
        df.loc[ranked.index, "rank"] = np.arange(1, len(ranked) + 1)
        held = [s for s, sl in state.sleeve.items() if sl == "play" and state.qty(s) > 0]
        sells = {s: f"held {self.hw}+ weeks" for s in held
                 if state.week_no - state.entry_week.get(s, state.week_no) >= self.hw}
        targets = list(ranked.index[: self.k])
        return PlayPlan(targets=targets, sells=sells, rebalanced=True, table=df,
                        explanation="Short-term reversal: 4-week losers in long-term uptrends, held 4 weeks.")


class MomentumRSIEntry(MomentumVolAdj):
    """Momentum targets, but never ADD to a target while its 14-day RSI is overbought."""
    name = "mom_rsi_entry"
    describe = ("Momentum (NSE recipe) with an RSI entry filter: targets whose 14-day RSI is above the limit "
                "are not bought until they cool off.")

    def __init__(self, rsi_max: float = 70, **kw):
        super().__init__(**kw)
        self.rsi_max = float(rsi_max)

    def plan(self, view, state, spec):
        p = super().plan(view, state, spec)
        rsi = p.table["rsi14"]
        p.no_buy = {s: f"RSI14 {rsi[s]:.0f} > {self.rsi_max:g}" for s in p.targets
                    if s in rsi.index and np.isfinite(rsi[s]) and rsi[s] > self.rsi_max}
        return p


class RSIPullback:
    """Oversold pullbacks inside long-term uptrends: buy the lowest-RSI liquid stocks
    above their 200-day average; sell when RSI recovers or after max_weeks."""
    name = "rsi_pullback"

    def __init__(self, top_k: int = 5, rsi_entry: float = 35, rsi_exit: float = 60, max_weeks: int = 8,
                 index_name: str = "Nifty 50", full_table: bool = False, **_):
        self.k, self.ent, self.ex, self.mw = int(top_k), float(rsi_entry), float(rsi_exit), int(max_weeks)
        self.index_name, self.full = index_name, full_table

    def plan(self, view, state, spec):
        cols = universe(view, spec)
        df = factor_table(view, cols, self.index_name, full=self.full)
        elig = df["rsi14"].notna() & df["above200"].astype(bool) & (df["rsi14"] < self.ent)
        ranked = df[elig].sort_values("rsi14")
        df["rank"] = np.nan
        df.loc[ranked.index, "rank"] = np.arange(1, len(ranked) + 1)
        held = [s for s, sl in state.sleeve.items() if sl == "play" and state.qty(s) > 0]
        sells = {}
        for s in held:
            r = df["rsi14"].get(s, np.nan)
            age = state.week_no - state.entry_week.get(s, state.week_no)
            if s not in df.index:
                sells[s] = "left the liquid universe"
            elif np.isfinite(r) and r > self.ex:
                sells[s] = f"RSI14 recovered to {r:.0f} (> {self.ex:g})"
            elif age >= self.mw:
                sells[s] = f"held {age} weeks (max {self.mw})"
        targets = [s for s in ranked.index[: self.k]]
        return PlayPlan(targets=targets, sells=sells, rebalanced=True, table=df,
                        explanation=f"RSI pullback: liquid stocks above their 200-day average with 14-day RSI "
                                    f"< {self.ent:g}; exit above {self.ex:g} or after {self.mw} weeks.")


class MomentumDelivery(_RankedPlay):
    """Momentum blended with delivery-based accumulation (recent delivery % vs its own
    one-year norm): price strength confirmed by investors taking shares into demat."""
    name = "mom_delivery"
    score_col = "combo"
    describe = ("Momentum + accumulation: average of the momentum z-score and the z-score of recent "
                "delivery % versus its one-year norm, semi-annual review.")

    def __init__(self, deliv_weight: float = 0.5, **kw):
        super().__init__(**kw)
        self.w = float(deliv_weight)

    def eligible(self, df, view):
        dz = ind.zscore(df["deliv_z"].to_numpy())
        mz = ind.zscore(df["mom_score"].to_numpy())
        df["combo"] = (1 - self.w) * mz + self.w * np.where(np.isfinite(dz), dz, 0.0)
        return df["combo"].notna() & df["mom_score"].notna()


class InsiderBuy(_RankedPlay):
    """Stocks whose promoters/directors/KMP made net MARKET purchases in the last ~60
    days (no insider market sales), ranked by buying relative to daily liquidity."""
    name = "insider_buy"
    score_col = "insider_buy_rel"
    describe = ("Insider buying: promoters, directors and key managers buying their own stock in the open "
                "market (SEBI PIT disclosures, dated when made public), quarterly review.")

    def __init__(self, min_rel: float = 0.05, **kw):
        kw.setdefault("rebalance_weeks", 13)
        kw.setdefault("hold_buffer", 2)
        super().__init__(**kw)
        self.min_rel = float(min_rel)

    def eligible(self, df, view):
        return (df["insider_buy_rel"] >= self.min_rel) & ~df["insider_any_sell_60d"].astype(bool)


PLAY_STRATEGIES = {c.name: c for c in (MomentumVolAdj, MomentumTrend, LowVol, Reversal4W, MomentumRSIEntry,
                                       RSIPullback, MomentumDelivery, InsiderBuy)}
