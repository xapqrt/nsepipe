"""NSE end-of-day files: equity bhavcopy + all-index closes.

Equity bhavcopy (the exchange's official daily record of *every* traded security):
  * old format  (<= 2024-07-05): nsearchives.nseindia.com/content/historical/EQUITIES/YYYY/MON/cmDDMONYYYYbhav.csv.zip
  * UDiFF format(>= 2024-07-08): nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip
Both are normalised to one schema. Because the files contain every security that
traded that day -- including ones later delisted, merged or suspended -- a
universe assembled from them is free of survivorship bias by construction.

PREVCLOSE is the RAW previous close in both formats (verified: no adjustment on
ex-dates), so split/bonus/rights/dividend adjustment comes from NSE's corporate-
action history (data/corpactions.py).

Index file: nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv
(Nifty 50, Nifty 500, India VIX, ... with P/E, P/B, dividend yield), from 2013.
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

from .http import FetchError, get

log = logging.getLogger(__name__)

UDIFF_START = dt.date(2024, 7, 8)
KEEP_SERIES = {"EQ", "BE", "BZ", "SM", "ST"}  # SM/ST = SME; filtered later by config
SCHEMA = ["date", "symbol", "series", "isin", "open", "high", "low", "close",
          "prevclose", "volume", "value", "trades"]

_MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def bhav_urls(d: dt.date) -> list[str]:
    old = (f"https://nsearchives.nseindia.com/content/historical/EQUITIES/{d.year}/"
           f"{_MON[d.month - 1]}/cm{d.day:02d}{_MON[d.month - 1]}{d.year}bhav.csv.zip")
    new = (f"https://nsearchives.nseindia.com/content/cm/"
           f"BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip")
    return [old, new] if d < UDIFF_START else [new, old]


def index_url(d: dt.date) -> list[str]:
    return [f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{d:%d%m%Y}.csv",
            f"https://archives.nseindia.com/content/indices/ind_close_all_{d:%d%m%Y}.csv"]


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.strip().replace({"-": None, "": None}), errors="coerce")


def parse_bhav(raw: bytes, d: dt.date) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = z.namelist()[0]
        df = pd.read_csv(z.open(name), dtype=str)
    df.columns = [c.strip() for c in df.columns]
    if "TckrSymb" in df.columns:  # UDiFF
        df = df[df["FinInstrmTp"].str.strip() == "STK"] if "FinInstrmTp" in df else df
        out = pd.DataFrame({
            "symbol": df["TckrSymb"], "series": df["SctySrs"], "isin": df["ISIN"],
            "open": df["OpnPric"], "high": df["HghPric"], "low": df["LwPric"],
            "close": df["ClsPric"], "prevclose": df["PrvsClsgPric"],
            "volume": df["TtlTradgVol"], "value": df["TtlTrfVal"], "trades": df["TtlNbOfTxsExctd"],
        })
    else:
        out = pd.DataFrame({
            "symbol": df["SYMBOL"], "series": df["SERIES"], "isin": df.get("ISIN"),
            "open": df["OPEN"], "high": df["HIGH"], "low": df["LOW"], "close": df["CLOSE"],
            "prevclose": df["PREVCLOSE"], "volume": df["TOTTRDQTY"], "value": df["TOTTRDVAL"],
            "trades": df.get("TOTALTRADES"),
        })
    for c in ("symbol", "series", "isin"):
        out[c] = out[c].astype(str).str.strip()
    out = out[out["series"].isin(KEEP_SERIES)].copy()
    for c in ("open", "high", "low", "close", "prevclose", "volume", "value", "trades"):
        out[c] = _num(out[c])
    out.insert(0, "date", pd.Timestamp(d))
    out = out.dropna(subset=["close", "prevclose"])
    out = out[(out["close"] > 0) & (out["prevclose"] > 0)]
    return out[SCHEMA].reset_index(drop=True)


def parse_index(raw: bytes, d: dt.date) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), dtype=str)
    df.columns = [c.strip() for c in df.columns]
    out = pd.DataFrame({
        "date": pd.Timestamp(d),
        "index": df["Index Name"].str.strip(),
        "open": _num(df["Open Index Value"]), "high": _num(df["High Index Value"]),
        "low": _num(df["Low Index Value"]), "close": _num(df["Closing Index Value"]),
        "pe": _num(df.get("P/E", pd.Series(dtype=str))), "pb": _num(df.get("P/B", pd.Series(dtype=str))),
        "divy": _num(df.get("Div Yield", pd.Series(dtype=str))),
    })
    # Old files call Nifty 50 "CNX Nifty"/"S&P CNX Nifty"; normalise names we use.
    rename = {"CNX Nifty": "Nifty 50", "S&P CNX Nifty": "Nifty 50", "CNX Nifty Junior": "Nifty Next 50",
              "CNX 500": "Nifty 500", "S&P CNX 500": "Nifty 500", "CNX 100": "Nifty 100",
              "CNX Midcap": "Nifty Midcap 100", "NIFTY MIDCAP 100": "Nifty Midcap 100"}
    out["index"] = out["index"].replace(rename)
    out = out.dropna(subset=["close"]).drop_duplicates(subset=["index"])
    return out.reset_index(drop=True)


class EodFetcher:
    """Resumable day-by-day downloader. One small parquet per trading day;
    confirmed non-trading days are remembered in `nontrading.txt`."""

    def __init__(self, raw_dir: Path, workers: int = 4):
        self.raw = Path(raw_dir)
        self.workers = workers
        (self.raw / "bhav").mkdir(parents=True, exist_ok=True)
        (self.raw / "index").mkdir(parents=True, exist_ok=True)
        self._nt_path = self.raw / "nontrading.txt"
        self.nontrading: set[str] = set(self._nt_path.read_text().split()) if self._nt_path.exists() else set()

    def _path(self, kind: str, d: dt.date) -> Path:
        return self.raw / kind / str(d.year) / f"{d:%Y%m%d}.parquet"

    def _one(self, d: dt.date, kinds: tuple[str, ...]) -> tuple[dt.date, str]:
        status = []
        for kind in kinds:
            p = self._path(kind, d)
            if p.exists():
                status.append(f"{kind}:cached")
                continue
            urls = bhav_urls(d) if kind == "bhav" else index_url(d)
            raw = None
            for u in urls:
                raw = get(u)
                if raw:
                    break
            if raw is None:
                status.append(f"{kind}:missing")
                continue
            df = parse_bhav(raw, d) if kind == "bhav" else parse_index(raw, d)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            df.to_parquet(tmp, index=False)
            tmp.replace(p)  # atomic: a killed VM never leaves half files
            status.append(f"{kind}:ok")
        return d, ",".join(status)

    def run(self, start: dt.date, end: dt.date, kinds: tuple[str, ...] = ("bhav", "index"),
            calendar_hint: set[dt.date] | None = None, progress_every: int = 100) -> dict:
        days = [start + dt.timedelta(n) for n in range((end - start).days + 1)]
        days = [d for d in days if d.weekday() < 5 and f"{d:%Y%m%d}" not in self.nontrading]
        if calendar_hint is not None:
            days = [d for d in days if d in calendar_hint or d > max(calendar_hint, default=d)]
        todo = [d for d in days if not all(self._path(k, d).exists() for k in kinds)]
        log.info("EOD fetch: %d candidate days, %d to download", len(days), len(todo))
        stats = {"ok": 0, "missing": 0, "cached": 0, "errors": 0}
        today = dt.date.today()
        with ThreadPoolExecutor(max_workers=self.workers) as ex:
            futs = {ex.submit(self._one, d, kinds): d for d in todo}
            for i, f in enumerate(as_completed(futs), 1):
                d = futs[f]
                try:
                    _, st = f.result()
                except FetchError as e:
                    stats["errors"] += 1
                    log.warning("fetch error %s: %s", d, e)
                    continue
                if "bhav:missing" in st and (today - d).days > 4:
                    self.nontrading.add(f"{d:%Y%m%d}")  # weekday with no bhavcopy = holiday
                for part in st.split(","):
                    stats[part.split(":")[1]] = stats.get(part.split(":")[1], 0) + 1
                if i % progress_every == 0:
                    log.info("  %d/%d days (%s)", i, len(todo), d)
                    self._save_nt()
        self._save_nt()
        return stats

    def run_dates(self, dates: list[dt.date], kinds: tuple[str, ...] = ("bhav", "index")) -> dict:
        """Fetch specific dates regardless of weekday (Saturday budget/special sessions).
        Dates still missing afterwards are recorded as confirmed non-trading."""
        stats = {"ok": 0, "missing": 0, "cached": 0, "errors": 0, "confirmed_absent": []}
        for d in dates:
            try:
                _, st = self._one(d, kinds)
            except FetchError as e:
                stats["errors"] += 1
                log.warning("fetch error %s: %s", d, e)
                continue
            for part in st.split(","):
                k = part.split(":")[1]
                stats[k] = stats.get(k, 0) + 1
            if "bhav:missing" in st:
                self.nontrading.add(f"{d:%Y%m%d}")
                stats["confirmed_absent"].append(str(d))
        self._save_nt()
        return stats

    def _save_nt(self) -> None:
        self._nt_path.write_text("\n".join(sorted(self.nontrading)))
