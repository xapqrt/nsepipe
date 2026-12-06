# Research dossier — NSE weekly-accumulation pipeline

Compiled 6 Dec 2026. Four parallel research crews (data sources, tooling, Indian-market evidence, quant failure modes) plus direct endpoint probing from the build machine. Everything marked **verified** was fetched and parsed by the pipeline itself; "reported" means a crew found it in a source but it was not re-tested.

---

## 1. Data sources

| # | Source | What it gives | Status | History | Adjusted? | Survivorship | Used for |
|---|---|---|---|---|---|---|---|
| 1 | **NSE equity bhavcopy** (old CSV ≤ 5 Jul 2024; UDiFF ≥ 8 Jul 2024) at `nsearchives.nseindia.com` | Daily OHLC, volume, traded value, ISIN for **every** traded security | **Verified**: 3,681 sessions 2 Jan 2012 → 4 Dec 2026, 0 errors, ~13 min with 4 workers | 2012+ via nsearchives (older paths on `archives.` return 403) | **No**: PREVCLOSE is the raw previous close (verified: RELIANCE bonus 1:1 on 2017-09-07 prints close 818.10 vs prevclose 1645.40) | **Free of it**: delisted names are in the files | Price panel, point-in-time universe |
| 2 | **NSE corporate-actions API** `www.nseindia.com/api/corporates-corporateActions` | Ex-date + subject for bonus, split, rights, dividend, demerger | **Verified** via `curl_cffi` browser impersonation: 32,149 rows 2012–2026 (19k dividends, 522 bonuses, 482 splits, 326 rights, 177 demergers) | 2012+ | n/a | n/a | Split/bonus/rights factors and dividends → **total-return** series; share counts in the simulator |
| 3 | **NSE all-index closes** `ind_close_all_DDMMYYYY.csv` | Nifty 50/100/500, Next 50, Midcap 100, India VIX, with daily **P/E, P/B, dividend yield** | **Verified** from Feb 2012 (via the bhavcopy run) | 2012+ | price index | n/a | Benchmark, TRI approximation (price + daily div-yield accrual), P/E tilt, VIX context |
| 4 | **mfapi.in** NAV history | Nippon India ETF Nifty 50 BeES (140084, from 2016), UTI Nifty 50 Index Fund Direct (120716, from 2013) | **Verified** | 2013+ | NAV = total return net of TER | n/a | Independent real-fund benchmark in the gate report |
| 5 | **NSE symbolchange.csv** | 1,088 renames (old → new) | **Verified** | all | n/a | n/a | Joins a stock's history across renames |
| 6 | **NSE holiday-master API** | Trading holidays | **Verified** (20 for 2026); fallback `exchange_calendars` XBOM | current year | n/a | n/a | Official vs provisional decision, next session |
| 7 | **NSE FII/DII API** `fiidiiTradeReact` | Daily cash-market flows | **Verified** (latest day only, so the pipeline accumulates its own history) | daily snapshot | n/a | n/a | Report context only |
| 8 | **yfinance** ADRs (INFY, WIT, HDB, IBN) + `.NS` cross-check | Overnight ADR moves; second-source close check | **Verified** for ADRs; Yahoo rate-limits shared cloud IPs (429) | — | Yahoo adjustments are reported inconsistent for Indian bonuses/demergers (crew 1) | biased (current names only) | Context + data sanity, never prices |
| 9 | **News RSS**: Google News (per company), Economic Times Markets, Moneycontrol, NSE announcements | Headlines | **Verified** (all returned 200) | ~days | n/a | n/a | Relevance-weighted sentiment; veto-only on play picks |
| 10 | NSE `sec_bhavdata_full` (delivery %) | Delivery quantity | Verified for 2020; older paths 404 | partial | — | — | **Rejected** for now: incomplete history, no documented edge at weekly horizon |
| 11 | BSE bhavcopy | BSE prices | Reported 200 (crew 1) | — | — | — | **Rejected**: redundant with NSE |
| 12 | eod2_data, Kaggle/HF NSE datasets | Pre-built OHLC | Reported | varies | split/bonus only | **Biased**: eod2 drops names inactive > 1 year | **Rejected**: survivorship-biased and not point-in-time |
| 13 | niftyindices.com TRI / historical membership | Official TRI, constituent changes | Redirects / unverified; membership only on Wikipedia + PDFs | — | — | — | **Not needed**: the universe is rebuilt from bhavcopies; TRI approximated + cross-checked against a real index fund |
| 14 | NSDL FPI monitor, RBI repo, FRED 10y G-sec | Macro | Unreachable / monthly only | — | — | — | **Rejected**: no documented weekly edge, and unreachable from the build host |

