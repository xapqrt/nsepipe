"""Official AMFI NAVAll.txt cross-checker & fallback (#17) + Official TRI / BSE holdout loaders (#8)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import requests

AMFI_NAVALL_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
DEFAULT_UA = "nsepipe-factor-core/1.0 (+https://github.com/xapqrt/stocklockedin)"


def parse_amfi_navall_text(text: str) -> dict[int, dict[str, Any]]:
    """Parse official AMFI semicolon-delimited NAVAll.txt into {scheme_code: {name, isin, nav, date}}."""
    out: dict[int, dict[str, Any]] = {}
    for line in text.splitlines():
        parts = line.strip().split(";")
        if len(parts) < 6:
            continue
        if not parts[0].isdigit():
            continue
        code = int(parts[0])
        try:
            nav = float(parts[4])
        except ValueError:
            continue
        out[code] = {
            "scheme_code": code,
            "isin_growth": parts[1].strip(),
            "isin_reinv": parts[2].strip(),
            "name": parts[3].strip(),
            "nav": nav,
            "date": parts[5].strip(),
        }
    return out


def fetch_amfi_navall(timeout: int = 25) -> dict[int, dict[str, Any]]:
    r = requests.get(AMFI_NAVALL_URL, headers={"User-Agent": DEFAULT_UA}, timeout=timeout)
    r.raise_for_status()
    return parse_amfi_navall_text(r.text)


def crosscheck_navs_with_amfi(
    mfapi_navs: dict[int, float],
    amfi_table: dict[int, dict[str, Any]],
    max_diff_pct: float = 0.005,
) -> dict[str, Any]:
    """Compare mfapi.in latest NAVs against official AMFI NAVAll.txt; flag >0.5% divergence."""
    checked, discrepancies, missing = [], [], []
    for code, nav_api in mfapi_navs.items():
        row = amfi_table.get(code)
        if not row:
            missing.append(code)
            continue
        nav_amfi = float(row["nav"])
        diff = abs(nav_api - nav_amfi) / nav_amfi if nav_amfi > 0 else 0.0
        item = {"scheme_code": code, "mfapi_nav": nav_api, "amfi_nav": nav_amfi, "diff_pct": round(diff * 100, 4)}
        checked.append(item)
        if diff > max_diff_pct:
            discrepancies.append(item)
    return {
        "ok": len(discrepancies) == 0,
        "checked": checked,
        "discrepancies": discrepancies,
        "missing_in_amfi": missing,
    }


def load_official_tri_csv(csv_path: str | Path) -> pd.Series:
    """Load official Nifty 50 TRI CSV (Date, Total Returns Index) into a clean sorted Series."""
    df = pd.read_csv(csv_path)
    cols = {c.strip().lower(): c for c in df.columns}
    dcol = cols.get("date")
    vcol = cols.get("total returns index") or cols.get("tri") or cols.get("close")
    if not dcol or not vcol:
        raise ValueError(f"Expected Date and TRI/Close columns in {csv_path}; got {list(df.columns)}")
    s = pd.Series(pd.to_numeric(df[vcol], errors="coerce").to_numpy(), index=pd.to_datetime(df[dcol]))
    return s.dropna().sort_index()
