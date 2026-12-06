"""Indian listed-equity capital-gains tax, FIFO lots, historical regimes by sale date.

  sale date < 2018-04-01            STCG 15%, LTCG 0%
  2018-04-01 .. 2024-07-22          STCG 15%, LTCG 10% above Rs 1,00,000 per FY
  >= 2024-07-23 (Budget 2024)       STCG 20%, LTCG 12.5% above Rs 1,25,000 per FY
  + 4% health & education cess. Long term = held more than 12 months.
Set-off: short-term losses offset short- then long-term gains; long-term losses offset
only long-term gains; unabsorbed losses carry forward (8 years, tracked without expiry
here: a simplification that can only understate tax).
Tax for a financial year is paid out of cash at the first decision after it ends.

Simplifications (stated in reports): bonus shares are treated like a split (cost
spread over all shares; Indian law gives bonus shares nil cost, so tax is slightly
UNDER-stated for sleeves that sell bonus shares); grandfathering of pre-Feb-2018 gains
is not modelled (ours were taxed at 0% then anyway); dividends are taxed at slab rate
and ignored (a student is usually below the taxable limit); surcharge ignored.
Strategies that never sell (core SIP) pay nothing until exit, which is the real
advantage of buy-and-hold and is why this matters for the gate.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict, deque


def regime(sale: dt.date) -> tuple[float, float, float]:
    """(stcg_rate, ltcg_rate, ltcg_exemption_per_fy)"""
    if sale < dt.date(2018, 4, 1):
        return 0.15, 0.0, 0.0
    if sale < dt.date(2024, 7, 23):
        return 0.15, 0.10, 100_000.0
    return 0.20, 0.125, 125_000.0


def fy_of(d: dt.date) -> int:
    """Financial year label = the calendar year in which it ENDS (FY2025 = Apr-2024..Mar-2025)."""
    return d.year + 1 if d.month >= 4 else d.year


class TaxBook:
    def __init__(self, cess: float = 0.04):
        self.cess = cess
        self.lots: dict[str, deque] = defaultdict(deque)   # symbol -> [qty, cost/share, buy date]
        self.realised: dict[int, list] = defaultdict(list)  # fy -> [(kind, gain, rate)]
        self.carry_st = 0.0
        self.carry_lt = 0.0
        self.paid: dict[int, float] = {}

    def buy(self, sym: str, qty: int, cost_per_share: float, d: dt.date) -> None:
        if qty > 0:
            self.lots[sym].append([float(qty), float(cost_per_share), d])

    def sell(self, sym: str, qty: float, proceeds_per_share: float, d: dt.date) -> float:
        """Consume FIFO lots; returns realised gain (for reporting)."""
        st_rate, lt_rate, _ = regime(d)
        q = float(qty)
        total = 0.0
        lots = self.lots[sym]
        while q > 1e-9 and lots:
            lot = lots[0]
            take = min(q, lot[0])
            gain = take * (proceeds_per_share - lot[1])
            long = (d - lot[2]).days > 365
            self.realised[fy_of(d)].append(("LT" if long else "ST", gain, lt_rate if long else st_rate))
            total += gain
            lot[0] -= take
            q -= take
            if lot[0] <= 1e-9:
                lots.popleft()
        return total

    def split(self, sym: str, factor: float) -> None:
        """Price factor f (bonus 1:1 -> 0.5): quantity / f, cost per share * f."""
        for lot in self.lots.get(sym, []):
            lot[0] /= factor
            lot[1] *= factor

    def settle(self, fy: int) -> float:
        """Tax due for a finished financial year (after Indian set-off and carry-forward rules).

        Rules enforced strictly:
          * ST loss (current + carried forward) offsets ST gain first, then LT gain;
            any remaining ST loss carries forward strictly as ST loss.
          * LT loss (current + carried forward) offsets ONLY LT gain; it NEVER converts
            into ST carry-forward loss.
        """
        if fy in self.paid:
            return 0.0
        items = self.realised.get(fy, [])
        st_g = sum(g for k, g, _ in items if k == "ST")
        lt_g = sum(g for k, g, _ in items if k == "LT")

        st_net = st_g + self.carry_st
        lt_net = lt_g + self.carry_lt
        self.carry_st = 0.0
        self.carry_lt = 0.0

        # 1. Separate positive gains from negative losses first.
        if st_net < 0:
            if lt_net > 0:
                offset = min(lt_net, -st_net)
                lt_net -= offset
                st_net += offset
            if st_net < 0:
                self.carry_st = st_net
                st_net = 0.0

        if lt_net < 0:
            self.carry_lt = lt_net
            lt_net = 0.0

        def avg_rate(kind: str) -> float:
            pos = [(g, r) for k, g, r in items if k == kind and g > 0]
            w = sum(g for g, _ in pos)
            return sum(g * r for g, r in pos) / w if w > 0 else 0.0

        last_sale = dt.date(fy, 3, 31)
        _, _, exempt = regime(last_sale if fy < 2025 else dt.date(2025, 3, 31))
        if fy >= 2025:
            exempt = 125_000.0
        tax = st_net * avg_rate("ST") + max(0.0, lt_net - exempt) * avg_rate("LT")
        tax *= 1 + self.cess
        self.paid[fy] = tax
        return tax
