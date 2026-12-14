# nsepipe — weekly ₹500 NSE investing research pipeline

A research-only pipeline for one student investor. It never places orders, never touches a broker API, and holds no credentials. The output is markdown files. You read them and buy manually on Zerodha.

```
fetch  ──► data/raw (per-day NSE files, resumable) ──► data/panel (consolidated parquet)
analyze ─► point-in-time view ─► decide() ─► reports/latest/analysis.json + ledger
report ──► reports/latest/recommendation.md  (2-minute read)  +  self_review.md
backtest ► the cheat-proof gate ─► reports/backtest_report.md + gate_result.json
```

> 🧪 **Currently PAPER TRADING.** `trading_mode: paper` in `config/config.yaml`: every weekly decision is filled on paper at the next open (same costs/slippage as the backtest), the paper trade log is `reports/latest/paper_trades.csv`, and real-fill commands are refused. Set `trading_mode: live` yourself when you want to start with real money.

## Quick start (fresh 2–4 vCPU Linux VM)

```bash
git clone <this repo> && cd nsepipe
bash deploy/install.sh          # venv, deps, tests, systemd timers, first fetch + gate + run
cat reports/latest/recommendation.md
```

Manual equivalent:

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
nsepipe fetch        # ~15 min the first time (2012→today), seconds afterwards
nsepipe backtest     # ~5 min: runs every candidate + the firewall test-suite; exit code 1 if the gate fails
nsepipe analyze      # this week's decision (official on the week's last session, provisional before)
nsepipe report       # renders reports/latest/recommendation.md and self_review.md
nsepipe run          # fetch + analyze + report: what the timer calls 4x a trading day
nsepipe fill NIFTYBEES 1 295.4   # record a REAL execution (slippage audit, real-fill state)
nsepipe audit        # recommended vs actual: slippage and fill rate
nsepipe register research/hypotheses/<file>.yaml   # pre-register an idea BEFORE testing it
nsepipe registry     # verify the hash-chained registry
nsepipe import-zerodha tradebook.csv   # import real fills from Zerodha Console
nsepipe agent brief  # JSON snapshot + next actions for an agent (also: agent doctor, agent schema)
nsepipe paper plan|buy|status   # Factor Core+ PAPER experiment (never the real plan)
nsepipe weekly-audit # Sunday audit: circuit breakers, AMFI cross-check, Merkle root
nsepipe worker       # always-on daemon: fetch, sort, settle, check between runs (docs/WORKER.md)
nsepipe selfcheck    # full test-suite (115 tests);  nsepipe status  # one-screen summary
```

No systemd? Use cron (no catch-up after sleep): `45 8,12,16,21 * * 1-5 cd /path/nsepipe && .venv/bin/nsepipe run`.

## How it decides

- **Core** (default 80% of each contribution, or 100% while play is disabled): Nifty 50 ETF (NIFTYBEES), whole units, with leftovers carried to next week.
- **Play** (individual stocks, **hard-capped at 20%** of portfolio value): enabled only if a stock rule passes the gate. The **current gate result is index-only**: no stock rule beat the index after costs under the pre-registered protocol. See `reports/backtest_report.md`.
- Candidates live in the **pre-registration registry** (`research/hypotheses/registry.jsonl`, append-only, hash-chained). `config.yaml` only activates registered ids.
- The **gate (v2)** simulates every candidate, every ±20% parameter neighbour and 4 rebalance phases in lockstep (112 strategies in ~2 min), after costs, limit orders and capital-gains tax. A **nested walk-forward chooser** then picks each January using only past data: a candidate must show positive excess, a Deflated Sharpe ≥ 0.8 and a flat parameter neighbourhood. The chooser is adopted only if its own out-of-sample record beats core_sip, passes a bootstrap test and Hansen SPA, and the pick has ≥ 52 weeks of forward record. Risk-adding changes are enacted only in January after two agreeing gates.
- Data: NSE bhavcopies (survivorship-free), NSE corporate actions (total return), index closes with P/E, **delivery %** (MTO files), **insider (SEBI PIT), SAST, bulk/block deals**, fund NAVs, holidays, FII/DII, ADRs, news RSS.

## Why the backtest can't cheat

- Strategy code receives a `PointInTimeView` that ends at day T. Its arrays are read-only copies, so they can't reach later data. Forward returns live in `nsepipe.labels`, which strategy code is forbidden to import (import-linter + AST tests).
- `tests/test_firewall.py` replaces everything after T with garbage and asserts every decision up to T is byte-identical. It runs on synthetic data for all 15 strategy combinations and on the real 2012–2026 NSE panel.
- Orders fill at the next session's open, with Zerodha delivery charges (incl. ₹15.34 DP per scrip sold), slippage, whole shares, dividends and corporate actions.
- Universe is rebuilt weekly from NSE bhavcopies, which include later-delisted stocks, so it is survivorship-free.
- Full checklist: `docs/FAILURE_MODE_CHECKLIST.md`. Research behind every choice: `research/DOSSIER.md`.

## Documentation

| Doc | What |
|---|---|
| [`AGENTS.md`](AGENTS.md) | **Start here if you are an agent**: safety laws, weekly loop, JSON interface, research tracks |
| [`docs/SYSTEM_OVERVIEW.md`](docs/SYSTEM_OVERVIEW.md) | Everything that is built, in detail, and what an agent can do with it |
| [`docs/HANDOVER.md`](docs/HANDOVER.md) | One-page operating manual for the operator agent (Fo) |
| [`docs/FAILURE_MODE_CHECKLIST.md`](docs/FAILURE_MODE_CHECKLIST.md) | 44 failure modes of LLM-built quant systems, each mapped to the test or mechanism that blocks it |
| [`research/DOSSIER.md`](research/DOSSIER.md) | Research: data sources, tools chosen/rejected, Indian-market evidence, results (v1 + v2 addendum) |
| [`docs/WORKER.md`](docs/WORKER.md) | The always-on worker: what the VM does between runs and the sorted agent inbox |
| [`docs/PAPER_RUN_GUIDE.md`](docs/PAPER_RUN_GUIDE.md) | Factor Core+ direct-index-fund paper experiment (not the real plan) |
| [`docs/REVIEW_2026-12-06_agent_ready.md`](docs/REVIEW_2026-12-06_agent_ready.md) | Review of the "agent-ready" upgrade: what was kept, changed and why |
| [`research/ADVISOR_REVIEW_2026-12-06.md`](research/ADVISOR_REVIEW_2026-12-06.md) | Independent advisor review and the status of every finding |
| [`research/hypotheses/`](research/hypotheses/) | Pre-registered hypotheses (YAML) and the hash-chained registry |
| [`reports/backtest_report.md`](reports/backtest_report.md) | Latest gate report (v2) |
| [`reports/latest/recommendation.md`](reports/latest/recommendation.md) | Latest weekly plan; `self_review.md` beside it |

## Research track: Factor Core+ (paper only)
A five-fund direct-index-fund blend on Zerodha Coin, tracked forward in three paper books (dynamic, static, shadow Nifty 50). Its backtest covers only Oct 2022 → today, where the static blend beat the dynamic one; it needs ≥ 52 weeks of forward record and a gate run before it could ever touch real money. See `docs/PAPER_RUN_GUIDE.md`.

## Files you will read

| File | What |
|---|---|
| `reports/latest/recommendation.md` | What to buy this week, why, and what would change its mind |
| `reports/latest/self_review.md` | What the next run should fix (rule-based: this run vs the last) |
| `reports/backtest_report.md` | Gate verdict, in-sample vs out-of-sample results, DSR/PBO, robustness, limitations |
| `ledger/recommendations.jsonl` | Every official weekly decision (append-only) |
| `ledger/actual_holdings.yaml` | Optional: write your real holdings here (see `docs/HANDOVER.md`) |

## Layout

```
src/nsepipe/
  data/      http, bhavcopy (NSE EOD), corpactions, store (Panel), extras, disclosures (delivery/insider/SAST/deals), qa, calendar
  registry.py  hypothesis pre-registration;  weeks.py  the one week definition
  pit/       PointInTimeView: the only market data strategies ever see
  signals/   indicators (TA-Lib-verified), screens (point-in-time universe, factor table)
  strategy/  core (SIP, tilts), play (momentum, trend, low-vol, reversal), portfolio (allocator, cap)
  engine/    costs, tax (FIFO, Indian CGT regimes), viewbuilder, backtest (lockstep simulator), chooser, gate
  labels/    forward returns (evaluation only)
  ledger/    append-only ledger, paper-portfolio replay, scorecard, self-review rules, trial registry
  news/      RSS feeds, relevance + sentiment (lexicon; FinBERT optional)
  report/    recommendation and backtest markdown
tests/       firewall proofs, component and property tests
```

---

**Status: CLOSED (Dec 14, 2026).** This was a paper-only research experiment on NSE weekly SIPs; it never traded real money and is kept as an archive. Final paper record: combined book Rs 2,494.90 against Rs 2,500 contributed after week 1 (-0.2 pct); the plain Nifty 50 shadow book beat both factor books by ~Rs 9.65.
