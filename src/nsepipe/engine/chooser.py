"""Nested walk-forward strategy chooser (registered as hypothesis `chooser_v1`).

At each selection date s (first decision of every year from `first_selection_year`,
plus "now" for the live pick) the chooser sees ONLY weekly excess returns dated <= s
and, separately for the core and play families:

  1. keeps candidates whose trailing mean weekly excess over the base is > 0,
  2. whose Deflated Sharpe of that excess (N = candidates in the family, V = spread of
     their trailing Sharpe ratios) is >= min_dsr,
  3. and that are FLAT: every +/-20% parameter neighbour also has positive trailing
     excess, and the neighbours' mean excess is at least half the centre's (a lone
     spike in parameter space is curve-fitting, not an effect),
  4. picks the survivor with the highest DSR; if none survive, the base (core_sip /
     no play).

Candidate curves come from one causal simulation per candidate over the whole
history; truncating such a curve at s is identical to simulating up to s (the
firewall tests prove decisions and account values up to T never depend on data
after T). The chooser itself is a pure function of curves truncated at s, and
tests/test_chooser.py checks that poisoning everything after s leaves its pick at s
unchanged.

The chooser's own track record (the "outer" loop) is produced by simulating a
portfolio that follows its yearly picks, which the gate compares with core_sip.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .. import metrics as M


@dataclass
class CandidateStats:
    id: str
    mean_excess: float
    ann_excess: float
    sharpe: float
    dsr: float
    n_obs: int
    neighbours: dict[str, float] = field(default_factory=dict)  # neighbour id -> mean excess
    flat: bool = False
    flat_reason: str = ""
    eligible: bool = False
    reason: str = ""

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def flatness(center_mean: float, neigh: dict[str, float]) -> tuple[bool, str]:
    if not neigh:
        return True, "no tunable parameters"
    vals = np.array(list(neigh.values()), dtype=float)
    if np.any(~np.isfinite(vals)):
        return False, "a neighbour has no data"
    if np.any(vals <= 0):
        bad = [k for k, v in neigh.items() if v <= 0]
        return False, f"{len(bad)}/{len(vals)} neighbours do not beat the base ({bad[0]} ...)"
    if center_mean > 0 and vals.mean() < 0.5 * center_mean:
        return False, f"centre excess is a spike: neighbours average {vals.mean() / center_mean:.0%} of it"
    return True, f"all {len(vals)} neighbours beat the base"


def evaluate_family(excess: dict[str, pd.Series], neighbours: dict[str, list[str]], upto, min_dsr: float,
                    n_total: int | None = None) -> dict[str, CandidateStats]:
    """Stats for every centre using only weeks <= upto."""
    cut = {k: (v[v.index <= pd.Timestamp(upto)] if upto is not None else v) for k, v in excess.items()}
    centres = list(neighbours)
    srs = []
    for c in centres:
        e = cut[c].dropna()
        srs.append(float(e.mean() / e.std(ddof=1)) if len(e) > 2 and e.std(ddof=1) > 0 else float("nan"))
    out = {}
    for c, sr in zip(centres, srs):
        e = cut[c].dropna()
        if len(e) < 52:
            out[c] = CandidateStats(c, float("nan"), float("nan"), sr, float("nan"), len(e),
                                    reason="less than one year of history")
            continue
        d = M.deflated_sharpe(e.to_numpy(), srs, n_total, var_floor=True)
        nb = {n: float(cut[n].dropna().mean()) if n in cut and len(cut[n].dropna()) else float("nan")
              for n in neighbours[c]}
        flat, why = flatness(float(e.mean()), nb)
        st = CandidateStats(c, float(e.mean()), float(e.mean() * 52), sr, float(d.get("dsr", np.nan)), len(e),
                            nb, flat, why)
        if not (st.mean_excess > 0):
            st.reason = "trailing excess over base is not positive"
        elif not (np.isfinite(st.dsr) and st.dsr >= min_dsr):
            st.reason = f"Deflated Sharpe {st.dsr:.2f} < {min_dsr:.2f}"
        elif not flat:
            st.reason = f"not flat: {why}"
        else:
            st.eligible, st.reason = True, "eligible"
        out[c] = st
    return out


def choose(stats: dict[str, CandidateStats], base) -> tuple[object, str]:
    ok = [s for s in stats.values() if s.eligible]
    if not ok:
        return base, "no candidate survived (excess > 0, DSR, flatness) -> base"
    best = max(ok, key=lambda s: s.dsr)
    return best.id, f"{best.id}: DSR {best.dsr:.2f}, ann. excess {best.ann_excess:+.2%}, {best.flat_reason}"


def selection_dates(dates: np.ndarray, decision_idx: list[int], first_year: int) -> list[pd.Timestamp]:
    d = pd.DatetimeIndex(dates[decision_idx])
    out = []
    for y in sorted(set(d.year)):
        if y < first_year:
            continue
        out.append(d[d.year == y][0])
    return out


def run_chooser(excess_core: dict[str, pd.Series], neigh_core: dict[str, list[str]],
                excess_play: dict[str, pd.Series], neigh_play: dict[str, list[str]],
                sel_dates: list[pd.Timestamp], params: dict, n_core: int | None = None,
                n_play: int | None = None) -> list[dict]:
    """The chooser's picks at each selection date, each using only data <= that date."""
    picks = []
    for s in sel_dates:
        cs = evaluate_family(excess_core, neigh_core, s, float(params["min_dsr"]), n_core)
        ps = evaluate_family(excess_play, neigh_play, s, float(params["min_dsr"]), n_play)
        core, core_why = choose(cs, "core_sip")
        play, play_why = choose(ps, None)
        picks.append({"date": s, "core": core, "play": play, "core_reason": core_why, "play_reason": play_why,
                      "core_stats": {k: v.as_dict() for k, v in cs.items()},
                      "play_stats": {k: v.as_dict() for k, v in ps.items()}})
    return picks


def schedule_from_picks(picks: list[dict], base=("core_sip", None)):
    """date-str -> (core, play) following the most recent pick at or before that date."""
    keys = [pd.Timestamp(p["date"]) for p in picks]

    def sched(day: str):
        t = pd.Timestamp(day)
        i = int(np.searchsorted(np.array(keys, dtype="datetime64[ns]"), np.datetime64(t), side="right")) - 1
        if i < 0:
            return base
        return picks[i]["core"], picks[i]["play"]
    return sched
