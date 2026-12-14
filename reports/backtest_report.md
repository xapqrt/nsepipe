# Backtest gate report (v2: nested walk-forward chooser)

Generated 2026-12-07T04:57:47 on NSE data through 2026-12-04. 117 simulations in lockstep (every registered candidate, every ±20% parameter neighbour, rebalance phases, the chooser, robustness). All numbers after Zerodha charges, slippage, limit orders, whole shares, dividends, corporate actions and **capital-gains tax** (FIFO, historical regimes).

## Verdict: gate PASS · proposed core `core_sip`, play `DISABLED` · enacted core `core_sip`, play `DISABLED`

- Enactment: proposal equals the enacted selection
- Pre-registration: intact (16 hypotheses; retro-registered: core_sip, core_value_tilt, core_drawdown_tilt, mom_vol_adj, mom_trend, low_vol, reversal_4w, factor_core_dynamic_v1, factor_core_static_v1)
- core_sip tracks the index: OOS XIRR 12.36% vs Nifty 50 TRI 12.62% (tolerance 0.50%) → yes
- Firewall + chooser proof suite: 29 passed, 1 skipped in 46.01s

## The walk-forward chooser

Each January from 2016 the chooser picks core and play using only data up to that day: trailing excess over core_sip > 0, Deflated Sharpe ≥ 0.8, and flat under ±20% parameter wiggles. Otherwise it keeps the base.

| Selection date | Core | Play | Why (core / play) |
|---|---|---|---|
| 2016-01-01 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2017-01-06 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2018-01-05 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2019-01-04 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2020-01-03 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2021-01-01 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2022-01-07 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2023-01-06 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2024-01-05 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2025-01-03 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| 2026-01-02 | core_sip | – | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |
| **now** | **core_sip** | **–** | no candidate survived (excess > 0, DSR, flatness) -> base / no candidate survived (excess > 0, DSR, flatness) -> base |

**Chooser out-of-sample (2016-01-01 → 2026-12-04):** XIRR 12.41% vs core_sip 12.41% (excess 0.00%); DSR of weekly excess –; stationary-bootstrap p = 1.000, 90% CI of mean weekly excess 0.0000% … 0.0000%.

**Hansen SPA** (H0: nothing tested beats core_sip) over 111 weekly series: p = 0.796 (consistent), 0.661 (lower), 0.880 (upper).

Adoption checks: chooser_ever_deviated_from_base = ✗, outer_excess_xirr_positive = ✗, outer_dsr_ok = ✗, bootstrap_p_ok = ✗, spa_ok = ✗, forward_record_52w_ok = ✗ → chooser **NOT adopted**.

## Flatness (full sample, ±20% one-at-a-time)

| Family | Candidate | Ann. excess vs core_sip | DSR | Flat? | Eligible? | Reason |
|---|---|---|---|---|---|---|
| core | core_value_tilt | -0.83% | 0.00 | no | no | trailing excess over base is not positive |
| core | core_drawdown_tilt | -0.49% | 0.00 | no | no | trailing excess over base is not positive |
| core | core_rsi_tilt | -0.34% | 0.00 | no | no | trailing excess over base is not positive |
| play | mom_vol_adj | 0.40% | 0.00 | yes | no | Deflated Sharpe 0.00 < 0.80 |
| play | mom_trend | 0.19% | 0.00 | yes | no | Deflated Sharpe 0.00 < 0.80 |
| play | low_vol | -0.22% | 0.00 | no | no | trailing excess over base is not positive |
| play | reversal_4w | -2.84% | 0.00 | no | no | trailing excess over base is not positive |
| play | mom_rsi_entry | 0.13% | 0.00 | no | no | Deflated Sharpe 0.00 < 0.80 |
| play | rsi_pullback | -2.36% | 0.00 | no | no | trailing excess over base is not positive |
| play | mom_delivery | 0.31% | 0.00 | no | no | Deflated Sharpe 0.00 < 0.80 |
| play | insider_buy | -0.29% | 0.00 | no | no | trailing excess over base is not positive |

## Forward shadow record (the only genuinely unseen data)

| Candidate | Registered | Weeks since | Ann. excess vs core_sip |
|---|---|---|---|
| core_value_tilt | 2026-12-06 | 0 | – |
| core_drawdown_tilt | 2026-12-06 | 0 | – |
| core_rsi_tilt | 2026-12-06 | 0 | – |
| mom_vol_adj | 2026-12-06 | 0 | – |
| mom_trend | 2026-12-06 | 0 | – |
| low_vol | 2026-12-06 | 0 | – |
| reversal_4w | 2026-12-06 | 0 | – |
| mom_rsi_entry | 2026-12-06 | 0 | – |
| rsi_pullback | 2026-12-06 | 0 | – |
| mom_delivery | 2026-12-06 | 0 | – |
| insider_buy | 2026-12-06 | 0 | – |

