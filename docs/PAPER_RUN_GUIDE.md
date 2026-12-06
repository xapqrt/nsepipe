# Factor Core+ — paper-run guide (research track, NOT the real plan)

> Real money follows `reports/latest/recommendation.md` only. Factor Core+ is a forward paper experiment, registered as `factor_core_dynamic_v1` / `factor_core_static_v1` (retro).

## 1. What it is
Five direct-plan index/defensive funds on Zerodha Coin (₹0 brokerage, ₹0 DP charges, fractional rupees), bought **inflow-only**: each week's ₹500 goes to the most under-weight fund, so nothing is ever sold (no capital-gains events; switching funds would be a taxable redemption).

| Sleeve | Scheme (mfapi code, ISIN) | Base wt | Bounds | Role | History since |
|---|---|---:|---|---|---|
| `momentum` | ICICI Prudential Nifty 200 Momentum 30 Index Fund – Direct Growth (150452, INF109KC11D8) | 35 % | 15–50 % | offensive | Aug 2022 |
| `midcap` | Motilal Oswal Nifty Midcap 150 Index Fund – Direct Growth (147622, INF247L01916) | 25 % | 15–45 % | offensive | Sep 2019 |
| `lowvol` | ICICI Prudential Nifty 100 Low Volatility 30 ETF FOF – Direct Growth (148822, INF109KC1P81) | 15 % | 10–35 % | defensive | Apr 2021 |
| `gold` | Nippon India Gold Savings Fund – Direct Growth (118663, INF204K01YC4) | 15 % | 5–30 % | defensive | 2013 |
| `gsec` (liquid) | Nippon India Liquid Fund – Direct Growth (118701, INF204K01ZH0) | 10 % | 5–25 % | defensive | 2013 |

Codes and ISINs verified against api.mfapi.in on 2026-12-06 (the originally listed "UTI Nifty200 Momentum 30" scheme and two ISINs did not exist there). The liquid fund is not a G-sec fund, and liquid/gold fund gains are taxed under their own rules.

- **Dynamic** book: HRP / inverse-vol × momentum tilt × 200-DMA haircut on offensive sleeves.
- **Static** book: the same funds at fixed base weights — tracked to test whether the dynamic overlay adds anything.
- **Shadow** book: the same rupees into the UTI Nifty 50 Index Fund.

## 2. Backtest (the only window available)
Oct 2022 → Dec 2026, 216 weeks, ₹500/week: dynamic **9.7 %** XIRR (max drawdown 14.3 %), static **10.5 %** (16.9 %), Nifty 50 SIP **8.2 %** (15.5 %). Four years of one regime; the dynamic overlay lost to the static weights. This is a reason to run it forward, not to fund it.

## 3. Weekly commands

```bash
nsepipe paper plan                       # dynamic + static paper orders, circuit breaker, Coin cut-off
nsepipe paper buy --note "week-N"        # logs PENDING orders for 3 books, once per week
nsepipe paper status                     # settles at the NEXT published NAV, marks all books
nsepipe weekly-audit                     # Sunday: AMFI cross-check, CPCV, Merkle root, digest
nsepipe paper backtest | cpcv | stress   # diagnostics
```

Paper orders fill at the first NAV published **after** the plan date (as a real Coin order would); until then they count at cost.

## 4. When could it touch real money?
Only after ≥ 52 weeks of forward paper record beating the shadow Nifty 50 SIP (after costs), and a gate run as a registered non-retro successor. Earliest: December 2027.

## 5. Other research and ops commands
```bash
python3 scripts/ic_lab.py --size 300 --step-days 21          # offline factor IC screen before registering an idea
nsepipe import-zerodha path/to/tradebook.csv                  # real equity fills
nsepipe import-cas path/to/cas.txt                            # MFCentral / CAMS / KFintech CAS text
BACKUP_PASSPHRASE="..." ./scripts/anchor_and_backup.sh <dir>  # encrypted ledger + registry backup
nsepipe selfcheck                                             # full test suite
```
