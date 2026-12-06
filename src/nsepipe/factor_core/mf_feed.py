"""Direct Mutual Fund NAV feed (api.mfapi.in) and strict Point-in-Time FactorPanel.

Caches NAV histories as parquet under `<data_dir>/raw/extras/mf_<code>.parquet`
(the exact same layout used by `engine/gate.py`).
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

log = logging.getLogger(__name__)

MFAPI_BASE = "https://api.mfapi.in/mf"
DEFAULT_UA = "nsepipe-factor-core/1.0 (+https://github.com/xapqrt/stocklockedin)"


@dataclass(frozen=True)
class FundSpec:
    key: str
    name: str
    mf_code: int | None
    isin: str
    base_weight: float
    min_weight: float
    max_weight: float
    min_order_inr: float = 100.0
    role: str = "offensive"  # "offensive" or "defensive"
    cash_like: bool = False  # liquid/overnight funds: near-zero volatility

    @staticmethod
    def from_cfg(key: str, d: dict[str, Any]) -> "FundSpec":
        code = d.get("mf_code")
        return FundSpec(
            key=key,
            name=str(d["name"]),
            mf_code=int(code) if code is not None else None,
            isin=str(d.get("isin", "")),
            base_weight=float(d["base_weight"]),
            min_weight=float(d.get("min_weight", 0.05)),
            max_weight=float(d.get("max_weight", 0.50)),
            min_order_inr=float(d.get("min_order_inr", 100.0)),
            role=str(d.get("role", "offensive")),
            cash_like=bool(d.get("cash_like", False)),
        )


def resolve_mf_code(name: str, isin: str = "", timeout: int = 20) -> int:
    """Resolve an AMFI scheme code via api.mfapi.in search when not pinned in config."""
    headers = {"User-Agent": DEFAULT_UA}
    r = requests.get(f"{MFAPI_BASE}/search", params={"q": name}, headers=headers, timeout=timeout)
    r.raise_for_status()
    hits = r.json() or []
    if not hits:
        raise RuntimeError(f"mfapi search returned no schemes for {name!r}")
    # Prefer exact Direct + Growth match
    def _score(item: dict) -> tuple[int, int]:
        sn = str(item.get("schemeName", "")).lower()
        exact = int("direct" in sn and "growth" in sn and "idcw" not in sn and "dividend" not in sn)
        return (exact, -len(sn))

    hits.sort(key=_score, reverse=True)
    if isin:
        for h in hits[:5]:
            code = int(h["schemeCode"])
            try:
                meta = requests.get(f"{MFAPI_BASE}/{code}/latest", headers=headers, timeout=timeout).json().get("meta", {})
                if isin in (meta.get("isin_growth") or "", meta.get("isin_div_reinvestment") or ""):
                    return code
            except Exception:
                continue
    return int(hits[0]["schemeCode"])


def fetch_mf_nav(code: int, cache_dir: Path, refresh: bool = True, timeout: int = 25) -> pd.DataFrame:
    """Fetch full daily NAV series for an AMFI scheme code and cache atomically as parquet."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = cache_dir / f"mf_{code}.parquet"
    if not refresh and p.exists():
        return pd.read_parquet(p)

    headers = {"User-Agent": DEFAULT_UA}
    try:
        r = requests.get(f"{MFAPI_BASE}/{code}", headers=headers, timeout=timeout)
        r.raise_for_status()
        payload = r.json()
        rows = payload.get("data") or []
        if not rows:
            raise RuntimeError(f"empty NAV data for scheme {code}")
        df = pd.DataFrame(rows)
        df["date"] = pd.to_datetime(df["date"], format="%d-%m-%Y", errors="coerce")
        df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
        df = df.dropna(subset=["date", "nav"]).sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
        tmp = p.with_suffix(".parquet.tmp")
        df[["date", "nav"]].to_parquet(tmp, index=False)
        os.replace(tmp, p)
        return df[["date", "nav"]]
    except Exception as e:
        if p.exists():
            log.warning("mfapi fetch failed for %s (%s); using cached %s", code, e, p)
            return pd.read_parquet(p)
        raise RuntimeError(f"Failed to fetch NAV for scheme {code} and no cache exists: {e}") from e


