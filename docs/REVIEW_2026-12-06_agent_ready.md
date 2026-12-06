# Review of the "agent-ready" upgrade (6 Dec 2026)

A second agent added ~3,000 lines on top of the published v2 repo (Factor Core+ paper engine, security guardrails, agent JSON API, fundamentals/XBRL parsers, tax helpers, Zerodha/CAS importers, CI, Docker, egress allowlist). This is what was kept, what was changed, and why.

## Critical issue found in the published repo (my error)
`.gitignore` had `data/`, which also matched the **source package** `src/nsepipe/data/`, so the entire data layer (9 files: fetchers, corporate actions, store, disclosures, QA, calendar) was never pushed. The upload's `/data/` anchor fixed the rule but could not restore files that were never published. **Restored**, and `/data` (no slash) added so a symlinked data folder can't be committed either.

## Kept as is (good work)
- `tax.py` set-off rewrite: ST loss offsets ST then LT gains and carries forward as ST; LT loss only offsets LT. Correct under Indian rules (my version had a muddled branch).
- Security: broker-credential air-gap on every command, prompt-injection sanitising of news, registration rate limit (2 non-retro per quarter), circuit breakers, encrypted backup script, non-root container, egress allowlist idea.
- Merkle root over ledger + registry; optional digest webhook (read-only).
- Agent JSON interface (`agent brief / doctor / schema`), Zerodha tradebook and CAS importers, Coin cut-off helper, AMFI NAVAll cross-check.
- Library helpers not yet wired into decisions (fine as building blocks): ISIN mapper, LTCG-deferral / ex-date resize / March tax-loss scanner, sector-neutral composite, XBRL Reg 33/31 parsers, Piotroski / Beneish / con-call tone, IC lab.
- Pipeline: skip trial history from the same code digest (avoids double counting).

## Changed
| Issue | Why it mattered | Fix |
|---|---|---|
| Capital tiers set the **active vehicle** ("100 % Factor Core+" under ₹50k, a 20 % single-stock sleeve from ₹2.5L) | Bypassed the gate entirely: untested strategies would decide real money by portfolio size | Tiers are advisory research-track labels; real money always follows the gate-enacted selection (test added) |
| `diagnostic_play: [reversal_4w]` excluded the worst trial from DSR variance, the chooser and the trial history | Pruning failures to inflate survivors — the loophole the advisor flagged (A3) | Removed everywhere (test added) |
| Play-cap trim tolerance 35 % + ₹3,000 minimum | The "hard 20 % cap" would effectively never be enforced for a small portfolio | Back to 22 % between reviews, ₹500 minimum trim (DP charge > 3 % below that) |
| Factor Core+ fund config: "UTI Nifty200 Momentum 30" doesn't exist on mfapi; gold and liquid ISINs wrong | `paper backtest` crashed; plans would cite non-existent schemes | Verified codes/ISINs (ICICI Momentum 30 = 150452/INF109KC11D8; gold 118663/INF204K01YC4; liquid 118701/INF204K01ZH0) |
| Paper buys booked at the NAV already seen at decision time | A Coin order placed after seeing NAV(T) gets NAV(T+1); the paper record would flatter itself | Pending orders settle at the first NAV after the plan date (append-only settlement records) |
| Paper buy could be logged twice a week; only the dynamic book tracked | Double counting; no forward test of the static blend that won the backtest | One paper buy per W-FRI week; three books: dynamic, static, shadow Nifty 50 |
| Factor Core+ presented as "the Max-Profit engine" but never registered or gated | Its 4-year backtest (Oct 2022 →) is one regime, and the static blend beat the dynamic one | Registered retro as `factor_core_dynamic_v1` / `factor_core_static_v1` (family `paper`); every plan/scorecard says PAPER ONLY; real money needs ≥ 52 forward weeks + a gate run |
| CI "firewall gate" ran only the 4 new test files with `--noconftest` and minimal deps | It never ran the firewall, chooser, component or v2 tests | Installs `.[dev]`, runs import contracts, registry chain, and the full non-slow suite |
| Egress allowlist missed news hosts and Yahoo's second host | Feeds would silently fail under the allowlist | Added hosts + IP-rotation note |
| Dockerfile omitted tests; `VOLUME` order | `nsepipe selfcheck` impossible in the container; ownership of volumes lost | Copies tests/.importlinter; chown before `VOLUME` |
| Two new tests failed on pandas 3 (read-only arrays); credential scanner flagged `security.py`'s forbidden-name list | Suite red | Fixed tests; guard file exempted |
| `xbrl_pit` governance veto: when a company's Reg 33 financials weren't out yet, `ocf_positive` became a bare `True`, and `~True == -2` (truthy) | Every such company was vetoed; the existing test passed only because its pledge was also above the limit | Boolean Series with explicit dtype; regression test with a clean company (fails on the old code) |
| `AGENTS.md` omitted the real weekly pipeline (`run`, `backtest`, `fill`, `register`) | Fo would operate only the paper track | Rewritten around "real money follows the gate-enacted plan" |

## Added: always-on worker
The VM is up all day, so `nsepipe worker` now does the legwork between runs (EOD ingest on publication, news and disclosures sorted for holdings and the universe, paper settlement, nightly integrity) and writes one sorted digest, `reports/agent_inbox/latest.md`, for the scheduled agents. A memory-mapped panel cache cuts analyze/backtest start-up from ~45 s to ~0.04 s. News relevance was tightened while testing it on live feeds (bare "BSE"/"NSE", "Oracle" CDS news for OFSS, "Tech Mahindra" for M&M were false matches). See `docs/WORKER.md`.

## Added: paper-trading mode
At the owner's request the pipeline now runs paper-only (`trading_mode: paper`): weekly decisions fill on paper at the next open, real-fill commands are refused, every report says PAPER, and the worker logs the Factor Core+ paper buy weekly. Switching to live is a one-line config change only the human makes.

## Result
115 tests pass (including the real-data slow tests), import contracts hold, registry chain intact (16 entries, 9 retro). The gate verdict is unchanged: core_sip, stock sleeve disabled. Factor Core+ starts its forward paper record when Fo runs `nsepipe paper buy`.
