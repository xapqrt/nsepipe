"""NSE trading calendar.

History: the days NSE actually published a bhavcopy (ground truth).
Future:  NSE holiday-master list when reachable, else exchange_calendars' XBOM
         (BSE and NSE share the same trading holidays).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)


def nse_holidays(data_dir: Path) -> set[dt.date]:
    p = Path(data_dir) / "raw" / "extras" / "holidays_nse.json"
    if p.exists():
        return {dt.date.fromisoformat(d) for d in json.loads(p.read_text())}
    return set()


def future_sessions(data_dir: Path, start: dt.date, n_days: int = 30) -> list[dt.date]:
    end = start + dt.timedelta(days=n_days)
    hol = nse_holidays(data_dir)
    days = [start + dt.timedelta(i) for i in range((end - start).days + 1)]
    if hol:
        return [d for d in days if d.weekday() < 5 and d not in hol]
    try:
        import exchange_calendars as xc  # type: ignore
        cal = xc.get_calendar("XBOM")
        s = cal.sessions_in_range(pd.Timestamp(start), pd.Timestamp(min(end, cal.last_session.date())))
        return [x.date() for x in s]
    except Exception as e:  # pragma: no cover
        log.warning("calendar fallback to weekdays: %s", e)
        return [d for d in days if d.weekday() < 5]


def is_trading_day(data_dir: Path, d: dt.date) -> bool:
    return d in set(future_sessions(data_dir, d, 0))


def next_session(data_dir: Path, after: dt.date) -> dt.date:
    s = [d for d in future_sessions(data_dir, after + dt.timedelta(1), 14)]
    return s[0] if s else after + dt.timedelta(1)


def confirmed_absent(data_dir: Path) -> set[dt.date]:
    p = Path(data_dir) / "raw" / "nontrading.txt"
    if not p.exists():
        return set()
    return {dt.datetime.strptime(x, "%Y%m%d").date() for x in p.read_text().split()}


def missing_sessions(data_dir: Path, observed: list[dt.date], ignore_confirmed: bool = True) -> list[dt.date]:
    """Expected sessions (XBOM) that have no bhavcopy on disk -> gap-repair targets.
    Sessions already retried and confirmed absent at NSE are excluded by default."""
    if not observed:
        return []
    try:
        import exchange_calendars as xc  # type: ignore
        cal = xc.get_calendar("XBOM")
        lo = max(observed[0], cal.first_session.date())
        hi = min(observed[-1], cal.last_session.date())
        exp = {x.date() for x in cal.sessions_in_range(pd.Timestamp(lo), pd.Timestamp(hi))}
        miss = exp - set(observed)
        if ignore_confirmed:
            miss -= confirmed_absent(data_dir)
        return sorted(miss)
    except Exception:
        return []
