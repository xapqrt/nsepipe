# Backtest gate report (v2: nested walk-forward chooser)

Generated 2026-12-06T15:58:51 on NSE data through 2026-12-04. 117 simulations in lockstep (every registered candidate, every ±20% parameter neighbour, rebalance phases, the chooser, robustness). All numbers after Zerodha charges, slippage, limit orders, whole shares, dividends, corporate actions and **capital-gains tax** (FIFO, historical regimes).

## Verdict: gate PASS · proposed core `core_sip`, play `DISABLED` · enacted core `core_sip`, play `DISABLED`

- Enactment: proposal equals the enacted selection
- Pre-registration: intact (14 hypotheses; retro-registered: core_sip, core_value_tilt, core_drawdown_tilt, mom_vol_adj, mom_trend, low_vol, reversal_4w)
- core_sip tracks the index: OOS XIRR 12.37% vs Nifty 50 TRI 12.62% (tolerance 0.50%) → yes
- Firewall + chooser proof suite: 30 passed in 91.36s (0:01:31)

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

**Chooser out-of-sample (2016-01-01 → 2026-12-04):** XIRR 12.42% vs core_sip 12.42% (excess 0.00%); DSR of weekly excess –; stationary-bootstrap p = 1.000, 90% CI of mean weekly excess 0.0000% … 0.0000%.

**Hansen SPA** (H0: nothing tested beats core_sip) over 111 weekly series: p = 0.440 (consistent), 0.257 (lower), 0.548 (upper).

Adoption checks: chooser_ever_deviated_from_base = ✗, outer_excess_xirr_positive = ✗, outer_dsr_ok = ✗, bootstrap_p_ok = ✗, spa_ok = ✗, forward_record_52w_ok = ✗ → chooser **NOT adopted**.

## Flatness (full sample, ±20% one-at-a-time)

| Family | Candidate | Ann. excess vs core_sip | DSR | Flat? | Eligible? | Reason |
|---|---|---|---|---|---|---|
| core | core_value_tilt | -0.83% | 0.00 | no | no | trailing excess over base is not positive |
| core | core_drawdown_tilt | -0.49% | 0.00 | no | no | trailing excess over base is not positive |
| core | core_rsi_tilt | -0.34% | 0.00 | no | no | trailing excess over base is not positive |
| play | mom_vol_adj | 0.45% | 0.00 | yes | no | Deflated Sharpe 0.00 < 0.80 |
| play | mom_trend | 0.51% | 0.00 | yes | no | Deflated Sharpe 0.00 < 0.80 |
| play | low_vol | -0.24% | 0.00 | no | no | trailing excess over base is not positive |
| play | reversal_4w | -2.95% | 0.00 | no | no | trailing excess over base is not positive |
| play | mom_rsi_entry | 0.33% | 0.00 | no | no | Deflated Sharpe 0.00 < 0.80 |
| play | rsi_pullback | -2.30% | 0.00 | no | no | trailing excess over base is not positive |
| play | mom_delivery | 0.31% | 0.00 | no | no | Deflated Sharpe 0.00 < 0.80 |
| play | insider_buy | -0.26% | 0.00 | no | no | trailing excess over base is not positive |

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
| **Nifty 50 TRI (same flows, frictionless, untaxed)** | 12.02% | 12.03% | 21.43% | 0.90 | 13.67% | – | ₹278,695 | ₹182,500 |
| Nifty 50 price index (same flows) | 10.64% | 10.61% | 22.52% | 0.80 | 13.66% | – | ₹265,430 | ₹182,500 |
| UTI Nifty 50 index fund NAV (same flows) | 11.75% | 11.55% | 21.72% | 0.86 | 13.68% | – | ₹276,021 | ₹182,500 |
| core_sip+none | 11.67% | 11.45% | 21.49% | 0.89 | 13.13% | – | ₹275,290 | ₹182,500 |
| core_value_tilt+none | 10.60% | 10.23% | 18.47% | 0.88 | 11.76% | – | ₹265,058 | ₹182,500 |
| core_drawdown_tilt+none | 11.01% | 10.92% | 18.90% | 0.91 | 12.17% | – | ₹268,931 | ₹182,500 |
| core_rsi_tilt+none | 11.32% | 11.19% | 21.53% | 0.89 | 12.85% | – | ₹271,910 | ₹182,500 |
| core_sip+mom_vol_adj | 10.66% | 11.92% | 17.47% | 0.93 | 12.90% | – | ₹265,574 | ₹182,500 |
| core_sip+mom_trend | 10.79% | 12.06% | 17.50% | 0.95 | 12.73% | – | ₹266,804 | ₹182,500 |
| core_sip+low_vol | 12.70% | 12.74% | 20.26% | 1.02 | 12.42% | – | ₹285,506 | ₹182,500 |
| core_sip+reversal_4w | 8.50% | 6.84% | 22.99% | 0.57 | 13.06% | – | ₹246,111 | ₹182,500 |
| core_sip+mom_rsi_entry | 10.33% | 11.79% | 17.88% | 0.91 | 13.10% | – | ₹262,563 | ₹182,500 |
| core_sip+rsi_pullback | 8.79% | 7.83% | 22.75% | 0.64 | 13.16% | – | ₹248,678 | ₹182,500 |
| core_sip+mom_delivery | 9.55% | 9.72% | 24.85% | 0.75 | 13.52% | – | ₹255,427 | ₹182,500 |
| core_sip+insider_buy | 10.71% | 10.39% | 19.08% | 0.86 | 12.39% | – | ₹266,077 | ₹182,500 |
| chooser_v1 (walk-forward) | 11.67% | 11.45% | 21.49% | 0.89 | 13.13% | – | ₹275,290 | ₹182,500 |

