"""Corporate actions -> per (symbol, ex-date) adjustment events.

NSE bhavcopy PREVCLOSE is NOT adjusted (verified: RELIANCE bonus 1:1 on
2017-09-07 shows close 818.10 vs prevclose 1645.40). We therefore parse NSE's
corporate-actions history (www.nseindia.com/api/corporates-corporateActions) into:

  factor   price multiplier on the ex-date (bonus a:b -> b/(a+b); split old->new FV
           -> new/old; rights a:b at issue price I -> TERP/P_cum)
  dividend rupees per share going ex on that date (all dividend kinds summed)
  demerger True if a demerger/scheme goes ex: the opening gap is treated as value
           transferred to the shareholder (spun-off shares sold at the open)

Every event is known no later than its ex-date (they are announced weeks ahead),
so applying it on the ex-date is point-in-time correct.

A fallback detector (`infer_split_events`) catches unlisted splits/bonuses from
the price series itself: an overnight ratio within 2% of 1/2, 1/3, 1/4, 1/5, 1/10
or 2/3, beyond what any circuit band allows.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

_NUM = r"([\d]+(?:\.\d+)?)"
_RS = r"(?:rs|re|inr)\.?\s*"


def parse_subject(subject: str, face_value: float | None = None) -> dict:
    """Parse one NSE corporate-action subject line."""
    s = " ".join(subject.lower().replace("–", "-").split())
    ev = {"factor": 1.0, "dividend": 0.0, "demerger": False, "rights": None, "kinds": []}
    for seg in re.split(r"/(?!-)|\band\b(?=\s*(?:final|interim|special|dividend|bonus|face))", s):
        seg = seg.strip()
        if ("divid" in seg or re.search(r"\bdiv\b", seg)) and "unit" not in seg:
            m = (re.search(r"div\w*\s*(?:of)?\s*[-:]?\s*" + _RS + r"[-:]?\s*" + _NUM, seg)
                 or re.search(_RS + r"[-:]?\s*" + _NUM, seg))
            if m:
                ev["dividend"] += float(m.group(1))
                ev["kinds"].append("dividend")
        elif "divid" in seg and "unit" in seg:  # REIT/InvIT distributions: treat dividend part only
            m = re.search(r"divid\w*\s*[-:]?\s*" + _RS + _NUM, seg)
            if m:
                ev["dividend"] += float(m.group(1))
                ev["kinds"].append("dividend")
        if "bonus" in seg:
            m = re.search(r"bonus\s*[-:]?\s*(\d+)\s*:\s*(\d+)", seg)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a > 0 and b > 0:
                    ev["factor"] *= b / (a + b)
                    ev["kinds"].append("bonus")
        if ("split" in seg or "splt" in seg or "sub-div" in seg or "consolid" in seg):
            m = re.search(r"(?:from|frm)?\s*" + _RS + _NUM + r".*?to\s*" + _RS + _NUM, seg)
            if m:
                old, new = float(m.group(1)), float(m.group(2))
                if old > 0 and new > 0 and new != old:
                    ev["factor"] *= new / old  # split: < 1; consolidation (reverse split): > 1
                    ev["kinds"].append("split" if new < old else "consolidation")
        if seg.startswith("rights") or " rights " in f" {seg} ":
            m = re.search(r"rights\s*[-:]?\s*(\d+)\s*:\s*(\d+)\s*@\s*(?:a\s*)?premium\s*(?:of\s*)?" + _RS + r"?" + _NUM, seg)
            if m:
                ev["rights"] = (int(m.group(1)), int(m.group(2)), float(m.group(3)) + float(face_value or 0))
                ev["kinds"].append("rights")
        if "demerg" in seg:
            ev["demerger"] = True
            ev["kinds"].append("demerger")
    return ev


def load_events(data_dir: Path, symbol_map: dict[str, str] | None = None) -> pd.DataFrame:
    d = Path(data_dir) / "raw" / "extras" / "corpactions"
    rows = []
    for p in sorted(d.glob("*.json")):
        try:
            js = json.loads(p.read_text())
        except Exception:
            continue
        for r in js:
            if str(r.get("series", "EQ")).strip() not in ("EQ", "BE", "BZ", "-", ""):
                continue
            try:
                fv = float(r.get("faceVal") or 0)
            except ValueError:
                fv = 0.0
            ev = parse_subject(str(r.get("subject", "")), fv)
            if not ev["kinds"]:
                continue
            ex = pd.to_datetime(r.get("exDate"), format="%d-%b-%Y", errors="coerce")
            if pd.isna(ex):
                continue
            sym = str(r.get("symbol", "")).strip()
            if symbol_map:
                sym = symbol_map.get(sym, sym)
            rows.append({"symbol": sym, "exdate": ex, "factor": ev["factor"], "dividend": ev["dividend"],
                         "demerger": ev["demerger"],
                         "r_new": ev["rights"][0] if ev["rights"] else 0,
                         "r_old": ev["rights"][1] if ev["rights"] else 0,
                         "r_price": ev["rights"][2] if ev["rights"] else 0.0,
                         "kinds": ",".join(ev["kinds"]), "subject": str(r.get("subject", "")).strip()})
    if not rows:
        return pd.DataFrame(columns=["symbol", "exdate", "factor", "dividend", "demerger", "r_new",
                                     "r_old", "r_price", "kinds", "subject"])
    df = pd.DataFrame(rows).drop_duplicates(["symbol", "exdate", "subject"])
    # NSE sometimes lists the same dividend under two subjects; collapse per day
    agg = df.groupby(["symbol", "exdate"], as_index=False).agg(
        factor=("factor", "prod"), dividend=("dividend", lambda x: float(sum(set(round(v, 4) for v in x)))),
        demerger=("demerger", "any"),
        r_new=("r_new", "max"), r_old=("r_old", "max"), r_price=("r_price", "max"),
        kinds=("kinds", lambda x: ",".join(sorted(set(",".join(x).split(","))))),
        subject=("subject", " | ".join))
    return agg


# 2/3 (bonus 1:2) is deliberately absent: index-F&O stocks have no circuit limit and
# genuine one-day crashes of ~33% happen (ZEEL 2024-01-23, JETAIRWAYS 2019-04-18).
# "Adjusting" those away would hide real losses -- a survivorship-style bias.
KNOWN_RATIOS = np.array([1 / 2, 1 / 3, 1 / 4, 1 / 5, 1 / 10])


def infer_split_factor(ratio: float, tol: float = 0.015) -> float | None:
    """ratio = price/prevclose; returns the split factor if it sits within tol of a clean ratio."""
    if not np.isfinite(ratio) or ratio > 0.55:
        return None
    k = int(np.argmin(np.abs(KNOWN_RATIOS - ratio)))
    return float(KNOWN_RATIOS[k]) if abs(KNOWN_RATIOS[k] / ratio - 1) <= tol else None


def build_adjustments(dates: np.ndarray, symbols: np.ndarray, open_: np.ndarray, close: np.ndarray,
                      prevclose: np.ndarray, events: pd.DataFrame) -> dict[str, np.ndarray]:
    """Dense (days x symbols) arrays: factor, dividend, gap (demerger value per share),
    and a boolean 'inferred' mask for fallback-detected splits."""
    shape = close.shape
    factor = np.ones(shape)
    dividend = np.zeros(shape)
    gap = np.zeros(shape)
    sym_pos = {s: i for i, s in enumerate(symbols)}
    traded = ~np.isnan(close)
    if len(events):
        ev = events[events["symbol"].isin(sym_pos)]
        d64 = ev["exdate"].values.astype("datetime64[D]")
        di = np.searchsorted(dates, d64)  # first session >= ex-date
        for (sym, i0, f, dv, dm, rn, ro, rp) in zip(ev["symbol"], di, ev["factor"], ev["dividend"],
                                                    ev["demerger"], ev["r_new"], ev["r_old"], ev["r_price"]):
            j = sym_pos[sym]
            # apply on the symbol's first traded session on/after the ex-date (within 10 sessions)
            i = i0
            while i < shape[0] and i < i0 + 10 and not traded[i, j]:
                i += 1
            if i >= shape[0] or not traded[i, j]:
                continue
            pc = prevclose[i, j]
            if rn and ro and rp > 0 and pc > 0 and rp < pc:
                terp = (pc * ro + rp * rn) / (ro + rn)
                f = f * terp / pc
            factor[i, j] *= f
            dividend[i, j] += dv
            if dm and pc > 0 and np.isfinite(open_[i, j]):
                gap[i, j] += max(0.0, pc - open_[i, j] / factor[i, j])  # per pre-event share
    # fallback: unexplained split-like overnight drops
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = close / (prevclose * factor)
        oratio = open_ / (prevclose * factor)
    inferred = np.zeros(shape, dtype=bool)
    cand = np.argwhere((ratio < 0.55) & (factor == 1.0) & (gap == 0))
    for i, j in cand:
        f = infer_split_factor(oratio[i, j], 0.02)
        # both the open AND the close must sit on the same clean ratio
        if f is not None and infer_split_factor(ratio[i, j], 0.05) == f:
            factor[i, j] = f
            inferred[i, j] = True
    return {"factor": factor, "dividend": dividend, "gap": gap, "inferred": inferred}
