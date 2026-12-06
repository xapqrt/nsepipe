"""Point-in-time NSE/BSE XBRL parser & store (Reg 33 Financials + Reg 31 Shareholding).

Anti-cheating invariant:
  EVERY record is indexed strictly by `broadcast_date` (when NSE/BSE published the filing),
  NEVER by `period_end` (quarter end). Querying `asof(T)` guarantees zero lookahead bias.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class FundamentalRecord:
    symbol: str
    isin: str
    period_end: str          # e.g. "2026-09-30"
    broadcast_date: str      # e.g. "2026-11-04" (ONLY this date gates visibility!)
    revenue: float           # Rs Cr
    pat: float               # Profit After Tax, Rs Cr
    ocf: float               # Operating Cash Flow, Rs Cr (nan if quarterly without CF)
    net_worth: float         # Shareholders' equity, Rs Cr
    total_debt: float        # Rs Cr


@dataclass(frozen=True)
class ShareholdingRecord:
    symbol: str
    isin: str
    period_end: str
    broadcast_date: str
    promoter_pct: float
    promoter_pledged_pct: float  # % of promoter holding that is pledged
    fii_pct: float
    dii_pct: float


def _find_tag_float(root: ET.Element, local_names: tuple[str, ...]) -> float:
    targets = {n.lower() for n in local_names}
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag in targets and el.text:
            try:
                return float(el.text.strip().replace(",", ""))
            except ValueError:
                continue
    return float("nan")


def _find_tag_str(root: ET.Element, local_names: tuple[str, ...]) -> str:
    targets = {n.lower() for n in local_names}
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag in targets and el.text and el.text.strip():
            return el.text.strip()
    return ""


def parse_reg33_xbrl(xml_path: str | Path, broadcast_date: str, symbol: str = "", isin: str = "") -> FundamentalRecord:
    """Parse an NSE/BSE Regulation 33 quarterly/annual XBRL XML file into a PIT FundamentalRecord."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    sym = symbol or _find_tag_str(root, ("Symbol", "ScripCode", "NameOfTheCompany"))
    isin_val = isin or _find_tag_str(root, ("ISIN", "ISINNumber"))
    period_end = _find_tag_str(root, ("DateOfEndOfReportingPeriod", "PeriodEndDate")) or broadcast_date
    return FundamentalRecord(
        symbol=sym.upper(),
        isin=isin_val.upper(),
        period_end=period_end[:10],
        broadcast_date=str(pd.Timestamp(broadcast_date).date()),
        revenue=_find_tag_float(root, ("RevenueFromOperations", "TotalIncome", "IncomeFromOperations")),
        pat=_find_tag_float(root, ("ProfitLossForPeriod", "ProfitOrLossForPeriod", "NetProfitLossForThePeriod")),
        ocf=_find_tag_float(root, ("CashFlowsFromUsedInOperatingActivities", "NetCashFlowFromOperatingActivities")),
        net_worth=_find_tag_float(root, ("Equity", "TotalEquity", "NetWorth")),
        total_debt=_find_tag_float(root, ("Borrowings", "TotalBorrowings", "Debt")),
    )


