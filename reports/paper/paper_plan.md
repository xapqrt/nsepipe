# DRY PAPER RUN — Weekly Factor Core+ Plan (2026-12-13)

> **PAPER ONLY - NOT GATE-APPROVED. Factor Core+ is a forward experiment; the real weekly plan is reports/latest/recommendation.md. Needs >= 52 weeks of forward paper record beating the shadow Nifty 50 SIP (and the static blend) before it may be proposed for real money.**

**Mode:** DRY PAPER RUN · **Budget:** ₹500 · **Regime:** `risk_on_momentum` · **Tier:** Tier 1 (< ₹50k) · **DP Charges:** ₹0
**Circuit Breaker:** PASS · **Coin Cut-off:** Fund Zerodha Coin UPI within 239 min (before 1:45 PM IST) for today's NAV.

## Buy Order (for Fo / Zerodha Coin dry run)

| Fund Key | Scheme Name | ISIN | Amount ₹ | Ref NAV | Est. Units | Why |
|---|---|---|---:|---:|---:|---|
| `midcap` | Motilal Oswal Nifty Midcap 150 Index Fund Direct Growth | `INF247L01916` | ₹500 | ₹41.4602 | 12.0598 | Most underweight factor sleeve (current 0.0% vs dynamic target 25.0%, gap Rs +249; regime=risk_on_momentum) |

> Regime: risk_on_momentum. Dynamic target weights: momentum=25%, midcap=25%, lowvol=17%, gold=8%, gsec=25%. Inflow-only rebalance routes Rs 500 to midcap (Rs 0 DP charge, Rs 0 STCG, 100% deployed).

## Dynamic Factor Signals & Weights

| Fund | Role | NAV | 6m | 12m | Vol 6m | Mom VA | >200DMA | DD 52w | Current Wt | Target Wt |
|---|---|---:|---:|---:|---:|---:|:---:|---:|---:|---:|
| `momentum` | offensive | ₹16.52 | +0.5% | -4.0% | 14.7% | -0.09 | yes | 4.8% | 100.0% | **25.0%** |
| `midcap` | offensive | ₹41.46 | -0.5% | +4.6% | 11.8% | +0.13 | yes | 3.0% | 0.0% | **25.0%** |
| `lowvol` | defensive | ₹19.11 | +3.5% | +0.3% | 13.4% | +0.14 | yes | 0.4% | 0.0% | **16.7%** |
| `gold` | defensive | ₹50.29 | -9.9% | -19.8% | 18.6% | -0.71 | no | 24.6% | 0.0% | **8.3%** |
| `gsec` | defensive | ₹7065.89 | +2.5% | +5.4% | 0.2% | +20.62 | yes | 0.0% | 0.0% | **25.0%** |

## Next Step for Fo
Run `nsepipe paper buy` to record this dry paper fill (and the matched Nifty 50 shadow fill), then check `nsepipe paper status` after 1 week.
