# Paper trade — fills on paper at the 2026-12-14 open (prices as of close 2026-12-11)

> 🧪 **PAPER TRADING ONLY — do NOT place this order on Zerodha.** The pipeline fills it on paper at the next session's open with modelled costs and slippage. Real money is switched off (`trading_mode: paper` in config/config.yaml; only you can change it).

**OFFICIAL weekly decision** · week #2 · core = `core_sip` · play = `disabled` · gate PASSED 7 days ago

## Paper orders

| # | Action | Symbol | Qty | Limit ≤/≥ | ≈ Value | ≈ Charges | Sleeve | Conviction |
|---|---|---|---|---|---|---|---|---|
| 1 | PAPER BUY | **NIFTYBEES** | 2 | ₹298.92 | ₹592 | ₹0.11 | core | High (index) |

Estimated paper spend ₹592. Filled on paper at the next open if within the limit (1% from the last close), exactly as the backtest would; otherwise skipped.

Paper cash after this plan: core reserve ≈ ₹114, play ≈ ₹0.

## Why

- **Core:** Plain weekly accumulation: every core rupee goes into the Nifty 50 ETF.
- **Play:** disabled — no stock-picking rule passed the backtest gate after costs. All money goes to the index ETF.

## What would change its mind

- Core: Nothing short of the ETF itself breaking (tracking error, liquidity) changes this.

## Portfolio — PAPER TRADING: each weekly decision filled on paper at the next session's open with the backtest's cost and slippage model (real fills and holdings ignored)

| Symbol | Sleeve | Qty | Price | Value | Weight |
|---|---|---|---|---|---|
| NIFTYBEES | core | 1 | ₹295.96 | ₹296 | 29.5% |

Total ≈ ₹1,002 incl. cash; contributed ₹1,000.
Note: last week's orders (1) are assumed to fill at the next open.

## Market context

- Nifty 50 25,922 (+0.9% 1w, -0.4% 1y), above its 200-day average, 1.5% below its 52-week high.
- P/E 21.1 = 32% percentile of the last 5 years.
- India VIX 14.8 (59% percentile of the last year).
- US ADRs last session: HDB +3.1%, IBN +0.9%, INFY -1.1%, WIT +0.9%
- FII/DII (latest NSE print): DII net 1272.32 cr (11-Dec-2026); FII/FPI net -444.45 cr (11-Dec-2026)

## Watchlist — top of the liquid universe by momentum score

| Symbol | Price | 6m | 12m | Vol 1y | Score | RSI14 | >200DMA | Off 52w high | Deliv z | Insider 60d ₹cr | News |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CUPID | 465.2 | +200% | +522% | 58% | 5.07 | 77 | yes | 1% | +0.4 | +0.00 | +0.23 |
| LAURUSLABS | 2,724.0 | +96% | +169% | 33% | 3.02 | 69 | yes | 1% | -0.3 | +0.00 | +0.00 |
| DIVISLAB | 12,721.0 | +92% | +97% | 26% | 2.69 | 75 | yes | 1% | +0.0 | +0.00 | +0.06 |
| ATHERENERG | 2,022.0 | +97% | +201% | 48% | 2.15 | 63 | yes | 1% | +0.4 | +0.00 | +0.00 |
| WELCORP | 2,202.6 | +59% | +167% | 47% | 1.47 | 41 | yes | 22% | -0.0 | +0.00 | -0.10 |
| ETERNAL | 408.0 | +73% | +38% | 35% | 1.35 | 74 | yes | 0% | +0.1 | +0.00 | +0.17 |
| LENSKART | 716.1 | +43% | +77% | 34% | 1.28 | 51 | yes | 4% | +0.6 | +0.00 | +0.00 |
| MCX | 4,106.5 | +48% | +103% | 41% | 1.17 | 66 | yes | 1% | -0.6 | +0.00 | +0.00 |
| KALYANKJIL | 689.4 | +109% | +41% | 51% | 0.97 | 58 | yes | 3% | -0.9 | +0.00 | -0.28 |
| INDHOTEL | 920.2 | +41% | +27% | 26% | 0.91 | 62 | yes | 0% | +0.6 | +0.00 | +0.00 |

## News flags (relevance-weighted, last few days)

