# System overview — everything that is built, and what an agent can do

A research-only investing system for ₹500/week into NSE India. It **never places orders, never holds credentials or money**; the only output is markdown files a human reads before buying manually on Zerodha. Three parts: a **data pipeline**, a **cheat-proof gate** that decides which strategy is allowed, and a **live loop** that produces the weekly plan and audits itself.

```
fetch ─► NSE + alternative data ─► Panel (prices, total returns, delivery %, insider net)
                                     │
                         PointInTimeView (data ≤ T only, frozen copies)
                                     │
            ┌────────────────────────┴────────────────────────┐
      backtest gate (monthly)                        analyze (4×/day)
  112 sims: candidates × ±20% wiggles            same decide() function
  × rebalance phases, after costs+tax            → weekly plan + alerts
  → nested walk-forward chooser                  → ledger → self-review
  → SPA / DSR / bootstrap / forward record
  → enacted selection (annual, hysteresis)
```

## 1. Data layer (`src/nsepipe/data/`)

| Source | What | Use |
|---|---|---|
| NSE bhavcopies 2012→today (3,700 sessions; old CSV + UDiFF formats) | OHLC, volume, value for every security incl. later-delisted | Price panel; survivorship-free weekly universe |
| NSE corporate-actions API (2012–2026) | Bonus, split, consolidation, rights, demerger, dividends | Total-return series; share counts and dividend cash in the simulator |
| NSE all-index files | Nifty 50/100/500, Next 50, Midcap 100, India VIX + daily P/E, P/B, dividend yield | Benchmark (TRI approximation), P/E tilt, context |
| NSE MTO files | Delivery % per stock per day | `mom_delivery`, delivery-spike alerts |
| SEBI PIT insider disclosures (2015+) | Promoter/director/KMP trades with broadcast timestamp | `insider_buy`, alerts |
| SAST Reg 29, bulk and block deals | Stake changes, large trades | Alerts |
| mfapi.in | NIFTYBEES and UTI Nifty 50 index-fund NAV | Real-fund benchmark check |
| Holidays, FII/DII, ADRs (INFY/WIT/HDB/IBN), Yahoo cross-check | Context and data sanity | Report |
| RSS (Google News per company, ET, Moneycontrol, NSE announcements) | Headlines | Sentiment + red flags (shadow mode) |

Automatic data hygiene:
- **Special-session repair**: if most stocks' PREVCLOSE disagrees with the stored close, a session is missing; the gap's calendar days are fetched (17 recovered: Muhurat Sundays, Budget Saturdays, DR sessions).
- **Split inference** only when open *and* close sit on a clean 1/2, 1/3, 1/4, 1/5, 1/10 ratio; 2/3 excluded so real crashes are never adjusted away.
- Symbol renames joined; unexplained raw jumps in held names flagged; delivery and insider data lagged one session (both publish in the evening).
- Resumable downloads, atomic writes, memory pre-filter (proven not to change the universe): ~600 MB RAM.

## 2. The look-ahead firewall (`src/nsepipe/pit/`, `engine/viewbuilder.py`)

Strategy code only ever receives a `PointInTimeView`: arrays ending at day T, fresh read-only copies (`.base is None`), adjusted prices rebuilt inside the window from returns (a later split cannot rescale earlier prices), a fixed field whitelist, and a per-view cache that dies with the view. Forward returns live in `nsepipe.labels`, which strategy/signal code cannot import (import-linter contracts + AST test).

**Proof:** replace everything after T with garbage (prices, volumes, corporate actions, delivery, insider data, index levels, P/E) → every decision ≤ T is byte-identical. Passes for all 36 core × play combinations on synthetic data and at three cut dates on real NSE data.

## 3. Signals (`src/nsepipe/signals/`)

Momentum (6/12-month volatility-adjusted, 12-1), volatility, RSI-14 (vectorised Wilder), MACD, EMA cross, 200-DMA, 52-week range, relative strength vs Nifty, delivery-% z-score vs its one-year norm, insider net buying (60 days) relative to daily liquidity. Indicators match TA-Lib exactly (tested). Universe: top 100 EQ stocks by 126-day median traded value, price ≥ ₹20, ≥ 1 year of history, ETFs excluded — rebuilt every week.

## 4. Strategies and allocator (`src/nsepipe/strategy/`)

