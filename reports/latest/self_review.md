# Self-review — run 2026-12-06T16:02:05 (data 2026-12-04)

Read this before the next run. Items are produced by fixed rules comparing this run with the last.

- **[LOW] Fewer working feeds than last run (9 vs 10)** — A data source degraded.  
  Action: Check the run log.

## Scorecard (live, since first recommendation)

- Scored buys: 0

## Guardrails for the operator

- Never edit strategy parameters to chase recent results; propose changes as new gate candidates.
- Every candidate ever evaluated is counted in ledger/trials.jsonl and deflates future Sharpe tests.
- The pipeline never places orders; output is these files only.