A play pick needs ≥ 52 forward weeks with positive excess before it can be adopted.

## Transparency tables (v1 single split: select on 2013–19, check 2020+)

### In-sample 2013–2019

| Strategy | XIRR | TWR CAGR | Max DD | Sharpe | Vol | Hit rate vs TRI | Final value | Contributed |
|---|---|---|---|---|---|---|---|---|
| **Nifty 50 TRI (same flows, frictionless, untaxed)** | 12.02% | 12.03% | 21.43% | 0.90 | 13.67% | – | ₹278,658 | ₹182,500 |
| Nifty 50 price index (same flows) | 10.64% | 10.61% | 22.52% | 0.80 | 13.66% | – | ₹265,430 | ₹182,500 |
| UTI Nifty 50 index fund NAV (same flows) | 11.75% | 11.55% | 21.72% | 0.86 | 13.68% | – | ₹276,021 | ₹182,500 |
| core_sip+none | 11.67% | 11.45% | 21.49% | 0.89 | 13.13% | – | ₹275,292 | ₹182,500 |
| core_value_tilt+none | 10.60% | 10.23% | 18.47% | 0.88 | 11.76% | – | ₹265,063 | ₹182,500 |
| core_drawdown_tilt+none | 11.01% | 10.92% | 18.91% | 0.91 | 12.17% | – | ₹268,929 | ₹182,500 |
| core_rsi_tilt+none | 11.32% | 11.18% | 21.53% | 0.89 | 12.85% | – | ₹271,881 | ₹182,500 |
| core_sip+mom_vol_adj | 10.87% | 12.11% | 18.53% | 0.94 | 13.05% | – | ₹267,626 | ₹182,500 |
| core_sip+mom_trend | 10.67% | 11.63% | 18.88% | 0.91 | 12.93% | – | ₹265,727 | ₹182,500 |
| core_sip+low_vol | 12.22% | 12.60% | 19.74% | 1.02 | 12.36% | – | ₹280,706 | ₹182,500 |
| core_sip+reversal_4w | 8.52% | 6.71% | 23.21% | 0.56 | 13.01% | – | ₹246,296 | ₹182,500 |
| core_sip+mom_rsi_entry | 10.58% | 12.09% | 18.85% | 0.93 | 13.16% | – | ₹264,835 | ₹182,500 |
| core_sip+rsi_pullback | 8.68% | 7.76% | 23.03% | 0.63 | 13.11% | – | ₹247,657 | ₹182,500 |
| core_sip+mom_delivery | 9.56% | 9.84% | 24.84% | 0.76 | 13.45% | – | ₹255,476 | ₹182,500 |
| core_sip+insider_buy | 10.71% | 10.39% | 19.08% | 0.86 | 12.39% | – | ₹266,051 | ₹182,500 |
| chooser_v1 (walk-forward) | 11.67% | 11.45% | 21.49% | 0.89 | 13.13% | – | ₹275,292 | ₹182,500 |

### Out-of-sample 2020–today

| Strategy | XIRR | TWR CAGR | Max DD | Sharpe | Vol | Hit rate vs TRI | Final value | Contributed |
|---|---|---|---|---|---|---|---|---|
| **Nifty 50 TRI (same flows, frictionless, untaxed)** | 12.62% | 12.80% | 38.28% | 0.79 | 17.05% | – | ₹915,931 | ₹459,993 |
| Nifty 50 price index (same flows) | 11.18% | 11.38% | 38.44% | 0.71 | 17.04% | – | ₹820,563 | ₹446,737 |
| UTI Nifty 50 index fund NAV (same flows) | 12.21% | 12.39% | 38.42% | 0.77 | 17.05% | – | ₹890,256 | ₹457,340 |
| core_sip+none | 12.36% | 12.53% | 36.28% | 0.80 | 16.25% | 49% | ₹896,507 | ₹456,867 |
| core_value_tilt+none | 12.04% | 12.20% | 34.56% | 0.81 | 15.68% | 48% | ₹858,776 | ₹446,590 |
| core_drawdown_tilt+none | 12.04% | 12.21% | 34.59% | 0.81 | 15.66% | 49% | ₹867,265 | ₹450,464 |
| core_rsi_tilt+none | 12.01% | 12.18% | 34.61% | 0.81 | 15.66% | 48% | ₹872,489 | ₹453,423 |
| core_sip+mom_vol_adj | 13.63% | 13.87% | 37.29% | 0.84 | 17.19% | 51% | ₹940,244 | ₹449,033 |
| core_sip+mom_trend | 13.62% | 13.80% | 37.19% | 0.84 | 17.09% | 50% | ₹934,948 | ₹447,135 |
| core_sip+low_vol | 11.68% | 11.87% | 33.93% | 0.80 | 15.48% | 46% | ₹876,130 | ₹462,282 |
| core_sip+reversal_4w | 10.97% | 11.12% | 36.26% | 0.74 | 15.95% | 47% | ₹772,268 | ₹427,594 |
| core_sip+mom_rsi_entry | 11.51% | 11.84% | 37.27% | 0.73 | 17.23% | 47% | ₹834,346 | ₹446,254 |
| core_sip+rsi_pullback | 11.02% | 11.14% | 35.02% | 0.75 | 15.64% | 48% | ₹777,210 | ₹429,144 |
| core_sip+mom_delivery | 13.17% | 13.52% | 35.63% | 0.83 | 16.92% | 52% | ₹888,612 | ₹436,798 |
| core_sip+insider_buy | 11.11% | 11.49% | 33.99% | 0.75 | 16.12% | 47% | ₹818,950 | ₹447,511 |
| chooser_v1 (walk-forward) | 12.36% | 12.53% | 36.28% | 0.80 | 16.25% | 49% | ₹896,507 | ₹456,867 |