### Out-of-sample 2020–today

| Strategy | XIRR | TWR CAGR | Max DD | Sharpe | Vol | Hit rate vs TRI | Final value | Contributed |
|---|---|---|---|---|---|---|---|---|
| **Nifty 50 TRI (same flows, frictionless, untaxed)** | 12.62% | 12.81% | 38.28% | 0.79 | 17.05% | – | ₹916,300 | ₹460,030 |
| Nifty 50 price index (same flows) | 11.18% | 11.38% | 38.44% | 0.71 | 17.04% | – | ₹820,563 | ₹446,737 |
| UTI Nifty 50 index fund NAV (same flows) | 12.21% | 12.39% | 38.42% | 0.77 | 17.05% | – | ₹890,256 | ₹457,340 |
| core_sip+none | 12.37% | 12.54% | 36.29% | 0.81 | 16.25% | 49% | ₹897,100 | ₹456,865 |
| core_value_tilt+none | 12.06% | 12.22% | 34.57% | 0.81 | 15.68% | 48% | ₹859,474 | ₹446,585 |
| core_drawdown_tilt+none | 12.06% | 12.23% | 34.59% | 0.81 | 15.66% | 49% | ₹868,062 | ₹450,466 |
| core_rsi_tilt+none | 12.03% | 12.19% | 34.61% | 0.81 | 15.66% | 48% | ₹873,312 | ₹453,452 |
| core_sip+mom_vol_adj | 13.10% | 13.45% | 37.28% | 0.82 | 17.23% | 50% | ₹909,469 | ₹446,982 |
| core_sip+mom_trend | 13.07% | 13.36% | 37.19% | 0.82 | 17.08% | 49% | ₹910,775 | ₹448,210 |
| core_sip+low_vol | 11.58% | 11.72% | 34.04% | 0.80 | 15.41% | 46% | ₹882,284 | ₹467,318 |
| core_sip+reversal_4w | 10.62% | 10.73% | 37.04% | 0.71 | 16.08% | 44% | ₹757,639 | ₹427,447 |
| core_sip+mom_rsi_entry | 12.58% | 12.94% | 36.46% | 0.79 | 17.29% | 49% | ₹878,062 | ₹443,990 |
| core_sip+rsi_pullback | 11.18% | 11.23% | 36.29% | 0.75 | 15.78% | 47% | ₹784,557 | ₹429,375 |
| core_sip+mom_delivery | 13.25% | 13.54% | 35.58% | 0.83 | 17.01% | 51% | ₹892,408 | ₹436,748 |
| core_sip+insider_buy | 11.03% | 11.42% | 33.99% | 0.75 | 16.08% | 47% | ₹815,907 | ₹447,537 |
| chooser_v1 (walk-forward) | 12.37% | 12.54% | 36.29% | 0.81 | 16.25% | 49% | ₹897,100 | ₹456,865 |

