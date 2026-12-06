"""Performance and overfitting statistics.

With weekly contributions, plain CAGR of the account value is meaningless (most of
the growth is your own money). We therefore report:
  * XIRR  - money-weighted return of your actual cash flows (what you experience)
  * TWR   - time-weighted return, i.e. the return of one rupee held throughout;
            CAGR, max drawdown, Sharpe and hit rate are computed on TWR.
Overfitting controls (López de Prado / Bailey et al.):
  * Probabilistic & Deflated Sharpe Ratio (DSR)
  * Probability of Backtest Overfitting via CSCV (PBO)
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import optimize, stats

EULER = 0.5772156649015329


def xirr(dates: list, flows: list[float]) -> float:
    """Annualised IRR of irregular cash flows (negative = money in)."""
    if not flows or all(f >= 0 for f in flows) or all(f <= 0 for f in flows):
        return float("nan")
    d0 = pd.Timestamp(dates[0])
    t = np.array([(pd.Timestamp(d) - d0).days / 365.25 for d in dates])
    f = np.array(flows, dtype=float)

    def npv(r: float) -> float:
        return float(np.sum(f / (1 + r) ** t))
    try:
        return float(optimize.brentq(npv, -0.95, 10.0, maxiter=500))
    except ValueError:
        return float("nan")


def twr_series(values: np.ndarray, flows: np.ndarray) -> np.ndarray:
    """Daily TWR returns. Flow on day t arrives at the close of day t."""
    v = np.asarray(values, dtype=float)
    f = np.asarray(flows, dtype=float)
    r = np.full(len(v), np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        r[1:] = (v[1:] - f[1:]) / v[:-1] - 1.0
    r[~np.isfinite(r)] = np.nan
    return r


def nav_from_returns(r: np.ndarray) -> np.ndarray:
    return np.cumprod(1.0 + np.nan_to_num(r))


def cagr(nav: np.ndarray, dates: np.ndarray) -> float:
    years = (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days / 365.25
    if years <= 0 or nav[0] <= 0:
        return float("nan")
    return float((nav[-1] / nav[0]) ** (1 / years) - 1)


def max_drawdown(nav: np.ndarray) -> float:
    peak = np.maximum.accumulate(nav)
    return float(np.max(1 - nav / peak)) if len(nav) else float("nan")


def weekly_returns(dates: np.ndarray, nav: np.ndarray) -> pd.Series:
    s = pd.Series(nav, index=pd.DatetimeIndex(dates))
    return s.resample("W-FRI").last().pct_change().dropna()


def sharpe(r: pd.Series | np.ndarray, periods: int = 52, rf_annual: float = 0.0) -> float:
    r = np.asarray(r, dtype=float)
    r = r[~np.isnan(r)] - rf_annual / periods
    if len(r) < 3 or r.std(ddof=1) == 0:
        return float("nan")
    return float(r.mean() / r.std(ddof=1) * math.sqrt(periods))


# ----------------------------------------------------------- overfitting stats
def probabilistic_sharpe(sr: float, n: int, skew: float, kurt: float, sr_benchmark: float = 0.0) -> float:
    """PSR (Bailey & López de Prado 2012). sr, sr_benchmark are per-period (not annualised);
    kurt is raw kurtosis (3 for normal)."""
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if n < 3 or denom <= 0:
        return float("nan")
    return float(stats.norm.cdf((sr - sr_benchmark) * math.sqrt(n - 1) / math.sqrt(denom)))


def expected_max_sharpe(n_trials: int, var_sr: float) -> float:
    """E[max SR] of n_trials unskilled strategies (False Strategy Theorem)."""
    if n_trials <= 1:
        return 0.0
    z = stats.norm.ppf
    return float(math.sqrt(var_sr) * ((1 - EULER) * z(1 - 1 / n_trials) + EULER * z(1 - 1 / (n_trials * math.e))))


def deflated_sharpe(returns: np.ndarray, trial_srs: list[float], n_total: int | None = None,
                    extra_srs: list[float] | None = None, var_floor: bool = True) -> dict:
    """DSR of `returns` given the per-period Sharpe ratios of the trials tried now.
    `n_total` (cumulative trials ever, from the ledger) raises N if larger, so a
    self-improvement loop that keeps testing ideas is penalised for it."""
    r = np.asarray(returns, dtype=float)
    r = r[~np.isnan(r)]
    if len(r) < 10 or r.std(ddof=1) == 0:
        return {"dsr": float("nan")}
    sr = r.mean() / r.std(ddof=1)
    sk = float(stats.skew(r))
    ku = float(stats.kurtosis(r, fisher=False))
    srs = np.array([s for s in list(trial_srs) + list(extra_srs or []) if np.isfinite(s)])
    var = float(srs.var(ddof=1)) if len(srs) > 1 else 0.0
    if var_floor:
        # null variance of a Sharpe estimate is ~1/T: pruning failed trials can't shrink V below it
        var = max(var, 1.0 / len(r))
    n = max(len(srs), int(n_total or 0))
    sr0 = expected_max_sharpe(n, var) if var > 0 else 0.0
    return {"dsr": probabilistic_sharpe(sr, len(r), sk, ku, sr0), "sr_per_period": float(sr),
            "sr0": sr0, "n_trials": int(n), "skew": sk, "kurtosis": ku, "n_obs": int(len(r))}


def pbo_cscv(perf: np.ndarray, s: int = 16, metric=None) -> dict:
    """Probability of Backtest Overfitting via combinatorially symmetric CV.
    perf: (T, N) matrix of per-period returns for N trial configurations."""
    m = np.asarray(perf, dtype=float)
    m = m[~np.isnan(m).any(axis=1)]
    T, N = m.shape
    if N < 2 or T < s * 4:
        return {"pbo": float("nan"), "n_combos": 0}
    metric = metric or (lambda x: x.mean(axis=0) / (x.std(axis=0, ddof=1) + 1e-12))
    blocks = np.array_split(np.arange(T), s)
    lambdas, is_best, oos_of_best = [], [], []
    for combo in itertools.combinations(range(s), s // 2):
        is_idx = np.concatenate([blocks[i] for i in combo])
        oos_idx = np.concatenate([blocks[i] for i in range(s) if i not in combo])
        is_perf, oos_perf = metric(m[is_idx]), metric(m[oos_idx])
        n_star = int(np.argmax(is_perf))
        rank = stats.rankdata(oos_perf)[n_star] / (N + 1)
        lambdas.append(math.log(rank / (1 - rank)))
        is_best.append(is_perf[n_star])
        oos_of_best.append(oos_perf[n_star])
    lam = np.array(lambdas)
    slope = float(np.polyfit(is_best, oos_of_best, 1)[0]) if len(set(is_best)) > 1 else float("nan")
    return {"pbo": float(np.mean(lam <= 0)), "n_combos": len(lam), "is_oos_slope": slope,
            "prob_oos_loss": float(np.mean(np.array(oos_of_best) < 0))}


@dataclass
class SegmentStats:
    xirr: float
    twr_cagr: float
    max_dd: float
    sharpe: float
    vol: float
    final_value: float
    contributed: float

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def segment_stats(dates: np.ndarray, values: np.ndarray, flows: np.ndarray, start=None, end=None) -> SegmentStats:
    """Stats over [start, end]. The account value at the segment start is treated
    as money invested at that moment, so segments chain correctly."""
    d = pd.DatetimeIndex(dates)
    m = np.ones(len(d), bool)
    if start is not None:
        m &= d >= pd.Timestamp(start)
    if end is not None:
        m &= d <= pd.Timestamp(end)
    idx = np.flatnonzero(m)
    if len(idx) < 10:
        return SegmentStats(*(float("nan"),) * 7)
    v, f, dd = np.asarray(values)[idx], np.asarray(flows)[idx], d[idx]
    cf_dates = [dd[0]] + list(dd[1:][f[1:] != 0]) + [dd[-1]]
    first_value = v[0] if v[0] > 0 else f[0]
    cf = [-first_value] + list(-f[1:][f[1:] != 0]) + [v[-1]]
    r = twr_series(v, f)
    r[0] = np.nan
    nav = nav_from_returns(r)
    wr = weekly_returns(dd, nav)
    return SegmentStats(
        xirr=xirr(cf_dates, cf), twr_cagr=cagr(nav, dd.values), max_dd=max_drawdown(nav),
        sharpe=sharpe(wr), vol=float(wr.std(ddof=1) * math.sqrt(52)) if len(wr) > 2 else float("nan"),
        final_value=float(v[-1]), contributed=float(first_value + f[1:].sum()))


def stationary_bootstrap_pvalue(x: np.ndarray, n_boot: int = 5000, mean_block: float = 8.0,
                                seed: int = 12345) -> dict:
    """One-sided p-value for H0: mean(x) <= 0 via the stationary bootstrap of
    Politis & Romano (1994), which keeps the autocorrelation of weekly returns.
    Resamples the de-meaned series; p = share of bootstrap means >= observed mean."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 20:
        return {"p": float("nan"), "n": n}
    rng = np.random.default_rng(seed)
    obs = x.mean()
    z = x - obs
    p_new = 1.0 / mean_block
    means = np.empty(n_boot)
    for b in range(n_boot):
        idx = np.empty(n, dtype=int)
        i = rng.integers(n)
        for k in range(n):
            if k > 0 and rng.random() < p_new:
                i = rng.integers(n)
            idx[k] = i
            i = (i + 1) % n
        means[b] = z[idx].mean()
    lo, hi = np.percentile(means + obs, [5, 95])
    return {"p": float(np.mean(means >= obs)), "n": n, "mean": float(obs), "ci90": [float(lo), float(hi)]}