### Full period

| Strategy | XIRR | TWR CAGR | Max DD | Sharpe | Vol | Hit rate vs TRI | Final value | Contributed |
|---|---|---|---|---|---|---|---|---|
| **Nifty 50 TRI (same flows, frictionless, untaxed)** | 12.44% | 12.42% | 38.28% | 0.83 | 15.43% | – | ₹915,931 | ₹363,500 |
| Nifty 50 price index (same flows) | 11.02% | 11.00% | 38.44% | 0.75 | 15.43% | – | ₹820,563 | ₹363,500 |
| UTI Nifty 50 index fund NAV (same flows) | 12.07% | 11.97% | 38.42% | 0.81 | 15.44% | – | ₹890,256 | ₹363,500 |
| core_sip+none | 12.16% | 12.00% | 36.28% | 0.84 | 14.75% | 49% | ₹896,507 | ₹363,500 |
| core_value_tilt+none | 11.61% | 11.22% | 34.56% | 0.84 | 13.84% | 48% | ₹858,776 | ₹363,500 |
| core_drawdown_tilt+none | 11.73% | 11.57% | 34.59% | 0.85 | 14.01% | 49% | ₹867,265 | ₹363,500 |
| core_rsi_tilt+none | 11.81% | 11.69% | 34.61% | 0.84 | 14.31% | 48% | ₹872,489 | ₹363,500 |
| core_sip+mom_vol_adj | 12.77% | 12.99% | 37.29% | 0.88 | 15.24% | 51% | ₹940,244 | ₹363,500 |
| core_sip+mom_trend | 12.70% | 12.71% | 37.19% | 0.86 | 15.14% | 50% | ₹934,948 | ₹363,500 |
| core_sip+low_vol | 11.86% | 12.25% | 33.93% | 0.89 | 13.99% | 47% | ₹876,130 | ₹363,500 |
| core_sip+reversal_4w | 10.23% | 8.89% | 36.26% | 0.66 | 14.54% | 41% | ₹772,268 | ₹363,500 |
| core_sip+mom_rsi_entry | 11.24% | 11.97% | 37.27% | 0.81 | 15.31% | 48% | ₹834,346 | ₹363,500 |
| core_sip+rsi_pullback | 10.32% | 9.44% | 35.09% | 0.70 | 14.41% | 46% | ₹777,210 | ₹363,500 |
| core_sip+mom_delivery | 12.05% | 11.66% | 35.63% | 0.80 | 15.26% | 49% | ₹888,612 | ₹363,500 |
| core_sip+insider_buy | 10.99% | 10.95% | 33.99% | 0.79 | 14.35% | 47% | ₹818,950 | ₹363,500 |
| chooser_v1 (walk-forward) | 12.16% | 12.00% | 36.28% | 0.84 | 14.75% | 49% | ₹896,507 | ₹363,500 |

### Costs, tax and turnover

