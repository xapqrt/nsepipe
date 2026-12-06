# Weekly plan — buy on 2026-12-07 (prices as of close 2026-12-04)

**OFFICIAL weekly decision** · week #1 · core = `core_sip` · play = `disabled` · gate PASSED 0 days ago

> Research output only. Nothing here places orders. You decide and you execute on Zerodha.

## Do this

| # | Action | Symbol | Qty | Limit ≤/≥ | ≈ Value | ≈ Charges | Sleeve | Conviction |
|---|---|---|---|---|---|---|---|---|
| 1 | BUY | **NIFTYBEES** | 1 | ₹296.88 | ₹294 | ₹0.06 | core | High (index) |

Estimated spend ₹294. Use a LIMIT order at or better than the limit shown (1% from the last close); if it does not fill, skip it — next week's plan accounts for cash.

Cash after this plan stays in your Zerodha balance: core reserve ≈ ₹206, play ≈ ₹0.

## Why

- **Core:** Plain weekly accumulation: every core rupee goes into the Nifty 50 ETF.
- **Play:** disabled — no stock-picking rule passed the backtest gate after costs. All money goes to the index ETF.

## What would change its mind

- Core: Nothing short of the ETF itself breaking (tracking error, liquidity) changes this.

## Portfolio — paper replay (assumes each recommendation was executed at the next open)

Total ≈ ₹500 incl. cash; contributed ₹500.
Note: last week's orders (1) are assumed to fill at the next open.

## Market context

- Nifty 50 25,699 (+0.4% 1w, -2.0% 1y), above its 200-day average, 2.4% below its 52-week high.
- P/E 20.9 = 27% percentile of the last 5 years.
- India VIX 15.1 (60% percentile of the last year).
- US ADRs last session: HDB +2.4%, IBN +2.1%, INFY +0.9%, WIT +1.4%
- FII/DII (latest NSE print): DII net 743.19 cr (04-Dec-2026); FII/FPI net -456.31 cr (04-Dec-2026)

## Alerts (last 7 days, liquid universe + your holdings — context, not orders)

- 🏛️ SAST MARUTI: ICICI Prudential Mutual Fund (promoter-flagged) -2.01% stake (2026-12-02)
- 💼 block deal PAYTM: RESILIENT ASSET MANAGEMENT B V SELL ₹2233.1 cr (2026-12-02)
- 💼 block deal MEESHO: SVF II MEERKAT DE LLC SELL ₹1881.6 cr (2026-12-02)
- 💼 block deal PAYTM: SOCIETE GENERALE - ODI BUY ₹544.2 cr (2026-12-02)
- 💼 block deal MEESHO: MOTILAL OSWAL MUTUAL FUND BUY ₹400.0 cr (2026-12-02)
- 💼 block deal MEESHO: GOVERNMENT OF SINGAPORE BUY ₹336.1 cr (2026-12-02)

## Watchlist — top of the liquid universe by momentum score

| Symbol | Price | 6m | 12m | Vol 1y | Score | RSI14 | >200DMA | Off 52w high | Deliv z | Insider 60d ₹cr | News |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CUPID | 439.9 | +231% | +569% | 58% | 5.73 | 79 | yes | 0% | +0.7 | +0.00 | – |
| DIVISLAB | 12,841.0 | +95% | +99% | 26% | 2.80 | 82 | yes | 0% | -0.3 | +0.00 | – |
| LAURUSLABS | 2,592.0 | +82% | +159% | 33% | 2.75 | 67 | yes | 0% | -0.2 | +0.00 | – |
| ATHERENERG | 1,947.0 | +97% | +174% | 48% | 2.00 | 59 | yes | 3% | +0.3 | +0.00 | – |
| WELCORP | 2,335.0 | +67% | +169% | 47% | 1.64 | 51 | yes | 18% | -0.0 | +0.00 | – |
| LENSKART | 720.0 | +40% | +77% | 34% | 1.29 | 53 | yes | 3% | +0.6 | +0.00 | – |
| MCX | 4,112.3 | +42% | +98% | 41% | 1.10 | 69 | yes | 0% | -0.5 | +0.00 | – |
| KOTAKBANK | 530.0 | +39% | +26% | 23% | 1.01 | 73 | yes | 0% | -0.7 | +0.00 | – |
| ICICIBANK | 1,663.0 | +34% | +20% | 23% | 0.79 | 64 | yes | 1% | +0.1 | +0.00 | – |
| KALYANKJIL | 677.5 | +88% | +38% | 51% | 0.78 | 59 | yes | 5% | -0.7 | +0.00 | – |

## Data & system health

- Data through 2026-12-04 (3484 symbols, 3700 sessions); 0 session(s) behind; 0 gap(s) in the last 400 sessions.
- Feeds: symbol_changes ok, equity_lists ok, mf_nav ok, holidays ok, fii_dii ok, corporate_actions ok, adrs ok, disclosures ok, yf_crosscheck ok
- Recommendation hash `49a047ffad25d1dd` · config `21117bca04b1`
- See `self_review.md` for what to change before the next run.

Record each real buy with `nsepipe fill NIFTYBEES 1 <price>` so slippage and fill rate get audited.