def parse_reg31_xbrl(xml_path: str | Path, broadcast_date: str, symbol: str = "", isin: str = "") -> ShareholdingRecord:
    """Parse an NSE/BSE Regulation 31 shareholding pattern XBRL XML file into a PIT ShareholdingRecord."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    sym = symbol or _find_tag_str(root, ("Symbol", "ScripCode"))
    isin_val = isin or _find_tag_str(root, ("ISIN", "ISINNumber"))
    period_end = _find_tag_str(root, ("DateOfReport", "QuarterEnded")) or broadcast_date
    return ShareholdingRecord(
        symbol=sym.upper(),
        isin=isin_val.upper(),
        period_end=period_end[:10],
        broadcast_date=str(pd.Timestamp(broadcast_date).date()),
        promoter_pct=_find_tag_float(root, ("ShareholdingOfPromoterAndPromoterGroupPercentage", "PromoterHoldingPct")),
        promoter_pledged_pct=_find_tag_float(root, ("PercentageOfSharesPledgedOrEncumbered", "PromoterPledgedPct")),
        fii_pct=_find_tag_float(root, ("ForeignPortfolioInvestorsPercentage", "FIIHoldingPct")),
        dii_pct=_find_tag_float(root, ("DomesticInstitutionalInvestorsPercentage", "DIIHoldingPct")),
    )


class FundamentalPITStore:
    """Point-in-time query engine for quarterly financials (PEAD + Quality) and governance vetoes."""

    def __init__(
        self,
        financials: list[FundamentalRecord] | pd.DataFrame | None = None,
        shareholdings: list[ShareholdingRecord] | pd.DataFrame | None = None,
    ):
        if isinstance(financials, pd.DataFrame):
            self.fin = financials.copy()
        else:
            self.fin = pd.DataFrame([r.__dict__ for r in (financials or [])])
        if not self.fin.empty:
            self.fin["broadcast_date"] = pd.to_datetime(self.fin["broadcast_date"])
            self.fin = self.fin.sort_values(["symbol", "broadcast_date"]).reset_index(drop=True)

        if isinstance(shareholdings, pd.DataFrame):
            self.sh = shareholdings.copy()
        else:
            self.sh = pd.DataFrame([r.__dict__ for r in (shareholdings or [])])
        if not self.sh.empty:
            self.sh["broadcast_date"] = pd.to_datetime(self.sh["broadcast_date"])
            self.sh = self.sh.sort_values(["symbol", "broadcast_date"]).reset_index(drop=True)

    def snapshot(
        self,
        asof: str | pd.Timestamp,
        max_pledge_pct: float = 15.0,
        max_pledge_spike: float = 5.0,
    ) -> pd.DataFrame:
        """Compute strictly causal fundamental & governance features using ONLY filings with broadcast_date <= asof."""
        cut = pd.Timestamp(asof)
        rows: dict[str, dict[str, Any]] = {}

        if not self.fin.empty:
            f = self.fin[self.fin["broadcast_date"] <= cut]
            for sym, g in f.groupby("symbol"):
                g = g.sort_values("broadcast_date")
                cur = g.iloc[-1]
                # YoY comparison (approx 4 quarters back if available, else earliest prior)
                prev = g.iloc[-5] if len(g) >= 5 else (g.iloc[-2] if len(g) >= 2 else None)
                rev_yoy = (cur["revenue"] / prev["revenue"] - 1.0) if (prev is not None and prev["revenue"] > 0) else np.nan
                pat_yoy = (
                    (cur["pat"] - prev["pat"]) / abs(prev["pat"])
                    if (prev is not None and abs(prev["pat"]) > 1e-6)
                    else np.nan
                )
                roe = (cur["pat"] * 4.0 / cur["net_worth"]) if (np.isfinite(cur["net_worth"]) and cur["net_worth"] > 0) else np.nan
                d2e = (cur["total_debt"] / cur["net_worth"]) if (np.isfinite(cur["net_worth"]) and cur["net_worth"] > 0) else np.nan
                ocf_ok = True if not np.isfinite(cur["ocf"]) else bool(cur["ocf"] >= 0)
                rows[sym] = {
                    "rev_yoy": rev_yoy,
                    "pat_yoy": pat_yoy,
                    "roe": roe,
                    "debt_to_equity": d2e,
                    "ocf_positive": ocf_ok,
                }

        if not self.sh.empty:
            s = self.sh[self.sh["broadcast_date"] <= cut]
            for sym, g in s.groupby("symbol"):
                g = g.sort_values("broadcast_date")
                cur = g.iloc[-1]
                prev = g.iloc[-2] if len(g) >= 2 else None
                pledge = float(cur["promoter_pledged_pct"]) if np.isfinite(cur["promoter_pledged_pct"]) else 0.0
                prev_pledge = float(prev["promoter_pledged_pct"]) if (prev is not None and np.isfinite(prev["promoter_pledged_pct"])) else pledge
                pledge_spike = pledge - prev_pledge
                prom_chg = (float(cur["promoter_pct"]) - float(prev["promoter_pct"])) if prev is not None else 0.0
                fii_chg = (float(cur["fii_pct"]) - float(prev["fii_pct"])) if prev is not None else 0.0
                d = rows.setdefault(sym, {})
                d.update({
                    "promoter_pct": float(cur["promoter_pct"]),
                    "promoter_pledged_pct": pledge,
                    "pledge_spike": pledge_spike,
                    "promoter_chg": prom_chg,
                    "fii_chg": fii_chg,
                })

        if not rows:
            return pd.DataFrame()

        df = pd.DataFrame.from_dict(rows, orient="index")
        df.index.name = "symbol"
        pledge_col = df["promoter_pledged_pct"].fillna(0.0) if "promoter_pledged_pct" in df else 0.0
        spike_col = df["pledge_spike"].fillna(0.0) if "pledge_spike" in df else 0.0
        # Series of bools, never a bare Python bool: ~True == -2 (truthy) would veto every company.
        ocf_col = (df["ocf_positive"].astype("boolean").fillna(True).astype(bool) if "ocf_positive" in df
                   else pd.Series(True, index=df.index))
        df["governance_veto"] = (pledge_col >= max_pledge_pct) | (spike_col >= max_pledge_spike) | (~ocf_col)
        return df