- **CUPID** (+1.00) Cupid converts 84 lakh Baazar Style warrants, investment value rises to ₹520 crore - Livemint ([link](https://news.google.com/rss/articles/CBMi2wFBVV95cUxOYTEzcC1valp2cGR2bzBhdmJjai0yX2Rud2E2SzRXdklwZXlWc3RibEFQM05EeElGM0xKcXBpY2ZmQ3FnR2JpQlZjWHFhSlNLVm1uM3FIWjBXWXNVX1Z0VUc0a21GRFpaN3g1WGZadVJtVFZLMEkwX1JRQ29YYy03bTB5NEQzd2kzMkFoclA5SmczSTVyejY5TmJVM3Z4bUl5a1prSjNjM2lMSU1FU0QtanNPQXEwYWN0N2E2Nk1KUnRMVkVjSk00Y3pOV2dmSmh0MGJHMVhyNVViZ3PSAeABQVVfeXFMTnVMTGNsZl96WS1Hamp0aENEZ1NNZkFmZHdvMnVtYTVOdUItLUY2emF6SlhuVVRFTm1WcDRqVVRvUlc0SmFHNzJWVVFOOE1USThjdzFIRzBDVDgySm9IZDlwMXVfbWg2aHpzQ2hPRmxoUThuaVFDc1hRbE91SWx3UmJTUUxDUXJXOXBOdDZOQ091UTN0clNXek5oYTJ0U0dRcGVLSzE2MUtyYlh0cHhjdU81YWJ0SGVfN3NXOGtWZjNtRFdPc2syMjI3ckJZcDNpVzh1T1AyaTdNcmhUTHRWN2Q?oc=5))
- **ETERNAL** (+1.00) Eternal Ltd rises 43.82% in year as institutions dominate - Multibagg AI ([link](https://news.google.com/rss/articles/CBMivAFBVV95cUxOQjRPRnVsZW5XZUNuejFMc3NWZldYeG9zRm1fT3JSbWdCdHIyVTJjaW9jcFNJOWtyM2NNbWQ0MklxcHpOR3B2Vmt1NFNnZFFLbmNDUnNWWWVTaFdkLU9IVTMwMHI5NHhGak5IRGs0VEJfTW5OMWVVQ3BSdklVTU1ockRKVEhWQmRwNENDTXFVWURuUmJwWjcwSElxU0I2WGhYbU5acjdzZU45V3Z0SlBtNDY2RW9vdE1FbHBKTA?oc=5))
- **CUPID** (+1.00) Cupid Ltd Hits All-Time High of Rs 475.45 as Momentum Builds Across Timeframes - MarketsMojo ([link](https://news.google.com/rss/articles/CBMixgFBVV95cUxPS1JoV1ZMX0JYZ2JKMl84ZF9weTQwYmlJbmxVcV9nLTZILTRQWHpQTVpTRHdhSWlncHEwcmNTcEtXUHFpdUR2SmZJLXlmWFVOa2w2d0VoQjhYT002cDVnczNnYWd1dWNsV0F2SDZCaFU0a2dmNjdhN0Y5OVdZSmZGME1EQURHRzVQQ3M2LUdwRWRJd3czRlVybUNyQ1lEOWhkWGo3RkZyNWNreGROUkl1LXZXd3NmNVg1ek1XUzAtUk5mMlY4bVE?oc=5))
- **KALYANKJIL** (-1.00) PC Jeweller Share Price Falls Over 8%, Kalyan Jewellers and Titan Slide. Check Reasons Behind the Fall - Kotak Neo ([link](https://news.google.com/rss/articles/CBMi3gFBVV95cUxONHNjOFpBUWVnRGxiOEtBZ3lwa1V2eGdHdHo5MW12N3lqV2JILVBmUF9tcHJNcHMxY2dJRndGSUthcURiaVpNQnVBcmpYYTRZRzVuTThoSmRhUXVMbWVnWTgxNHQ1eUNtZUFxejZzallDRHFOZmxwYVl4UXkxSHdIUzlvYThzSGItSldZM09zNGJaQnZrYmNCc09mTm5vWEo2cWR6QnRFMGl5S1NYQW5OT3dhckh3UUZsTjA3SkJjS21JZXN0X1VGRzJfOXFTMHd5VFMyTS1ZQWxrSmY1MGc?oc=5))
- **KALYANKJIL** (-1.00) Kalyan Jewellers shares plunge 5%, Titan falls 1% as gold prices extend losses amid US Fed rate hike fears - Moneycontrol.com ([link](https://news.google.com/rss/articles/CBMi_AFBVV95cUxNN1FyM09jbUJQVW5EVHFQbkw1MmxWR3lpSk9BRXZnMkdtRk1xQnFPWll6VThYOEpkU1RkZ041V3JqeFRuaXRCajVBMHQ4WHBqS2dhcGhlZWswc2pVRlpEX3Z3UW1MTjJmTS0zY3E5MVp3ZFRzTE9oRG9pVU9qdWlBckMxeEVwMDZJZXlyN2VrVk1vb0lsTWIxT1lNR0FTZWZkQTNVTVFFaWc2bmhkMFA3UURZMWU1MnUzdkI2X3plNHhCZzV2ZDBQOEdUbmkzbDhicmNONkE4Z29mWFpmdjQtdklEd09HRFJwRldlU1ppanFyRVRBcW9qNDVFdnrSAYICQVVfeXFMTTlJb1lueF9MYzkxdWhJcTJnVGR0cHJPSE5NaDRIVWgyakJ4SWFIbWVEZEh2dnRtaEVyY1Z4dW5qYVZUYnBUdngyZ3ZMUHFzV3c1b1VrZmFZbElrM09GYkdGLVBnUWI4VDRmWmJwVGtxRVZTb3ZxMFptSTNEdzIyamlKSWU0WWtYVFdOWUsyRTd3TGRkVjVlU1pKbEJOQ1ZjNFFodEtoOUFFYTg5Y0Q0bVcyaEE4UFJrMjVTcnVCZGxyaHRwYTdmZ25jd0djaTVacTluS2tyMTVHUFBZLVJjaHp1am42ek5uSlNTbVdWeHMzVmZiQnI3Uk1Yc19oWk5tMTl3?oc=5))
- **WELCORP** (-1.00) Welspun Corp Share Price Fall: Price Action and Valuation - Univest ([link](https://news.google.com/rss/articles/CBMieEFVX3lxTE9pYXotMWlSc2VoTXYzQU5USlpnN0VQcnVOZXctR2xwRDlBWEFQMlIwdGJvUHdma2xuSUVGZkZDaG5qNTUxelBTY2N0TzN4eU1VZnR3VjVCbDJoY0xxdncxVWl2SkFhLWtQNHpCMG1tajVVRVJnOWs2Zw?oc=5))
- **DIVISLAB** (+1.00) Divi's Lab vs Cipla Share: P/E, ROE, Growth and Q2 FY27 Results - Univest ([link](https://news.google.com/rss/articles/CBMiYEFVX3lxTE9ObGd4SzUxUFRmNXY0RWN1UF9FcVdEMzhfQkpvSVM1ZldWc2Y2MTBWR1ZHYXB3OFNRRmRDSlBvOERiV1NiOTFIRzFMb0tBZ19hbFRLeHZVQkNGRU5lTm9abQ?oc=5))
- **DIVISLAB** (-1.00) Divis Laboratories Ltd Opens 3.53% Lower as Technicals Signal Mixed Momentum - MarketsMojo ([link](https://news.google.com/rss/articles/CBMi3AFBVV95cUxQQ25oM195Q1dyMGdjdFFnUzZKV3ZnNkdySk5lRnRxbEF1MDBKdmk0MXhXb29Kc01UbWxRcGc3cjB4SGJTcG1jaHIxWkhrNUhPc0pySTFHMjdGLTdwVERPRGRhVHVrNnduclhtQ1oyemRWUVZzaFVOVGdUbWxWZnNDUS1rdDhIdHZJU2ppOVNMY2NJNHhxb0RJUkVFbTk0YmpPaFpzUXJUNWNWbm5ra3dBbjJBcHRlVzlPV0ZLVUdlMFgxVV9rLXBhbjdQNmJmdE54anhULWphTlRCRFF1?oc=5))

## Data & system health

- Data through 2026-12-11 (3496 symbols, 3705 sessions); 0 session(s) behind; 0 gap(s) in the last 400 sessions.
- Feeds: symbol_changes ok, equity_lists ok, mf_nav ok, holidays ok, fii_dii ok, corporate_actions ok, adrs ok, disclosures FAILED, yf_crosscheck ok, news ok
- Recommendation hash `834e304b87d092bd` · config `970b1a1500c4`
- See `self_review.md` for what to change before the next run.

## Paper book

- Paper value ₹1,002 on ₹1,000 contributed; paper XIRR – vs Nifty 50 with the same cash flows –.
- 1 paper trade(s) so far; full log in `reports/latest/paper_trades.csv`.
- To go live later: you (not an agent) set `trading_mode: live`, then record real buys with `nsepipe fill`.