def hansen_spa(benchmark: np.ndarray, models: np.ndarray, block: int = 26, reps: int = 2000, seed: int = 7) -> dict:
    """Hansen (2005) Superior Predictive Ability test: H0 = no model beats the
    benchmark. Inputs are per-period RETURNS (higher = better); uses arch's
    stationary bootstrap. Returns the lower/consistent/upper p-values."""
    try:
        from arch.bootstrap import SPA
    except Exception as e:  # pragma: no cover
        return {"error": f"arch not installed: {e}"}
    b = np.asarray(benchmark, dtype=float)
    m = np.asarray(models, dtype=float)
    ok = np.isfinite(b) & np.all(np.isfinite(m), axis=1)
    if ok.sum() < 52 or m.shape[1] == 0:
        return {"error": "not enough data"}
    # series identical to the benchmark (zero loss-differential variance) make SPA unreliable
    keep = np.var(m[ok] - b[ok][:, None], axis=0) > 1e-14
    dropped = int((~keep).sum())
    m = m[:, keep]
    if m.shape[1] == 0:
        return {"error": "every series equals the benchmark", "dropped_identical": dropped}
    spa = SPA(-b[ok], -m[ok], block_size=block, reps=reps, bootstrap="stationary", seed=seed)
    spa.compute()
    pv = spa.pvalues
    return {"lower": float(pv["lower"]), "consistent": float(pv["consistent"]), "upper": float(pv["upper"]),
            "n_models": int(m.shape[1]), "n_obs": int(ok.sum()), "dropped_identical": dropped}
