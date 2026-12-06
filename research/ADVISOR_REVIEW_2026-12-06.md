# Advisor review — 6 Dec 2026

An independent advisor agent reviewed the whole repository (read-only) after v1 and during the start of v2. Its findings and what was done about each are below. Effort S/M/L, value low/med/high are the advisor's ratings.

## A. Correctness bugs and leakage risks

| # | Finding | Effort / value | Status |
|---|---|---|---|
| A1 | Live used ISO weeks while the backtest used W-FRI weeks; weekend sessions could create two official decisions in one week; dedupe keyed on date | S / high | **Fixed**: `weeks.week_key` shared by backtest, live and ledger; official records keyed by week |
| A2 | 17 special sessions missing (PREVCLOSE mismatch on 78–95% of symbols) — distorted returns and momentum | S / high | **Fixed**: `data/qa.py` detector + repair on every fetch; all 17 recovered; `qa_gaps_after = 0` |
| A3 | DSR variance V taken from the current config only: one bad trial pushed every DSR to ~0, and pruning failed candidates could inflate survivors (mom_vol_adj 0.003 → 0.815 by removing two candidates) | S / high | **Fixed**: V from every trial Sharpe ever recorded (`ledger/trial_stats.jsonl`), floored at 1/T |
| A4 | Trial identity ignored code/config edits — the main loophole for a self-improvement loop | S / high | **Fixed**: trial hash includes `code_digest()` of strategy/signal/engine/data-adjustment code + cost/universe/backtest config |
| A5 | `actual_holdings.yaml` had no as-of date; contributions were added to a static snapshot every week | M / high | **Fixed**: `asof:` required and rolled forward; real-fill ledger replaces it |
| A6 | Scorecard compared stock total return from the T+1 open with index price return from the T close | S / med | **Fixed**: both close-to-close, index on a TRI basis |
| A7 | Chooser switches left orphaned play holdings and stale targets | S / high | **Fixed**: a switch forces a fresh review; disabling play exits positions |
| A8 | Corporate-action parsing gaps ("Dividend Rs - 5", "Div of Rs", "Rights - 4:25", consolidations, same-day dividends) | S / med | **Fixed** (tests added); held-name unexplained-jump alarm added |
| A9 | Evening-published delivery/insider data placed on day T | S / high | **Fixed**: lagged one session |
| A10 | Report's 1% limit price not modelled in the backtest | S / med | **Fixed**: engine models the limit (gap beyond = no fill) |
| A11 | News relevance misfired on word-like tickers; "nclt"/"delisting" flagged positive news; untested veto changed positions | S / med | **Fixed**: capitals required for word tickers, red-flag list tightened, veto in shadow mode |
| minor | Rename mapping ignores ISIN/dates; orders not resized for an ex-date at T+1; stale docstring; pre-filter outside the poisoning test | S | Docstring fixed; pre-filter covered by an equivalence test; ISIN mapping and ex-date resizing **open** |

## B. Statistical methodology

| # | Recommendation | Status |
|---|---|---|
| B1 | State what 14 years can show: an information ratio of ~0.3 needs decades for t ≈ 2 | **Done** (gate report section) |
| B2 | Hansen SPA / Romano-Wolf over every series tested | **Done** (SPA via `arch`, 111 series; StepM open) |
| B3 | Average semi-annual books over rebalance offsets | **Done** (4 phases; momentum spread −0.7% … +2.4%/yr) |
| B4 | Confidence intervals on the excess | **Done** (stationary-bootstrap CI of mean weekly excess) |
| B5 | After-tax gate (FIFO, STCG/LTCG) | **Done** (historical regimes by sale date) |
| B6 | Monthly gate = monitoring; annual selection with hysteresis | **Done** (`enact_selection`) |
| B7 | Chooser done well; forward shadow-running is the only clean OOS | **Done** (forward shadow book; ≥ 52 weeks required) |
| B8 | Latin-hypercube flatness instead of one-at-a-time | **Open** (must be registered as a new chooser) |
| B9 | Regime tables as diagnostics only | Open (low value) |
| B10 | Skip CPCV (no fitted model) | Agreed |

## C. Data additions (advisor's ranking)

1. Integrity fixes (A2, A8, ISIN) — mostly done.
2. Official Nifty 50 TRI — open (niftyindices.com unreachable from the build host).
3. Pre-2012 BSE history as an untouched holdout — open.
4. NSE XBRL quarterly results for earnings momentum — open; most promising next source.
5. Quarterly shareholding patterns / promoter pledges — open.
6. Delivery % — integrated (low prior).
7. Insider PIT — integrated (sparse in the top-100).
8. Bulk/block deals — alerts only; MF flows skipped (not machine-readable).

## D. Engineering and operations

- D1 one week function + "official only when inputs complete" — week function done.
- D2 fills log + audit — **done** (`nsepipe fill`, `nsepipe audit`); Zerodha tradebook CSV import open.
- D3 anchor registry head and trial log in a remote repository — **done by publishing this repo**; protect the branch.
- D4 lock retries — **done** (run waits up to 3h); memory-mapped panel cache open.
- D5 monitoring — missing-weekly-decision and unexplained-jump rules **done**; RuntimeWarnings no longer silenced globally.

## E. Things not to do (adopted as operator rules)

Don't count 2020–26 performance in favour of momentum variants designed after seeing it; don't add oscillator candidates in bulk; don't prune failed candidates; don't re-select monthly, move `is_end` or build regime switches from regime tables; don't let news add or change positions; no ML meta-labelling, CPCV or optimisers on a 5-stock sleeve; registration timestamps don't prove a historical test was unseen — only forward results are clean.
