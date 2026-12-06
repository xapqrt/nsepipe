# Handover — for the operator agent (Fo)

> Agents: read [`AGENTS.md`](../AGENTS.md) first (safety laws, JSON interface, paper track). This page is the detailed operating manual.

**Your job:** keep this pipeline running 3–4×/day, keep its data fresh, and make each run at least as good as the last. Improve it **without** fooling yourself. You never place orders and never handle credentials: the human executes trades.

## Mode: PAPER TRADING
`trading_mode: paper` (config). Decisions are filled on paper at the next open; `reports/latest/paper_trades.csv` is the trade log and the "Paper book" section of `recommendation.md` the scorecard (paper XIRR vs Nifty 50 with the same flows). `fill`/`import-zerodha` are refused. Agents never change the mode; the human sets `live` to start real money, after which the sections below about real fills apply.

## Every run (the systemd timer does this; do it by hand if it didn't fire)
1. `nsepipe run`: fetch, then QA (missing-session repair, delivery %, insider/SAST/bulk/block disclosures), then analyze, then report. It is safe to re-run: per-day caches, atomic writes, a run lock that waits rather than skipping, and one official decision per W-FRI week.
2. Read `reports/latest/self_review.md` **first** and do the HIGH items.
3. `reports/latest/recommendation.md` → **OFFICIAL** is the week's plan; **PROVISIONAL** means the week isn't closed yet. The **Alerts** section lists insider buying/selling, SAST, bulk/block deals, delivery spikes and corporate actions for held names. Alerts are context; they never change orders.

## After the human trades
`nsepipe fill NIFTYBEES 1 295.40` (add `--sell`, `--date`, `--charges` as needed). Once fills exist, the live state is rebuilt from **real** fills. `nsepipe audit` reports slippage vs the next open and vs the model, plus fill rate. The self-review raises an item if real slippage is above the backtest's assumption; then raise `costs.*slippage_bps` and re-run the gate. `ledger/actual_holdings.yaml` still works but needs an `asof:` line.

## Monthly (timer: first Saturday)
`nsepipe backtest` is **monitoring**. It proposes; `ledger/selection.json` records what is enacted:
- Index-only proposals take effect immediately.
- Anything that adds risk (a tilt or a stock sleeve) is enacted **only in January**, and **only if two gate runs at least 3 weeks apart agree**.

## The improvement protocol (non-negotiable)
1. **Write the idea down first.** Add a YAML entry under `research/hypotheses/` (id, family, class, params, wiggle params, hypothesis, rationale, evidence), then run `nsepipe register <file>`. The registry is append-only and hash-chained. Ids are immutable: new parameters need a new id. `nsepipe registry` verifies it.
2. Add the id to `config.yaml → strategies.active_*`, then run `nsepipe backtest`. The gate refuses to run if anything active is unregistered or was tested before registration.
3. Every evaluation counts as a trial. Trial identity includes a hash of the strategy/signal/engine code, so editing code counts too. Deflated Sharpe uses every trial Sharpe ever recorded and never "forgets" failures. Deleting a failed candidate does not help it.
4. **A stock sleeve also needs ≥ 52 weeks of forward shadow record** after registration with positive excess. History alone can't prove a small edge (see "What the data can show" in the gate report). The earliest any current candidate could qualify is December 2027.
5. New data must reach strategies only through `PointInTimeView`. Add it to the view builder and to `poison_after()` in `tests/test_firewall.py`, and keep `nsepipe selfcheck` green (74 tests).
6. News runs in **shadow mode**: it shows would-be vetoes but changes nothing. There is no point-in-time news history to test it against.
7. Never move the in-sample/out-of-sample dates, gate thresholds or registered parameters after seeing results.

## Things that will break
| Symptom | Fix |
|---|---|
| `stale_sessions > 1` | `nsepipe fetch`; if NSE archives are down, wait |
| `qa_gaps_after > 0` in `data/fetch_status.json` | `nsepipe fetch --repair` (catches Muhurat/Budget sessions from price evidence) |
| "Unexplained price jump" in a held name | A corporate action is missing from NSE's feed; check the NSE page, re-fetch |
| `www.nseindia.com/api` refused | Corporate actions, holidays, FII/DII and disclosures are affected. Retry later; current-year corporate actions matter most |
| "No official decision for week …" | The timer didn't run or data was stale on Friday; run `nsepipe run` |
| Gate FAIL | Read `reports/backtest_report.md`; while it fails, analyze uses index only |
| "Always-on worker silent" in self-review | `systemctl --user restart nsepipe-worker`; `nsepipe worker --status` |

## Research track and agent tools (added 6 Dec 2026)
- `nsepipe agent brief | doctor | schema` — JSON state, health checks and tool schemas.
- `nsepipe paper plan | buy | status`, `nsepipe weekly-audit` — Factor Core+ paper books (dynamic, static, shadow Nifty 50); PAPER ONLY.
- `nsepipe import-zerodha <csv>`, `nsepipe import-cas <txt>` — real-fill and MF statement imports.
- Capital tiers are advisory labels; they never change what real money buys.
- Registration is rate-limited to 2 non-retro hypotheses per quarter (2026-Q4 is full).
- `nsepipe worker` (systemd `nsepipe-worker.service`) runs all day: EOD data on publication, news/disclosures sorted for holdings and the universe, paper settlement, nightly integrity, and `reports/agent_inbox/latest.md`. `nsepipe worker --status` shows health. Details: `docs/WORKER.md`.
- Panel cache: `load_panel` memory-maps a cached panel (`data/cache/panel/<key>/`), keyed on code + input files, so analyze/backtest start in well under a second.

## Current state (6 Dec 2026)
- Data: 3,700 sessions (2 Jan 2012 → 4 Dec 2026, including 17 recovered special sessions), corporate actions 2012–2026, delivery % for every session, insider (2015+), SAST, bulk and block deals.
- Registry: 16 hypotheses (7 retro originals, 5 RSI/delivery/insider candidates, 2 choosers, 2 retro Factor Core+ paper books).
- Gate v2: PASS. The walk-forward chooser stayed on core_sip in all 11 Januaries. Hansen SPA p = 0.44 across 111 series. **Enacted: core_sip, play disabled.**
- Ledger: week #1 recorded (buy 1 NIFTYBEES on 7 Dec). Record the real fill with `nsepipe fill`.
