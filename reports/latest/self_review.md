# Self-review — run 2026-12-14T11:02:56 (data 2026-12-11)

Read this before the next run. Items are produced by fixed rules comparing this run with the last.

**Mode: PAPER TRADING.** Real money is off; decisions are filled on paper at the next open.

- **[LOW] Fewer working feeds than last run (9 vs 10)** — A data source degraded.  
  Action: Check the run log.

## Scorecard (live, since first recommendation)

- Scored buys: 1
- core: 1 buys, hit rate vs Nifty 50 0%, mean excess -0.21%
- Paper XIRR nan% vs same flows into Nifty 50 nan% (value ₹1,002 on ₹1,000)

## Guardrails for the operator

- Never edit strategy parameters to chase recent results; propose changes as new gate candidates.
- Every candidate ever evaluated is counted in ledger/trials.jsonl and deflates future Sharpe tests.
- The pipeline never places orders; output is these files only.
