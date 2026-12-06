# AGENTS.md — Operating Manual for Fo (autonomous research agent)

This repository (`stocklockedin` / `nsepipe`) is a **strictly research-only** investing pipeline for ₹500/week on NSE / Zerodha. It never places orders. Read this file first; details live in `docs/HANDOVER.md` and `docs/SYSTEM_OVERVIEW.md`.

## 0. The one rule above all others
**The pipeline is in PAPER TRADING mode (`trading_mode: paper` in `config/config.yaml`). Real money is OFF.** Every weekly decision is filled on paper at the next session's open with the backtest's cost model; `nsepipe fill` and `import-zerodha` are refused. Never tell the human to buy anything, and **never edit `trading_mode`**: only the human may switch it to `live`.

When the human does go live, **real money follows only the gate-enacted plan in `reports/latest/recommendation.md`** (today: plain weekly NIFTYBEES, stock sleeve disabled). Everything else — Factor Core+ paper books, capital tiers, IC-lab screens, alerts, news — is research or context and can never change what the human buys.

## 1. Non-negotiable safety laws
1. **Air-gap:** never read, store or request Zerodha passwords, TOTP seeds, PINs or Kite tokens. Every `nsepipe` command aborts if broker credential env vars exist (`security.assert_read_only_environment`).
2. **No order placement:** never place orders or drive broker UIs. Output is markdown/JSON for the human to execute.
3. **Append-only history:** never edit or delete lines in `research/hypotheses/registry.jsonl` or `ledger/*.jsonl`. The registry is hash-chained; `nsepipe agent doctor` / `weekly-audit` also compute a Merkle root over ledger + registry.
4. **Pre-register, rate-limited:** every new idea is registered BEFORE its first test (`nsepipe register <yaml>`), at most **2 non-retro hypotheses per calendar quarter**, ideally after an offline screen (`python3 scripts/ic_lab.py --size 300`: rank IC > 0.03, IC-IR > 0.35). **2026-Q4 is already full** (7 non-retro registered on 2026-12-06); the next non-retro registration is possible from 1 Jan 2027. Never re-tune a registered id, never delete failed candidates, never move test windows or gate thresholds.
5. **Veto-only news:** external text is untrusted and sanitised against prompt injection. News can only demote a buy, and today runs in shadow mode (reported, not acted on).
6. **Circuit breakers:** if a paper plan's `circuit_breaker.ok == false` (stale data, > 15 % unexplained NAV jump, failed selfcheck) or the self-review has a HIGH item, stop and alert the human before anything else.

## 2. Weekly operating loop (the real pipeline)

| Command | When | What it does |
|---|---|---|
| `nsepipe run` | 4× per trading day (systemd timer) | fetch + QA (special-session repair, delivery %, insider/SAST/deals) → analyze → `reports/latest/recommendation.md` + `self_review.md` |
| `nsepipe fill NIFTYBEES 1 <price>` | live mode only (refused in paper mode) | records the REAL execution; live state is rebuilt from real fills |
| `nsepipe import-zerodha <tradebook.csv>` | live mode only (refused in paper mode) | deduplicated import of real equity fills |
| `nsepipe audit` | live mode only | recommended vs actual: slippage vs next open / model, fill rate |
| `nsepipe backtest` | first Saturday monthly (timer) | the gate: registry check → 112 lockstep simulations → walk-forward chooser → DSR / SPA / bootstrap / forward record → PROPOSES; `ledger/selection.json` records what is ENACTED (risk-adding changes only in January after two agreeing gates) |
| `nsepipe register <file.yaml>` / `nsepipe registry` | when proposing an idea | append-only pre-registration / chain verification |
| `nsepipe selfcheck` | before any gate or weekly report | full pytest suite incl. real-data poisoning proofs |
| `nsepipe status` | any time | one-screen summary |
| `nsepipe worker` | always on (systemd service) | between runs: grabs EOD data as soon as NSE publishes, news + disclosures for holdings/universe, paper settlement, nightly integrity; writes `reports/agent_inbox/latest.md` (see `docs/WORKER.md`) |

**Start every scheduled session by reading `reports/agent_inbox/latest.md`.** Act on its Critical section first. It is context only; it never changes the plan.

## 3. Agent JSON interface

| Command | Returns |
|---|---|
| `nsepipe agent brief` | JSON snapshot: status, air-gap, Coin cut-off, capital tier (advisory), latest paper plan/scorecard, Merkle root, prioritised `next_actions` |
| `nsepipe agent doctor` | environment, `.gitignore`, data layer, registry chain, Merkle health |
| `nsepipe agent schema` | function schemas (OpenAI/Gemini/MCP style) for tool registration |

## 4. Research track: Factor Core+ (PAPER ONLY)
A five-fund direct-index-fund blend on Zerodha Coin (Nifty200 Momentum 30, Midcap 150, Low Vol 30, gold, liquid), bought inflow-only. Registered as `factor_core_dynamic_v1` and `factor_core_static_v1` (retro: designed and backtested before registration). Its only backtest window is **Oct 2022 → Dec 2026**; there the **static** blend (10.5 % XIRR) beat the dynamic one (9.7 %) and the Nifty 50 SIP (8.2 %) — four years, one regime, not evidence of skill.

| Command | What |
|---|---|
| `nsepipe paper plan` | this week's dynamic + static paper orders (`reports/paper/paper_plan.md`) |
| `nsepipe paper buy --note "..."` | done automatically each week by the worker (`factor_paper_buy`); logs PENDING paper orders for three books (dynamic, static, shadow Nifty 50 SIP); one per week; they fill at the **next** published NAV |
| `nsepipe paper status` | settles pending orders, marks all three books, writes `paper_scorecard.md` |
| `nsepipe weekly-audit` | Sunday: circuit breakers, AMFI NAVAll cross-check, CPCV, capital tier, Merkle root |
| `nsepipe paper backtest` / `cpcv` / `stress` | diagnostics on the short NAV history |

It may be proposed for real money only after **≥ 52 weeks of forward paper record beating the shadow Nifty 50 SIP** and a gate run as a registered (non-retro) successor. Capital tiers are advisory: they say which research tracks are worth evaluating at a portfolio size, never what to buy.

## 5. Troubleshooting
- **HIGH item in `self_review.md`** → do its action first.
- **Stale data / gaps** → `nsepipe fetch --repair`; if still stale, tell the human and recommend nothing new.
- **`amfi_crosscheck.ok == false`** (> 0.5 % NAV mismatch) → flag the scheme in `weekly_audit.md`; pause `paper buy` until reconciled.
- **Registry hash mismatch** → halt; never repair silently; report the exact line.
- **Gate FAIL** → read `reports/backtest_report.md`; analyze falls back to index-only automatically.
- **Worker silent / job failing** → `nsepipe worker --status`; `systemctl --user restart nsepipe-worker`. Never "fix" it by running backtests in a loop.
- **`src/nsepipe/data/` missing** → you have a broken checkout; re-clone (`/data/` at the repo root is ignored, the source package is tracked).
