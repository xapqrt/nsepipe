"""Dynamic Multi-Factor Direct Index Fund Core+ & Dry Paper Engine.

Designed specifically for Rs 500/week on Zerodha Coin:
  * Rs 0 brokerage, Rs 0 DP charges, 100% fractional rupee deployment (zero idle cash drag)
  * Tax-free internal index rebalancing + inflow-only allocation (zero sells, zero STCG)
  * Strict point-in-time view (date <= asof) with byte-identical lookahead proofs
"""
from .allocator import FactorDecision, backtest_factor_core, decide_factor_week
from .mf_feed import FactorPanel, FactorPITView, FundSpec, load_factor_panel
from .paper import paper_backtest, paper_buy, paper_plan, paper_status

__all__ = [
    "FundSpec",
    "FactorPanel",
    "FactorPITView",
    "FactorDecision",
    "load_factor_panel",
    "decide_factor_week",
    "backtest_factor_core",
    "paper_plan",
    "paper_buy",
    "paper_status",
    "paper_backtest",
]