- **Core** (Nifty 50 ETF, whole units, leftovers carried): `core_sip`, `core_value_tilt` (P/E percentile), `core_drawdown_tilt` (falls from the 52-week high), `core_rsi_tilt` (Nifty RSI).
- **Play** (5 stocks, HARD cap 20% of portfolio): `mom_vol_adj` (NSE momentum-index recipe), `mom_trend` (+200-DMA filters), `low_vol`, `reversal_4w`, `mom_rsi_entry` (no buys while RSI > 70), `rsi_pullback` (RSI < 35 in uptrends, exit RSI > 60), `mom_delivery` (momentum + delivery accumulation), `insider_buy` (net open-market insider buying).
- **Allocator**: most under-weight affordable target first, never breaches the cap, trims drift, exits play if the gate disables it. The backtest and the live plan call the same `decide()`.

## 5. Simulator (`src/nsepipe/engine/backtest.py`, `costs.py`, `tax.py`)

Decide at Friday's close, fill at the next open; full Zerodha delivery charges (STT, exchange, SEBI, stamp, GST, ₹15.34 DP per scrip sold) + slippage; the report's **1% limit order modelled** (gap beyond it = no fill); corporate actions on holdings; **after-tax** with FIFO lots and the Indian CGT regime in force on each sale date (STCG 15%→20%, LTCG 0%→10%→12.5% with the yearly exemption, 4% cess, set-off and carry-forward); delisted names liquidated at their last price. **Lockstep engine**: all strategies share each week's view, so 112 simulations take ~2 minutes. Metrics: XIRR, TWR CAGR, max drawdown, Sharpe, volatility, weekly hit rate vs TRI, turnover, charges, calendar years.

## 6. The gate (`src/nsepipe/engine/gate.py`, `chooser.py`, `registry.py`)

1. **Pre-registration**: every candidate must be in the append-only, hash-chained registry (`research/hypotheses/registry.jsonl`) before its first test; ids immutable; tampering detected; the gate refuses otherwise.
2. **Simulate** every candidate, every ±20% parameter neighbour and 4 rebalance phases (phase-averaged), after costs and tax.
3. **Nested walk-forward chooser**: each January from 2016, using only past data, a candidate needs positive excess over core_sip, Deflated Sharpe ≥ 0.80 (variance from every trial ever, floored at 1/T) and flatness (all neighbours positive, centre not a spike).
4. **Outer loop**: simulate the portfolio that follows the chooser's picks and compare with core_sip.
5. **Adoption** requires: outer excess > 0, outer DSR ≥ 0.8, stationary-bootstrap p ≤ 0.10, Hansen SPA p ≤ 0.10 over all tested series, and ≥ 52 weeks of forward shadow record since registration.
6. core_sip must track the index (≤ 0.5%/yr gap), decisions must be deterministic, the firewall + chooser proof suite must pass.
7. **Enactment**: the gate only *proposes*; risk-reducing changes are immediate, risk-adding ones only in January after two agreeing gates ≥ 3 weeks apart.

Also reported: the classic single-split table, PBO (CSCV), cost stress (3× slippage, 2× DP), a fresh start in 2020, honest limitations.

## 7. Live loop (`src/nsepipe/pipeline.py`, `report/`, `news/`)

`nsepipe run` 4× a day produces `reports/latest/recommendation.md`: OFFICIAL or PROVISIONAL status (one decision per W-FRI week), a two-minute "do this" table (qty, limit price, charges, conviction), why and what would change its mind, portfolio and cap usage, market context, **alerts** (insider buys/sells, SAST, block/bulk deals, delivery spikes, upcoming corporate actions and unexplained jumps for held names), a watchlist with RSI/delivery/insider columns, news flags with would-be vetoes (shadow mode), and data/feed health.

## 8. Ledger and self-improvement (`src/nsepipe/ledger/`, `ledger/`)

Append-only files: `recommendations.jsonl` (one per week), `runs.jsonl`, `trials.jsonl` (code-aware trial identity), `trial_stats.jsonl` (DSR memory), `gate_history.jsonl` + `selection.json` (enacted selection), `fills.jsonl` (real executions).
- Live state = real fills if recorded, else paper replay with the backtest's own fill logic (`actual_holdings.yaml` with `asof:` also supported).
- Scorecard: every past buy vs Nifty TRI; paper XIRR vs the same flows into the index.
- **Fill audit** (`nsepipe audit`): slippage vs next open and vs the model, fill rate, unplanned trades.
- **Self-review** after every run: rule-based items (stale data, gate age/failure, repeated feed failures, slippage above assumption, low fill rate, missing weekly decision, unexplained jumps, same data → different plan, failing tests), each with an action.

## 9. Tests and operations

