"""Shared types for the decision layer.

The strategy package may import only: nsepipe.pit, nsepipe.signals, this package,
numpy/pandas/stdlib. It is forbidden (import-linter + AST test) from importing
nsepipe.data, nsepipe.engine, nsepipe.labels, nsepipe.ledger, nsepipe.report.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PortfolioState:
    """Everything a strategy may know about the account at decision time T.
    Built by the engine (backtest) or from the ledger (live)."""
    week_no: int = 0
    core_cash: float = 0.0
    play_cash: float = 0.0
    holdings: dict[str, int] = field(default_factory=dict)      # symbol -> shares
    sleeve: dict[str, str] = field(default_factory=dict)        # symbol -> 'core' | 'play'
    entry_week: dict[str, int] = field(default_factory=dict)    # symbol -> week first bought
    play_targets: list[str] = field(default_factory=list)
    last_play_rebalance: int | None = None
    contributed: float = 0.0

    @property
    def cash(self) -> float:
        return self.core_cash + self.play_cash

    def qty(self, s: str) -> int:
        return int(self.holdings.get(s, 0))

    def copy(self) -> "PortfolioState":
        return PortfolioState(self.week_no, self.core_cash, self.play_cash, dict(self.holdings),
                              dict(self.sleeve), dict(self.entry_week), list(self.play_targets),
                              self.last_play_rebalance, self.contributed)

    def to_json(self) -> dict:
        return {k: getattr(self, k) for k in ("week_no", "core_cash", "play_cash", "holdings", "sleeve",
                                                "entry_week", "play_targets", "last_play_rebalance", "contributed")}

    @staticmethod
    def from_json(d: dict) -> "PortfolioState":
        return PortfolioState(**{k: d[k] for k in d if k in PortfolioState.__dataclass_fields__})


@dataclass
class Order:
    symbol: str
    qty: int                 # >0 buy, <0 sell
    sleeve: str              # 'core' | 'play'
    reason: str
    ref_price: float         # last close at T, used only for sizing/explanations

    @property
    def side(self) -> str:
        return "BUY" if self.qty > 0 else "SELL"


@dataclass
class Decision:
    asof: Any
    orders: list[Order]
    notes: dict[str, Any] = field(default_factory=dict)      # explanation payload for the report
    state_after_intent: PortfolioState | None = None          # targets/rebalance bookkeeping
