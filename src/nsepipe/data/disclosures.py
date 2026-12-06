"""Alternative data with point-in-time timestamps.

  delivery  NSE MTO files (security-wise delivery position), daily from 2012:
            traded qty, deliverable qty, delivery %. Published the evening of T.
  insider   SEBI PIT Reg 7 disclosures (promoters, directors, KMP, employees):
            /api/corporates-pit. Availability = NSE broadcast timestamp.
  sast      SEBI SAST Reg 29 substantial-acquisition disclosures: /api/corporate-sast-reg29.
  deals     Bulk and block deals: /api/historicalOR/bulk-block-short-deals. Published
            after the close on the deal date.
  MF flows  AMFI monthly flow reports are not machine-readable from a script (probed
            Dec 2026), so they are NOT integrated; recorded as a known gap.

Every record keeps the date it became PUBLIC ("avail_date"); the panel builder
places it on that session, never on the trade date, so a disclosure filed weeks
after the trade cannot leak backwards.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .http import get, get_nse_api

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ delivery
def mto_url(d: dt.date) -> str:
    return f"https://nsearchives.nseindia.com/archives/equities/mto/MTO_{d:%d%m%Y}.DAT"


def parse_mto(raw: bytes, d: dt.date) -> pd.DataFrame:
    rows = []
    for line in raw.decode("latin-1").splitlines():
        p = line.strip().split(",")
        if len(p) >= 7 and p[0] == "20":
            try:
                rows.append((p[2].strip(), p[3].strip(), float(p[4]), float(p[5]), float(p[6])))
            except ValueError:
                continue
    df = pd.DataFrame(rows, columns=["symbol", "series", "qty", "deliv_qty", "deliv_pct"])
    df.insert(0, "date", pd.Timestamp(d))
    return df


def fetch_delivery(raw_dir: Path, dates: list[dt.date]) -> dict:
    out = Path(raw_dir) / "deliv"
    stats = {"ok": 0, "missing": 0, "cached": 0}
    for d in dates:
        p = out / str(d.year) / f"{d:%Y%m%d}.parquet"
        if p.exists():
            stats["cached"] += 1
            continue
        raw = get(mto_url(d), retries=2)
        if not raw:
            stats["missing"] += 1
            continue
        df = parse_mto(raw, d)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        df.to_parquet(tmp, index=False)
        tmp.replace(p)
        stats["ok"] += 1
    return stats


# ------------------------------------------------------------------ NSE API disclosures
def _month_ranges(start: dt.date, end: dt.date):
    d = dt.date(start.year, start.month, 1)
    while d <= end:
        nxt = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        yield d, min(end, nxt - dt.timedelta(days=1))
        d = nxt


ENDPOINTS = {
    "insider": "https://www.nseindia.com/api/corporates-pit?index=equities&from_date={a}&to_date={b}",
    "sast": "https://www.nseindia.com/api/corporate-sast-reg29?index=equities&from_date={a}&to_date={b}",
    "bulk": "https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType=bulk_deals&from={a}&to={b}",
    "block": "https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType=block_deals&from={a}&to={b}",
}
STARTS = {"insider": dt.date(2015, 6, 1), "sast": dt.date(2015, 1, 1), "bulk": dt.date(2012, 1, 1),
          "block": dt.date(2012, 1, 1)}


def fetch_disclosures(raw_dir: Path, kinds=("insider", "sast", "bulk", "block"), end: dt.date | None = None,
                      refresh_recent_months: int = 2, delay: float = 0.8) -> dict:
    """One API call per month per kind, cached as parsed parquet. The most recent
    `refresh_recent_months` are always re-fetched (late disclosures arrive)."""
    end = end or dt.date.today()
    out = Path(raw_dir) / "disclosures"
    stats = {}
    for kind in kinds:
        (out / kind).mkdir(parents=True, exist_ok=True)
        ok = miss = cached = 0
        months = list(_month_ranges(STARTS[kind], end))
        recent = {m[0] for m in months[-refresh_recent_months:]}
        for a, b in months:
            p = out / kind / f"{a:%Y%m}.parquet"
            if p.exists() and a not in recent:
                cached += 1
                continue
            raw = get_nse_api(ENDPOINTS[kind].format(a=f"{a:%d-%m-%Y}", b=f"{b:%d-%m-%Y}"))
            time.sleep(delay)
            df = parse_disclosure(kind, raw) if raw else None
            if df is None:
                miss += 1
                continue
            tmp = p.with_suffix(".tmp")
            df.to_parquet(tmp, index=False)
            tmp.replace(p)
            ok += 1
        stats[kind] = {"ok": ok, "missing": miss, "cached": cached}
    return stats


def _num(x) -> float:
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return float("nan")


def parse_disclosure(kind: str, raw: bytes) -> pd.DataFrame | None:
    try:
        js = json.loads(raw)
    except Exception:
        return None  # NSE anti-bot HTML page
    data = js.get("data", js if isinstance(js, list) else [])
    rows = []
    for r in data:
        if kind == "insider":
            ts = pd.to_datetime(r.get("date"), format="%d-%b-%Y %H:%M", errors="coerce")
            rows.append({"symbol": str(r.get("symbol", "")).strip(), "avail_date": ts.normalize() if pd.notna(ts) else pd.NaT,
                         "avail_ts": ts, "trade_date": pd.to_datetime(r.get("acqfromDt"), format="%d-%b-%Y", errors="coerce"),
                         "category": str(r.get("personCategory", "")), "mode": str(r.get("acqMode", "")),
                         "txn": str(r.get("tdpTransactionType", "")), "qty": _num(r.get("secAcq")),
                         "value": _num(r.get("secVal")), "sec_type": str(r.get("secType", "")),
                         "pct_before": _num(r.get("befAcqSharesPer")), "pct_after": _num(r.get("afterAcqSharesPer"))})
        elif kind == "sast":
            ts = pd.to_datetime(r.get("timestamp") or r.get("date"), format="%d-%b-%Y %H:%M", errors="coerce")
            acq = _num(r.get("totAcqShare"))
            sale = _num(r.get("totSaleShare"))
            chg = (0.0 if np.isnan(acq) else acq) - (0.0 if np.isnan(sale) else sale)
            rows.append({"symbol": str(r.get("symbol", "")).strip(), "avail_date": ts.normalize() if pd.notna(ts) else pd.NaT,
                         "avail_ts": ts, "acquirer": str(r.get("acquirerName", "")),
                         "promoter": str(r.get("promoterType", "")).strip().upper() == "Y",
                         "txn": str(r.get("acqSaleType", "")), "mode": str(r.get("acquisitionMode", "")),
                         "pct_change": chg, "pct_after": _num(r.get("totAftShare"))})
        else:
            d = pd.to_datetime(r.get("BD_DT_DATE"), format="%d-%b-%Y", errors="coerce")
            rows.append({"symbol": str(r.get("BD_SYMBOL", "")).strip(), "avail_date": d, "avail_ts": d,
                         "client": str(r.get("BD_CLIENT_NAME", "")), "side": str(r.get("BD_BUY_SELL", "")).upper(),
                         "qty": _num(r.get("BD_QTY_TRD")), "price": _num(r.get("BD_TP_WATP")), "kind": kind})
    df = pd.DataFrame(rows)
    if len(df):
        df = df[df["symbol"].astype(bool) & df["avail_date"].notna()]
    return df


def load_disclosures(data_dir: Path, kind: str) -> pd.DataFrame:
    d = Path(data_dir) / "raw" / "disclosures" / kind
    files = sorted(d.glob("*.parquet"))
    if not files:
        return pd.DataFrame()
    df = pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
    return df.drop_duplicates()


def load_delivery_long(data_dir: Path) -> pd.DataFrame:
    files = sorted((Path(data_dir) / "raw" / "deliv").glob("*/*.parquet"))
    if not files:
        return pd.DataFrame()
    return pd.concat((pd.read_parquet(f) for f in files), ignore_index=True)
