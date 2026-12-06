"""Zerodha equity-delivery cost model (all rates from config, defaults verified Dec 2026).

Buy : STT + exchange txn + SEBI fee + stamp duty + 18% GST on (brokerage+exchange+SEBI)
Sell: STT + exchange txn + SEBI fee + 18% GST on (brokerage+exchange+SEBI+DP) + DP charge
      (DP charge is per scrip per sell day, regardless of quantity -- the killer for
       small positions).
ETFs: STT rates configurable separately (statutory STT on equity-ETF units differs).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CostModel:
    brokerage: float = 0.0
    stt_rate: float = 0.001
    stt_etf_buy_rate: float = 0.0
    stt_etf_sell_rate: float = 0.001
    exchange_rate: float = 0.0000307
    sebi_rate: float = 0.000001
    stamp_buy_rate: float = 0.00015
    gst_rate: float = 0.18
    dp_charge_per_scrip: float = 13.0
    slippage_bps: float = 10.0
    etf_slippage_bps: float = 5.0

    @staticmethod
    def from_cfg(c: dict) -> "CostModel":
        keys = CostModel.__dataclass_fields__.keys()
        return CostModel(**{k: float(c[k]) for k in keys if k in c})

    def slip(self, is_etf: bool) -> float:
        return (self.etf_slippage_bps if is_etf else self.slippage_bps) / 1e4

    def charges(self, side: str, value: float, is_etf: bool, first_sell_of_scrip_today: bool = True) -> float:
        """Statutory + broker charges in rupees for one fill of traded `value`."""
        if value <= 0:
            return 0.0
        exch = self.exchange_rate * value
        sebi = self.sebi_rate * value
        brk = self.brokerage
        if side == "BUY":
            stt = (self.stt_etf_buy_rate if is_etf else self.stt_rate) * value
            stamp = self.stamp_buy_rate * value
            gst = self.gst_rate * (brk + exch + sebi)
            return round(stt + exch + sebi + stamp + gst + brk, 2)
        stt = (self.stt_etf_sell_rate if is_etf else self.stt_rate) * value
        dp = self.dp_charge_per_scrip if first_sell_of_scrip_today else 0.0
        gst = self.gst_rate * (brk + exch + sebi + dp)
        return round(stt + exch + sebi + gst + brk + dp, 2)