@dataclass(frozen=True)
class FactorPITView:
    """Strict point-in-time read-only view of factor fund NAVs up to `asof` (inclusive)."""
    asof: pd.Timestamp
    dates: np.ndarray              # datetime64[ns] <= asof
    keys: tuple[str, ...]
    navs: np.ndarray               # shape (W, K), read-only copy
    specs: dict[str, FundSpec]
    bench_nav: np.ndarray          # shape (W,), read-only copy

    def series(self, key: str) -> np.ndarray:
        j = self.keys.index(key)
        return self.navs[:, j]

    def last_nav(self, key: str) -> float:
        s = self.series(key)
        valid = s[np.isfinite(s)]
        return float(valid[-1]) if len(valid) else float("nan")


class FactorPanel:
    """Aligned daily NAV matrix for all configured factor funds + benchmark."""

    def __init__(self, dates: pd.DatetimeIndex, nav_df: pd.DataFrame, bench: pd.Series, specs: dict[str, FundSpec]):
        self.dates = pd.DatetimeIndex(dates)
        self.keys = tuple(specs.keys())
        self.specs = dict(specs)
        self.navs = nav_df[list(self.keys)].to_numpy(dtype=float)
        self.bench = bench.to_numpy(dtype=float)

    @property
    def n_days(self) -> int:
        return len(self.dates)

    def build_view(self, t: int, lookback_days: int = 320) -> FactorPITView:
        """Build a fresh, isolated, read-only copy ending at index `t` (never sees > t)."""
        lo = max(0, t - lookback_days + 1)
        sub_navs = np.array(self.navs[lo : t + 1], dtype=float, copy=True)
        sub_navs.setflags(write=False)
        sub_bench = np.array(self.bench[lo : t + 1], dtype=float, copy=True)
        sub_bench.setflags(write=False)
        sub_dates = np.array(self.dates[lo : t + 1].to_numpy(), copy=True)
        sub_dates.setflags(write=False)
        return FactorPITView(
            asof=pd.Timestamp(self.dates[t]),
            dates=sub_dates,
            keys=self.keys,
            navs=sub_navs,
            specs=self.specs,
            bench_nav=sub_bench,
        )


def load_factor_panel(cfg: dict, data_dir: Path, refresh: bool = True) -> FactorPanel:
    """Load/fetch all configured factor_core funds + benchmark into an aligned FactorPanel."""
    fc = cfg["factor_core"]
    cache_dir = Path(data_dir) / "raw" / "extras"
    specs: dict[str, FundSpec] = {}
    series_map: dict[str, pd.Series] = {}

    for key, fcfg in fc["funds"].items():
        sp = FundSpec.from_cfg(key, fcfg)
        code = sp.mf_code
        if code is None:
            code = resolve_mf_code(sp.name, sp.isin)
            sp = FundSpec(
                key=sp.key, name=sp.name, mf_code=code, isin=sp.isin,
                base_weight=sp.base_weight, min_weight=sp.min_weight,
                max_weight=sp.max_weight, min_order_inr=sp.min_order_inr, role=sp.role,
            )
        specs[key] = sp
        df = fetch_mf_nav(code, cache_dir, refresh=refresh)
        series_map[key] = df.set_index("date")["nav"]

    bcfg = fc["benchmark"]
    bcode = int(bcfg["mf_code"])
    bdf = fetch_mf_nav(bcode, cache_dir, refresh=refresh).set_index("date")["nav"]

    # Align on union of business dates where at least one factor fund exists, forward-fill holidays
    all_df = pd.DataFrame(series_map).sort_index()
    all_df = all_df.ffill()
    bench_s = bdf.reindex(all_df.index).ffill()
    # Keep dates where every fund has a valid NAV (so backtests start cleanly on common history)
    valid = all_df.notna().all(axis=1) & bench_s.notna()
    all_df = all_df[valid]
    bench_s = bench_s[valid]
    if all_df.empty:
        raise RuntimeError("No overlapping NAV history across configured factor_core funds")
    return FactorPanel(all_df.index, all_df, bench_s, specs)
