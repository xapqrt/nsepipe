"""Tax-aware execution helpers (#9 & #10):
  * 365-day LTCG hold deferral (converts 20.8% STCG -> 0% under Rs 1.25L LTCG exemption)
  * Ex-date order resizing for pending Friday->Monday limit orders
  * March FY-end tax-loss harvesting candidate scanner
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any

from .tax import TaxBook, fy_of


def should_defer_for_ltcg(
    buy_date: dt.date,
    asof: dt.date,
    unrealized_gain: float,
    governance_veto: bool = False,
    defer_window_start_days: int = 300,
    ltcg_days: int = 366,
) -> tuple[bool, str]:
    """Defer non-urgent exits between days 300..365 when sitting on a gain."""
    if governance_veto or unrealized_gain <= 0:
        return False, "no deferral (red flag or loss)"
    held_days = (asof - buy_date).days
    if defer_window_start_days <= held_days < ltcg_days:
        days_left = ltcg_days - held_days
        return True, f"Held {held_days}d with gain ₹{unrealized_gain:,.0f}: defer exit {days_left}d to qualify for 0% LTCG exemption."
    return False, "outside LTCG deferral window"


def resize_order_for_ex_date(
    qty: int,
    ref_price: float,
    split_factor: float = 1.0,
    dividend_per_share: float = 0.0,
) -> tuple[int, float]:
    """Adjust a pending T->T+1 order if a split/bonus/dividend goes ex-date on T+1 open.
    split_factor: price factor f (e.g. 2:1 split => f = 0.5 -> qty doubles, ref_price halves)."""
    if qty == 0:
        return 0, ref_price
    f = split_factor if (split_factor and split_factor > 0) else 1.0
    adj_price = max(0.05, (ref_price - max(0.0, dividend_per_share)) * f)
    if qty > 0:
        adj_qty = max(1, int(math.floor(qty / f + 1e-9)))
    else:
        adj_qty = -max(1, int(math.floor(abs(qty) / f + 1e-9)))
    return adj_qty, round(adj_price, 2)


def march_tax_loss_harvest_candidates(
    tax_book: TaxBook,
    current_prices: dict[str, float],
    asof: dt.date,
    min_loss_inr: float = 500.0,
) -> list[dict[str, Any]]:
    """In March (FY end), scan open FIFO lots for unrealized ST losses that can offset realized gains."""
    if asof.month != 3:
        return []
    fy = fy_of(asof)
    items = tax_book.realised.get(fy, [])
    realised_gain = sum(g for _, g, _ in items if g > 0)
    if realised_gain <= 0:
        return []

    cands = []
    for sym, lots in tax_book.lots.items():
        px = current_prices.get(sym)
        if px is None or px <= 0:
            continue
        for qty, cost, buy_d in lots:
            if (asof - buy_d).days > 365:
                continue  # focus on flexible ST losses (can offset both ST and LT gains)
            unreal = qty * (px - cost)
            if unreal <= -min_loss_inr:
                cands.append({
                    "symbol": sym,
                    "qty": qty,
                    "buy_date": str(buy_d),
                    "cost": round(cost, 2),
                    "price": round(px, 2),
                    "unrealized_st_loss_inr": round(unreal, 2),
                    "fy_realised_gain_inr": round(realised_gain, 2),
                })
    return sorted(cands, key=lambda x: x["unrealized_st_loss_inr"])