**Key data decisions**
- Survivorship: no free source gives historical Nifty membership in machine-readable form. We do not need it: every week the universe is the 100 most liquid EQ-series stocks by 126-day median traded value, computed from that week's bhavcopy history. Delisted names are included until they stop trading.
- Corporate actions: bhavcopy prices are raw, so every series is rebuilt as **total return**: `r = (close/F + dividend + demerger_gap) / prevclose − 1`. F comes from parsed bonus/split/rights events. A fallback infers a split only when both the open and the close sit within 1.5–5% of a clean 1/2, 1/3, 1/4, 1/5 or 1/10 ratio; 209 cases, mostly ETF splits that are absent from the corporate-actions feed. **2/3 is deliberately excluded**: real one-day crashes (ZEEL 23 Jan 2024, Jet Airways, RCOM) sit near 0.66, and "adjusting" them would hide losses.
- Leftover risk: any return below −75% or above +100% after adjustment is neutralised as a bad print (197 cells out of 6.6M rows).

## 2. Tool inventory (crew 2 + build experience)

| Category | Chosen | Rejected (why) |
|---|---|---|
| Backtest engine | **Custom event loop** (`engine/backtest.py`): integer shares, next-open fills, per-scrip DP charges, corporate actions on holdings, and enforced point-in-time views. No library offers that firewall. | vectorbt (vectorised, not execution-faithful for integer lots and path-dependent costs); backtesting.py (single asset); bt (needs custom hooks anyway); backtrader (stale since 2023); zipline-reloaded (bundle overhead, no NSE bundle); nautilus_trader (HFT-grade, overkill) |
| Indicators | **Own numpy implementations**, vectorised across the universe and **unit-tested to match TA-Lib 0.8.4 exactly** (RSI, EMA, SMA, MACD) | pandas-ta (only a 2025 pre-release); `ta` (stale 2023); TA-Lib at runtime (C dependency, per-series API). TA-Lib is kept as a test oracle. |
| Analytics | **Own `metrics.py`**: XIRR, TWR, CAGR, max drawdown, Sharpe, PSR/**DSR**, **PBO (CSCV)** | quantstats/empyrical (no XIRR for contribution streams, no DSR/PBO; pandas-3 compatibility unverified) |
| Optimisation | none (weights are rule-based; optimisers overfit at 5-stock scale) | riskfolio-lib, PyPortfolioOpt, skfolio: good, but no edge at this size |
| Storage | **parquet (pyarrow)** per day, consolidated | duckdb/polars: not needed at 6.6M rows (load in 8 s) |
| HTTP | **requests** for archives; **curl_cffi** (Chrome impersonation) for `www.nseindia.com/api` | httpx: no advantage here |
| News | **feedparser**, word-boundary finance lexicon with India-specific red flags; **FinBERT optional** (`pip install .[finbert]`, auto-detected) | VADER (social-media lexicon, stale 2020); Indian-FinBERT LoRA (no published evaluation) |
| Firewall | **import-linter** contracts + AST scan + runtime frozen/copied views + future-poisoning tests | — |
| Testing | **pytest + hypothesis** (property tests on the allocator) | — |
| Scheduling | **systemd timer with `Persistent=true`** (catches up after the VM sleeps) + `flock` lock | cron (no catch-up), APScheduler/prefect/dagster (long-running processes, overkill) |

## 3. What works in Indian markets (crew 3, sources at the end)

- **Index accumulation is the base case.** SPIVA India (year-end 2025) reports roughly three in four large-cap funds trailing their benchmark over 1, 3, 5 and 10 years (the scorecard's labelling is ambiguous; direction checked against its narrative). A 0.04%-TER Nifty 50 ETF captures the market at negligible cost.
- **Momentum** has the strongest evidence. NSE's own Nifty200 Momentum 30 (6- and 12-month volatility-adjusted returns, semi-annual rebalance, 5% cap) reports 19.19% vs 15.08% for Nifty 200 since 2005, but with a deeper drawdown (−67.7% vs −63.7% in 2008); the figures are self-reported and gross of costs. IIMA's Indian factor library shows WML at 10.65%/yr since 1994 (long-short, not investable long-only). Academic evidence is mixed: Sehgal & Jain (2015) find price momentum not significant (t = 1.50) but earnings momentum significant.
- **Low volatility / quality** indices report since-2005 CAGRs of about 7–8% price return for quality/alpha-low-vol variants (factsheet labels partly scrambled), so not clearly better than Nifty 50.
- **Reversal**: documented at weekly and 3–5-year horizons (Joshipura, NSE working paper), but the turnover makes it uninvestable at ₹500/week. Our backtest confirms this: charges reach 8.9% of contributions.
- **Timing signals**: Nifty P/E has a relationship with forward returns in-sample, but the sample has few independent cycles. FII flows move prices on the same day rather than predicting them. 200-DMA overlays reduced 2008 drawdown but lagged afterwards. India VIX tracks realised volatility but has no tested allocation edge. No credible source was found for Diwali/budget seasonality.
- **Costs** (Zerodha delivery, verified): brokerage ₹0; STT 0.1% on equity buys and sells; equity ETFs pay **no STT on buys and 0.001% on sells**; NSE transaction charge 0.00307% (the config uses this; a 2024 note says 0.00297%); SEBI ₹10/crore; stamp 0.015% on buys; GST 18% on charges; **DP ₹15.34 per scrip per sell day**. A ₹1,000 exit therefore costs ~1.6%, which is why play rules use semi-annual reviews and wide hold buffers.
- **Tax** (not deducted in the backtest; stated as a limitation): STCG 20%, LTCG 12.5% above ₹1.25 lakh per year.

## 4. Failure modes of LLM-built quant systems → see `docs/FAILURE_MODE_CHECKLIST.md`

Main sources: Bailey, Borwein, López de Prado & Zhu (PBO/CSCV); Bailey & López de Prado (Deflated Sharpe); Harvey, Liu & Zhu (t > 3); White's Reality Check and Hansen's SPA; the purged/embargoed CV literature; Portfolio Optimizer on back-adjusted-price look-ahead; arXiv 2603.19380 (survivor-only testing on NIFTY Smallcap 250 overstated returns by ~4.9 pp/yr); arXiv 2504.14765 (LLMs recall exact index closes, and "pretend it's 2010" prompts do not remove the effect); arXiv 2608.27734 (an oracle feature survived DSR and PBO; only a structural guardrail removed it). That last finding is why this pipeline makes look-ahead **structurally impossible** instead of relying on statistics alone.

## 5. What was chosen, what was rejected, and the result

Pre-registered candidates (fixed in `config.yaml` from published methodology before any in-sample/out-of-sample split was run):
- Core: `core_sip` (all core money into NIFTYBEES weekly); `core_value_tilt` (1.5×/0.5× by Nifty P/E percentile vs trailing 5 years); `core_drawdown_tilt` (buy more after 10%/20% falls from the 52-week high).
- Play (5 stocks, 20% hard cap): `mom_vol_adj` (NSE momentum recipe, semi-annual); `mom_trend` (plus 200-DMA filters); `low_vol`; `reversal_4w`.

**Gate verdict (see `reports/backtest_report.md`):** core = `core_sip`; **play disabled**.
- Both tilts lost to plain SIP in-sample and out-of-sample: buying more when "cheap" left cash idle during 2014–2019 and 2020–2026 rallies.
- Only `low_vol` beat core in-sample, and it failed out-of-sample (11.69% vs 12.33% XIRR), with DSR ≈ 0 and play-family PBO 0.88.
- Both momentum variants were behind core in-sample (2013–2019) but ahead out-of-sample (+1.5–1.6%/yr XIRR; DSR 0.64–0.73 even with the friendliest variance estimate, below the 0.80 bar). Their out-of-sample figure also moved by 0.7 pp when two missing Saturday sessions were added to the data — a 5-stock sleeve is path-sensitive. Picking them now would be choosing with hindsight. PBO = 0.88 shows exactly this: the in-sample leader is usually not the out-of-sample leader in this family. Ranking in-sample by time-weighted CAGR instead of XIRR does not change the selection (see the sensitivity line in the report).
- `core_sip` tracks the Nifty 50 within tolerance: 12.33% vs 12.61% out-of-sample XIRR against a frictionless TRI approximation, and slightly ahead of a real index fund (12.14% vs 12.07% full period).

## Sources

Data/tooling: nsearchives.nseindia.com (bhavcopy, indices, symbolchange, EQUITY_L); www.nseindia.com/api (corporate actions, holidays, FII/DII); api.mfapi.in; pypi.org JSON for every package; github.com/polakowo/vectorbt; github.com/ta-lib/ta-lib-python; import-linter.readthedocs.io; freedesktop.org systemd.timer; tradingqna.com/t/has-nse-changed-bhavcopy-location/169551; github.com/BennyThadikaran/eod2_data; ranaroussi.github.io/yfinance price-repair docs; NSE data-sharing policy PDF (28 Jul 2025).
Evidence: niftyindices.com momentum whitepaper 2026 and factsheets (Nifty 50, Quality 30, Value 30, Alpha Quality Low-Vol 30); faculty.iima.ac.in/~iffm/Indian-Fama-French-Momentum; core.ac.uk/download/154383453.pdf (Sehgal & Jain 2015); nsearchives.nseindia.com/content/research/res_paperfinal223.pdf (Joshipura); nsearchives.nseindia.com/research/content/res_WorkingPaper9.pdf (India VIX); spglobal.com SPIVA India YE2025; arxiv.org/html/2509.00697 (Nifty P/E); zerodha.com/charges; support.zerodha.com STT and ETF-STT articles; zerodha.com/z-connect Budget 2024 and Oct 2024 charge revision.
Failure modes: escholarship.org PBO paper; papers.ssrn.com/abstract=2460551 (DSR); gmarti.gitlab.io DSR implementation; nber.org/papers/w20592; econometricsociety.org (White 2000); en.wikipedia.org/wiki/Purged_cross-validation; portfoliooptimizer.io adjusted-price look-ahead; arxiv.org/abs/2603.19380; arxiv.org/html/2504.14765v2; arxiv.org/html/2512.23847v1; arxiv.org/pdf/2608.27734.


---

## Addendum (6 Dec 2026, v2): advisor review, new data, new hypotheses

**New data integrated (point-in-time, lagged one session because each publishes in the evening):**
- NSE MTO delivery files (delivery % per stock), every session 2012→today, 0 missing.
- SEBI PIT insider disclosures (`/api/corporates-pit`), 139 months from June 2015, placed on the session after the NSE broadcast. Only open-market purchases and sales by promoters, promoter group, directors and KMP count; ESOPs, pledges, gifts and inter-se transfers are excluded.
- SEBI SAST Reg 29, plus bulk and block deals (`/api/historicalOR/bulk-block-short-deals`), used for alerts only.
- **MF flows: not integrated.** AMFI monthly reports are not machine-readable from a script (probed; recorded as a gap).

**Advisor findings fixed:**
- **Missing special sessions:** 17 found from PREVCLOSE mismatches (Muhurat Sundays, Budget Saturdays, DR sessions) and recovered. The detector now runs on every fetch.
- **One week definition** shared by live, backtest and ledger, so there is one official decision per week.
- **DSR variance** comes from every trial ever, floored at 1/T, so pruning can't game it.
- **Trial identity** includes a code hash.
- **Live state:** `actual_holdings.yaml` requires an as-of date, and the live state is rebuilt from real fills.
- **Fair labels:** both sides close to close, index on a total-return basis.
- **Chooser switches** force a fresh review; disabling play exits positions.
- **Corporate-action parser:** "Div of Rs", "Dividend Rs - x", "Rights - a:b", consolidations, summed distinct dividends.
- **Alt-data timing:** lagged one session.
- **Limit orders** are modelled in the backtest.
- **News:** ticker/company matching for word-like names fixed; the veto runs in shadow mode.

**Methodology added:**
- Nested walk-forward chooser, ±20% flatness rule, rebalance-phase averaging, Hansen SPA (arch), stationary-bootstrap p and confidence intervals.
- After-tax simulation (FIFO; STCG 15%→20%, LTCG 0%→10%→12.5% by sale date; cess; set-off).
- Forward shadow book; annual enactment with hysteresis; pre-registration of every hypothesis.

**New hypotheses (registered before their first test):** core_rsi_tilt, mom_rsi_entry, rsi_pullback, mom_delivery, insider_buy, chooser_v1, chooser_v2.

**Result (gate v2, after tax):**

| Candidate | Excess vs core_sip | Notes |
|---|---|---|
| core_rsi_tilt | −0.34%/yr | |
| core_value_tilt | −0.83%/yr | |
| core_drawdown_tilt | −0.49%/yr | |
| mom_trend | +0.51%/yr | |
| mom_vol_adj | +0.45%/yr | phase spread −0.70% … +2.35% |
| mom_rsi_entry | +0.33%/yr | not flat |
| mom_delivery | +0.31%/yr | not flat |
| insider_buy | −0.26%/yr | |
| low_vol | −0.24%/yr | |
| rsi_pullback | −2.30%/yr | DP charges and tax |
| reversal_4w | −2.95%/yr | |

- No candidate reached DSR 0.80. The chooser stayed on core_sip in every January 2016–2026.
- Hansen SPA consistent p = 0.44 over 111 series: no evidence that anything tested beats the index.

Rejected for now, with reasons:
- BSE pre-2012 history as an extra holdout: large effort, and LLM memory of that period.
- XBRL earnings / shareholding patterns: large effort, revision handling. This is the most promising next data source, since Indian evidence favours earnings momentum over price momentum.
- Latin-hypercube flatness: one-at-a-time ±20% is a weaker test; listed as a future upgrade that must be registered as chooser_v3.
- Official Nifty TRI: niftyindices.com unreachable from the build host.
