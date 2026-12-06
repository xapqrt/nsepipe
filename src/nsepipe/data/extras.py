"""Secondary data feeds. Each one is optional: a failure is logged and recorded in
the run status, never fatal. Nothing here feeds the backtested allocation except
symbol changes (identity linking) -- the rest is context for the report and for
the operator, because none of them has point-in-time history we could test.

  mf_nav            mfapi.in NAV history of the core ETF (tracking-error check vs index)
  symbol_changes    NSE symbolchange.csv (renames, so a stock's history stays joined)
  holidays          NSE holiday master API -> exchange_calendars XBOM fallback
  fii_dii           NSE daily FII/DII cash-market flows (context only)
  corporate_actions NSE corporate actions API (upcoming ex-dates for held names)
  adrs              INFY/WIT/HDB/IBN overnight moves via yfinance (pre-open context)
  yf_crosscheck     compare last bhavcopy closes to Yahoo .NS closes (data sanity)
"""
from __future__ import annotations

import datetime as dt
import io
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from .http import get, get_nse_api

log = logging.getLogger(__name__)


def _out(data_dir: Path) -> Path:
    p = Path(data_dir) / "raw" / "extras"
    p.mkdir(parents=True, exist_ok=True)
    return p


def fetch_symbol_changes(data_dir: Path) -> dict:
    raw = get("https://nsearchives.nseindia.com/content/equities/symbolchange.csv")
    if not raw:
        return {"ok": False}
    (_out(data_dir) / "symbolchange.csv").write_bytes(raw)
    return {"ok": True, "rows": raw.count(b"\n")}


def fetch_equity_list(data_dir: Path) -> dict:
    ok = {}
    for name, url in {"EQUITY_L.csv": "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
                      "eq_etfseclist.csv": "https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv",
                      "ind_nifty50list.csv": "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv",
                      "ind_nifty100list.csv": "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv"}.items():
        raw = get(url)
        if raw:
            (_out(data_dir) / name).write_bytes(raw)
        ok[name] = bool(raw)
    return {"ok": all(ok.values()), **ok}


def fetch_mf_nav(data_dir: Path, scheme_code: int) -> dict:
    raw = get(f"https://api.mfapi.in/mf/{scheme_code}")
    if not raw:
        return {"ok": False}
    js = json.loads(raw)
    df = pd.DataFrame(js.get("data", []))
    if df.empty:
        return {"ok": False}
    df["date"] = pd.to_datetime(df["date"], format="%d-%m-%Y")
    df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
    df = df.sort_values("date")
    df.to_parquet(_out(data_dir) / f"mf_{scheme_code}.parquet", index=False)
    return {"ok": True, "rows": len(df), "name": js.get("meta", {}).get("scheme_name"),
            "first": str(df["date"].min().date()), "last": str(df["date"].max().date())}


def fetch_holidays(data_dir: Path) -> dict:
    raw = get_nse_api("https://www.nseindia.com/api/holiday-master?type=trading")
    if raw:
        try:
            js = json.loads(raw)
            rows = js.get("CM") or js.get("CBM") or []
            days = sorted({str(pd.to_datetime(r["tradingDate"], format="%d-%b-%Y").date()) for r in rows})
            (_out(data_dir) / "holidays_nse.json").write_text(json.dumps(days))
            return {"ok": True, "source": "nse", "n": len(days)}
        except Exception as e:  # format drift
            log.warning("holiday parse failed: %s", e)
    return {"ok": False, "source": "exchange_calendars fallback"}


def fetch_fii_dii(data_dir: Path) -> dict:
    raw = get_nse_api("https://www.nseindia.com/api/fiidiiTradeReact")
    if not raw:
        return {"ok": False}
    try:
        rows = json.loads(raw)
        df = pd.DataFrame(rows)
        p = _out(data_dir) / "fii_dii.csv"
        old = pd.read_csv(p) if p.exists() else pd.DataFrame()
        allr = pd.concat([old, df.astype(str)], ignore_index=True).drop_duplicates()
        allr.to_csv(p, index=False)  # accumulate our own history day by day
        return {"ok": True, "rows": len(df)}
    except Exception as e:
        log.warning("fii/dii parse failed: %s", e)
        return {"ok": False}


def fetch_corporate_actions(data_dir: Path) -> dict:
    today = dt.date.today()
    url = ("https://www.nseindia.com/api/corporates-corporateActions?index=equities"
           f"&from_date={today:%d-%m-%Y}&to_date={today + dt.timedelta(45):%d-%m-%Y}")
    raw = get_nse_api(url)
    if not raw:
        return {"ok": False}
    try:
        df = pd.DataFrame(json.loads(raw))
        df.to_csv(_out(data_dir) / "corporate_actions_upcoming.csv", index=False)
        return {"ok": True, "rows": len(df)}
    except Exception as e:
        log.warning("corporate actions parse failed: %s", e)
        return {"ok": False}


ADRS = {"INFY": "INFY", "WIT": "WIPRO", "HDB": "HDFCBANK", "IBN": "ICICIBANK"}


def fetch_adrs(data_dir: Path) -> dict:
    try:
        import yfinance as yf  # type: ignore
        df = yf.download(list(ADRS), period="10d", interval="1d", progress=False, auto_adjust=True)
        if df is None or df.empty:
            return {"ok": False}
        close = df["Close"].dropna(how="all")
        chg = close.pct_change().iloc[-1].to_dict()
        out = {k: {"nse_symbol": ADRS[k], "last_change": float(v)} for k, v in chg.items() if np.isfinite(v)}
        (_out(data_dir) / "adrs.json").write_text(json.dumps({"asof": str(close.index[-1].date()), "adrs": out}))
        return {"ok": bool(out), "n": len(out)}
    except Exception as e:
        log.warning("ADR fetch failed: %s", e)
        return {"ok": False}


def yf_crosscheck(data_dir: Path, symbols: list[str], last_closes: dict[str, float]) -> dict:
    """Second-source sanity check: Yahoo .NS close vs bhavcopy close on the same day."""
    try:
        import yfinance as yf  # type: ignore
        tick = [f"{s}.NS" for s in symbols]
        df = yf.download(tick, period="5d", interval="1d", progress=False, auto_adjust=False)
        if df is None or df.empty:
            return {"ok": False}
        close = df["Close"].ffill().iloc[-1]
        diffs = {}
        for s in symbols:
            y = float(close.get(f"{s}.NS", np.nan))
            b = last_closes.get(s)
            if b and np.isfinite(y):
                diffs[s] = y / b - 1
        bad = {s: d for s, d in diffs.items() if abs(d) > 0.02}
        (_out(data_dir) / "yf_crosscheck.json").write_text(json.dumps({"diffs": diffs, "bad": bad}))
        return {"ok": True, "checked": len(diffs), "mismatches": len(bad)}
    except Exception as e:
        log.warning("yfinance cross-check failed: %s", e)
        return {"ok": False}


def load_json(data_dir: Path, name: str):
    p = _out(data_dir) / name
    return json.loads(p.read_text()) if p.exists() else None