115 tests (`tests/`): firewall proofs, chooser no-peek proofs, registry tamper tests, indicators vs TA-Lib, cost/tax maths, property tests on the 20% cap, live-equals-backtest, special-session detection, fill audit, memory pre-filter equivalence. Commands: `fetch`, `analyze`, `report`, `run`, `backtest`, `register`, `registry`, `fill`, `audit`, `selfcheck`, `status`. `deploy/install.sh` installs systemd user timers (4× per trading day + monthly gate, `Persistent=true` catch-up after sleep) and a waiting single-run lock.

## 10. Agent interface, security and the paper track (added 6 Dec 2026)

- **Agent JSON API** (`agent_api.py`): `nsepipe agent brief` (status, air-gap, Coin cut-off, advisory capital tier, latest paper plan/scorecard, Merkle root, prioritised next actions), `agent doctor` (environment, data layer, registry, Merkle health), `agent schema` (function schemas).
- **Security** (`security.py`): refuses to run if broker credentials are in the environment; sanitises untrusted news against prompt injection; veto-only score clamp; registration rate limit (2 non-retro per quarter); circuit breakers. `merkle.py` hashes ledger + registry into one root; `scripts/anchor_and_backup.sh` makes encrypted backups; `deploy/Dockerfile.fo` + `deploy/egress_allowlist.sh` sandbox the agent.
- **Factor Core+ paper track** (`factor_core/`): five direct index/defensive funds on Coin, inflow-only. Three forward paper books (dynamic, static, shadow Nifty 50) with pending orders that fill at the next published NAV; weekly audit with AMFI NAVAll cross-check, CPCV and Monte-Carlo stress. Registered retro; PAPER ONLY until ≥ 52 forward weeks beat the shadow SIP and a gate run passes.
- **Imports and helpers**: Zerodha tradebook and CAS importers, ISIN mapper, LTCG-deferral / ex-date resize / tax-loss scanner, sector-neutral composite, XBRL Reg 33/31 parsers, Piotroski / Beneish / con-call tone, `scripts/ic_lab.py` factor IC screen. These are building blocks; none changes a decision yet.

## 11. Always-on worker and panel cache

`worker.py` (`nsepipe worker`, systemd `nsepipe-worker.service`) keeps the VM busy between the four runs with safe legwork only: `eod_watch` (ingest the day's files as soon as NSE publishes), `announcements` (sanitised, namesake-filtered, deduplicated news for holdings + liquid universe), `disclosures` (insider/SAST/bulk/block, last 3 days, by ₹ size), `paper_settle`, `panel_cache`, nightly `integrity` (missing sessions, registry chain, Merkle root, disk) and `inbox` (`reports/agent_inbox/latest.{json,md}`, critical first). Shared-data jobs take the pipeline lock non-blocking and skip if a run holds it; failures are isolated and counted; a heartbeat is checked by the self-review. It never backtests (that would be data snooping) and never changes a decision. `data/store.py` now memory-maps a cached panel keyed on code + input files (first build ~45 s, then ~0.04 s, byte-identical). See `docs/WORKER.md`.

## 12. Paper-trading mode

`trading_mode: paper` in `config/config.yaml` (fails safe: anything other than exactly `live` is paper). The ledger's state comes only from the paper replay (each official decision filled at the next open by the backtest's own fill, cost, limit and corporate-action logic; a test proves it ends with the backtest's holdings), ignoring `fills.jsonl` and `actual_holdings.yaml`. `fill`/`import-zerodha` exit with code 2; the report, self-review and agent brief are labelled PAPER; the paper trade log is written to `reports/latest/paper_trades.csv`; the worker logs the weekly Factor Core+ paper buy automatically.

## What an agent (Fo) can do

**Operate:** fetch, repair gaps, produce the weekly plan and alerts 4×/day; act on the self-review; re-run the monthly gate and read proposed vs enacted.
**Track reality:** log the human's real fills, audit slippage and fill rate, update cost assumptions through the gate, keep the scorecard honest.
**Research:** register a new idea (YAML → `nsepipe register` → activate → `nsepipe backtest`), which gets the full treatment automatically; add new data through the view and the poisoning proof; watch the forward shadow record of every registered idea.
**Watch:** insider buying, SAST, block deals and red-flag news on holdings and the top-100, within hours of NSE publishing.

**Cannot (by design):** place orders or touch accounts; let news change positions; enable a stock sleeve outside January, without two agreeing gates or without a year of forward record; re-tune a registered idea, prune failures to inflate survivors, or move the test windows — the registry, trial history and tests catch each.

## Current state (6 Dec 2026)

Gate PASS; enacted **core_sip, play disabled**. All 14 registered ideas lost to plain SIP or failed significance; Hansen SPA p = 0.44 over 111 series. Earliest a stock sleeve could qualify on forward evidence: December 2027. Expectation: roughly Nifty 50 returns minus ~0.3%/yr.