### Full period

| Strategy | XIRR | TWR CAGR | Max DD | Sharpe | Vol | Hit rate vs TRI | Final value | Contributed |
|---|---|---|---|---|---|---|---|---|
| **Nifty 50 TRI (same flows, frictionless, untaxed)** | 12.44% | 12.42% | 38.28% | 0.83 | 15.43% | – | ₹916,300 | ₹363,500 |
| Nifty 50 price index (same flows) | 11.02% | 11.00% | 38.44% | 0.75 | 15.43% | – | ₹820,563 | ₹363,500 |
| UTI Nifty 50 index fund NAV (same flows) | 12.07% | 11.97% | 38.42% | 0.81 | 15.44% | – | ₹890,256 | ₹363,500 |
| core_sip+none | 12.17% | 12.01% | 36.29% | 0.84 | 14.76% | 49% | ₹897,100 | ₹363,500 |
| core_value_tilt+none | 11.62% | 11.23% | 34.57% | 0.84 | 13.84% | 48% | ₹859,474 | ₹363,500 |
| core_drawdown_tilt+none | 11.75% | 11.58% | 34.59% | 0.85 | 14.01% | 49% | ₹868,062 | ₹363,500 |
| core_rsi_tilt+none | 11.82% | 11.70% | 34.61% | 0.84 | 14.31% | 48% | ₹873,312 | ₹363,500 |
| core_sip+mom_vol_adj | 12.34% | 12.69% | 37.28% | 0.86 | 15.20% | 51% | ₹909,469 | ₹363,500 |
| core_sip+mom_trend | 12.36% | 12.71% | 37.19% | 0.87 | 15.04% | 50% | ₹910,775 | ₹363,500 |
| core_sip+low_vol | 11.95% | 12.25% | 34.04% | 0.90 | 13.98% | 47% | ₹882,284 | ₹363,500 |
| core_sip+reversal_4w | 9.99% | 8.77% | 37.04% | 0.65 | 14.63% | 40% | ₹757,639 | ₹363,500 |
| core_sip+mom_rsi_entry | 11.89% | 12.37% | 36.46% | 0.84 | 15.31% | 49% | ₹878,062 | ₹363,500 |
| core_sip+rsi_pullback | 10.44% | 9.50% | 36.69% | 0.70 | 14.51% | 46% | ₹784,557 | ₹363,500 |
| core_sip+mom_delivery | 12.10% | 11.61% | 35.58% | 0.79 | 15.34% | 48% | ₹892,408 | ₹363,500 |
| core_sip+insider_buy | 10.95% | 10.91% | 33.99% | 0.79 | 14.34% | 48% | ₹815,907 | ₹363,500 |
| chooser_v1 (walk-forward) | 12.17% | 12.01% | 36.29% | 0.84 | 14.76% | 49% | ₹897,100 | ₹363,500 |

### Costs, tax and turnover

| Strategy | Charges ₹ | % of contributions | Annual sell turnover | Buys | Sells | Play buys beating Nifty TRI over 26w |
|---|---|---|---|---|---|---|
| core_sip+none | 68 | 0.02% | 0.0% | 455 | 0 | – |
| core_value_tilt+none | 68 | 0.02% | 0.0% | 439 | 0 | – |
| core_drawdown_tilt+none | 66 | 0.02% | 0.0% | 443 | 0 | – |
| core_rsi_tilt+none | 66 | 0.02% | 0.0% | 446 | 0 | – |
| core_sip+mom_vol_adj | 4,056 | 1.12% | 23.1% | 743 | 91 | 55% |
| core_sip+mom_trend | 3,787 | 1.04% | 22.4% | 677 | 89 | 54% |
| core_sip+low_vol | 1,227 | 0.34% | 6.3% | 652 | 26 | 53% |
| core_sip+reversal_4w | 28,949 | 7.96% | 82.6% | 2178 | 1372 | 47% |
| core_sip+mom_rsi_entry | 4,038 | 1.11% | 23.6% | 730 | 89 | 49% |
| core_sip+rsi_pullback | 9,862 | 2.71% | 49.7% | 779 | 328 | 47% |
| core_sip+mom_delivery | 4,022 | 1.11% | 23.9% | 827 | 87 | 38% |
| core_sip+insider_buy | 4,813 | 1.32% | 35.6% | 596 | 72 | 54% |
| chooser_v1 (walk-forward) | 68 | 0.02% | 0.0% | 455 | 0 | – |

