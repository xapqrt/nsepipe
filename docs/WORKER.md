# The always-on worker (`nsepipe worker`)

The VM runs all day, so instead of sitting idle between the four scheduled runs it does the
legwork: fetching, cleaning, sorting, settling and checking. Each scheduled run (and the agent
behind it) then starts from fresh data and one sorted inbox.

It is research-only like the rest of the pipeline: no orders, no credentials (it refuses to start
if broker credentials are in the environment), and nothing it writes can change the real plan.

## Jobs

| Job | When (IST) | What it does | Output |
|---|---|---|---|
| `eod_watch` | weekdays 17:30–24:00, every 20 min | Grabs today's bhavcopy, index file and delivery file the moment NSE publishes them, consolidates, rebuilds the panel cache | `data/panel/`, `data/cache/panel/` |
| `announcements` | weekdays 08:00–20:30, every 15 min | NSE/market feeds + Google News for holdings and the liquid universe; sanitised (prompt-injection stripping), namesakes rejected, social-media noise dropped, deduplicated, scored | `data/inbox/news/YYYY-MM-DD.jsonl` |
| `disclosures` | 09:00–23:30, hourly | Refreshes this month's insider (PIT), SAST, bulk and block deals; keeps the last 3 days for holdings + universe, largest first | `data/inbox/disclosures.json` |
| `paper_settle` | twice a day | Settles pending Factor Core+ paper orders once their NAV is out | paper ledger |
| `factor_paper_buy` | 10:00–22:00, twice a day (one per week) | Logs this week's Factor Core+ paper orders (dynamic, static, shadow Nifty 50); skips if the circuit breaker trips | paper ledger |
| `panel_cache` | night | Pre-builds the memory-mapped panel; publishes the current liquid universe | `data/inbox/universe.json` |
| `integrity` | 02:00–05:00, nightly | Missing-session detector over the full history, registry hash chain, Merkle root, disk space | `data/inbox/integrity.json` |
| `inbox` | every 10 min | One digest, sorted: critical → holdings → universe events (by ₹ size) → top news → feed health → next actions | `reports/agent_inbox/latest.json` and `latest.md` |

The panel cache alone makes every `analyze`/`backtest` start in ~0.04 s instead of ~30–45 s.

## What it deliberately does NOT do

- **No continuous backtesting or parameter search.** Re-testing strategies all day on the same
  history is data snooping; selection stays with the monthly pre-registered gate.
- **No competing with scheduled runs.** Jobs that rewrite shared data take the pipeline lock
  non-blocking and skip if `nsepipe run` / `backtest` holds it.
- **No acting on news.** The inbox is context; the only plan is `reports/latest/recommendation.md`.

## Running it

```bash
nsepipe worker                 # foreground loop (what the systemd unit runs)
nsepipe worker --once inbox    # run one job now (any job name above)
nsepipe worker --status        # job states, last success, error counts, heartbeat age
systemctl --user status nsepipe-worker   # installed by deploy/install.sh (Restart=always, Nice=15, CPUQuota=60%)
```

A failing job never kills the worker: it is logged in `data/worker_state.json` with a
consecutive-error count; three in a row puts it in the inbox's **Critical** section. The
heartbeat (`data/worker_heartbeat.json`) is checked by every scheduled run; if it is more than
30 minutes old the self-review raises a MEDIUM item.

## For the scheduled agents

Read `reports/agent_inbox/latest.md` first (or `latest.json`). Act on **Critical** items, then
glance at **Holdings**. Everything else is optional context.