| Strategy | Charges ₹ | % of contributions | Annual sell turnover | Buys | Sells | Play buys beating Nifty TRI over 26w |
|---|---|---|---|---|---|---|
| core_sip+none | 68 | 0.02% | 0.0% | 455 | 0 | – |
| core_value_tilt+none | 68 | 0.02% | 0.0% | 439 | 0 | – |
| core_drawdown_tilt+none | 66 | 0.02% | 0.0% | 443 | 0 | – |
| core_rsi_tilt+none | 66 | 0.02% | 0.0% | 446 | 0 | – |
| core_sip+mom_vol_adj | 3,912 | 1.08% | 22.0% | 727 | 89 | 48% |
| core_sip+mom_trend | 3,846 | 1.06% | 22.0% | 681 | 87 | 47% |
| core_sip+low_vol | 1,286 | 0.35% | 6.7% | 617 | 27 | 46% |
| core_sip+reversal_4w | 30,594 | 8.42% | 94.4% | 2227 | 1400 | 46% |
| core_sip+mom_rsi_entry | 3,842 | 1.06% | 22.6% | 741 | 86 | 45% |
| core_sip+rsi_pullback | 9,690 | 2.67% | 49.1% | 779 | 319 | 46% |
| core_sip+mom_delivery | 3,973 | 1.09% | 23.5% | 846 | 86 | 39% |
| core_sip+insider_buy | 4,753 | 1.31% | 34.9% | 599 | 72 | 52% |
| chooser_v1 (walk-forward) | 68 | 0.02% | 0.0% | 455 | 0 | – |

### Play candidates (phase-averaged)

| Candidate | IS XIRR | OOS XIRR | Beats core IS | Beats core OOS | Ann. excess | Phase spread | DSR (all trials ever) | Flat |
|---|---|---|---|---|---|---|---|---|
| mom_vol_adj | 10.87% | 13.63% | False | True | 0.40% | -0.82% … 1.94% | 0.00 | yes |
| mom_trend | 10.67% | 13.62% | False | True | 0.19% | -0.93% … 1.72% | 0.00 | yes |
| low_vol | 12.22% | 11.68% | True | False | -0.22% | -0.52% … 0.11% | 0.00 | no |
| reversal_4w | 8.52% | 10.97% | False | False | -2.84% | -2.84% … -2.84% | 0.00 | no |
| mom_rsi_entry | 10.58% | 11.51% | False | False | 0.13% | -0.54% … 1.23% | 0.00 | no |
| rsi_pullback | 8.68% | 11.02% | False | False | -2.36% | -2.36% … -2.36% | 0.00 | no |
| mom_delivery | 9.56% | 13.17% | False | True | 0.31% | -0.36% … 1.36% | 0.00 | no |
| insider_buy | 10.71% | 11.11% | False | False | -0.29% | -1.39% … 0.82% | 0.00 | no |

- PBO (CSCV) play family 0.34, all centres 0.38. Cumulative trials ever (code-aware): 46.

### Robustness of the final configuration

- Cost stress (3× slippage, 2× DP): full XIRR 12.14%, OOS 12.35%.
- Fresh start at the OOS date: XIRR 11.48% vs Nifty 50 TRI 11.86%.
- Determinism: True (hash `38c235c97e6b2c46`).

### Calendar years (final configuration, TWR, after tax)

| Year | Strategy | Nifty 50 TRI | Excess |
|---|---|---|---|
| 2013 | 6.13% | 6.42% | -0.29% |
| 2014 | 29.27% | 31.58% | -2.32% |
| 2015 | -3.82% | -2.84% | -0.98% |
| 2016 | 4.80% | 5.56% | -0.75% |
| 2017 | 29.76% | 30.10% | -0.34% |
| 2018 | 4.67% | 4.33% | 0.33% |
| 2019 | 13.97% | 14.13% | -0.16% |
| 2020 | 12.95% | 13.87% | -0.92% |
| 2021 | 28.01% | 27.61% | 0.40% |
| 2022 | 5.44% | 5.66% | -0.22% |
| 2023 | 20.98% | 21.64% | -0.66% |
| 2024 | 11.14% | 10.89% | 0.25% |
| 2025 | 10.52% | 10.77% | -0.25% |
| 2026 | -0.18% | -0.14% | -0.04% |

## What 14 years of data can and cannot show

The best stock sleeve's excess return has an information ratio around 0.3 a year. Proving an edge that small at the usual t ≈ 2 would take decades of data, and every extra candidate raises the bar. So the default is the index, and a stock sleeve can only be switched on with a forward (post-registration) record, at the annual enactment date, after two agreeing gate runs.

## Data limitations

- Universe rebuilt weekly from NSE bhavcopies (delisted names included); suspended-then-delisted stocks are liquidated at their last price.
- Corporate actions from NSE's history; demergers approximated by crediting the opening gap; bonus shares taxed as if they were a split (slightly under-states tax for sleeves that sell bonus shares).
- Benchmark TRI approximated from price + published dividend yield (a real index fund is shown as a check); the benchmark is untaxed because it never sells — the same holds for core_sip.
- Delivery % and insider data are lagged one session (both publish in the evening). Insider history starts mid-2015 (SEBI PIT 2015), so insider_buy has a shorter record. MF flows are not integrated (AMFI reports are not machine-readable from a script).
- The builder (an LLM) knows market history to mid-2026. Registration timestamps cannot rule out hindsight in a candidate's design; only the forward shadow record is clean.