### Play candidates (phase-averaged)

| Candidate | IS XIRR | OOS XIRR | Beats core IS | Beats core OOS | Ann. excess | Phase spread | DSR (all trials ever) | Flat |
|---|---|---|---|---|---|---|---|---|
| mom_vol_adj | 10.66% | 13.10% | False | True | 0.45% | -0.70% … 2.35% | 0.00 | yes |
| mom_trend | 10.79% | 13.07% | False | True | 0.51% | -0.45% … 2.12% | 0.00 | yes |
| low_vol | 12.70% | 11.58% | True | False | -0.24% | -0.68% … 0.14% | 0.00 | no |
| reversal_4w | 8.50% | 10.62% | False | False | -2.95% | -2.95% … -2.95% | 0.00 | no |
| mom_rsi_entry | 10.33% | 12.58% | False | True | 0.33% | -0.98% … 1.86% | 0.00 | no |
| rsi_pullback | 8.79% | 11.18% | False | False | -2.30% | -2.30% … -2.30% | 0.00 | no |
| mom_delivery | 9.55% | 13.25% | False | True | 0.31% | -1.07% … 2.12% | 0.00 | no |
| insider_buy | 10.71% | 11.03% | False | False | -0.26% | -1.38% … 0.93% | 0.00 | no |

- PBO (CSCV) play family 0.38, all centres 0.39. Cumulative trials ever (code-aware): 33.

### Robustness of the final configuration

- Cost stress (3× slippage, 2× DP): full XIRR 12.15%, OOS 12.37%.
- Fresh start at the OOS date: XIRR 11.56% vs Nifty 50 TRI 11.87%.
- Determinism: True (hash `b216fb27d1555ffe`).

### Calendar years (final configuration, TWR, after tax)

| Year | Strategy | Nifty 50 TRI | Excess |
|---|---|---|---|
| 2013 | 6.12% | 6.43% | -0.31% |
| 2014 | 29.27% | 31.59% | -2.32% |
| 2015 | -3.82% | -2.84% | -0.99% |
| 2016 | 4.80% | 5.56% | -0.76% |
| 2017 | 29.76% | 30.10% | -0.34% |
| 2018 | 4.67% | 4.33% | 0.33% |
| 2019 | 13.97% | 14.13% | -0.17% |
| 2020 | 13.07% | 13.88% | -0.82% |
| 2021 | 28.01% | 27.61% | 0.40% |
| 2022 | 5.43% | 5.66% | -0.23% |
| 2023 | 20.98% | 21.65% | -0.67% |
| 2024 | 11.14% | 10.91% | 0.23% |
| 2025 | 10.52% | 10.78% | -0.26% |
| 2026 | -0.18% | -0.14% | -0.04% |

## What 14 years of data can and cannot show

The best stock sleeve's excess return has an information ratio around 0.3 a year. Proving an edge that small at the usual t ≈ 2 would take decades of data, and every extra candidate raises the bar. So the default is the index, and a stock sleeve can only be switched on with a forward (post-registration) record, at the annual enactment date, after two agreeing gate runs.

## Data limitations

- Universe rebuilt weekly from NSE bhavcopies (delisted names included); suspended-then-delisted stocks are liquidated at their last price.
- Corporate actions from NSE's history; demergers approximated by crediting the opening gap; bonus shares taxed as if they were a split (slightly under-states tax for sleeves that sell bonus shares).
- Benchmark TRI approximated from price + published dividend yield (a real index fund is shown as a check); the benchmark is untaxed because it never sells — the same holds for core_sip.
- Delivery % and insider data are lagged one session (both publish in the evening). Insider history starts mid-2015 (SEBI PIT 2015), so insider_buy has a shorter record. MF flows are not integrated (AMFI reports are not machine-readable from a script).
- The builder (an LLM) knows market history to mid-2026. Registration timestamps cannot rule out hindsight in a candidate's design; only the forward shadow record is clean.
