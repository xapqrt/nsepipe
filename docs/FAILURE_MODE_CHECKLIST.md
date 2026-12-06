# Failure-mode checklist (Phase 3 acceptance)

Every item is either enforced by a test that `nsepipe backtest` runs as part of the gate, or computed and reported in `reports/backtest_report.md`. Status reflects the last gate run.

| # | Failure mode | Verifiable test / mechanism | Where | Status |
|---|---|---|---|---|
| 1 | Look-ahead through data access | Strategy, signal and point-in-time packages cannot import data, engine, labels, ledger, report or news (AST scan + 3 import-linter contracts) | `test_sealed_packages_*`, `test_import_linter_contracts`, `.importlinter` | PASS |
| 2 | Future rows inside the decision input | The view for T ends at T; index histories end at T; `build` rejects any later row | `test_view_contains_nothing_after_asof`, `test_view_build_rejects_future_rows` | PASS |
| 3 | Back-door through numpy views or mutation | Every view array owns its memory (`.base is None`) and is read-only; the dataclass is frozen | `test_view_arrays_own_memory_and_are_read_only` | PASS |
| 4 | "Accidentally available" columns | The view exposes a fixed whitelist of fields; a planted oracle (tomorrow's return) is unreachable, and flipping it does not change decisions | `test_view_exposes_only_whitelisted_fields`, `test_oracle_canary_is_unreachable` | PASS |
| 5 | **Future-perturbation proof** | Replacing all prices, volumes, returns, corporate actions, index levels and P/E after T with garbage leaves every decision ≤ T byte-identical, for all 15 strategy combinations (synthetic) and at 3 cut dates on the real NSE panel | `test_future_poisoning_synthetic`, `test_future_poisoning_real_nse_data`, `test_single_decision_identical_under_poison` | PASS |
| 6 | Vacuous poisoning test | The same garbage must change decisions after T | `test_poisoning_actually_changes_later_decisions` | PASS |
| 7 | Back-adjusted price leak | Adjusted prices are rebuilt inside each window from returns and anchored at the last known close; a split after T leaves prices seen at T unchanged | `test_future_split_does_not_rescale_past_prices`, `test_adjusted_prices_anchor_at_last_known_close` | PASS |
| 8 | Trading at the signal's close | Every fill happens at the next session's open, within the slippage band | `test_every_fill_happens_at_next_open` | PASS |
| 9 | Indicators peeking forward | Appending future data never changes past indicator values; indicators match TA-Lib | `test_indicators_are_causal`, `test_indicators_match_talib` | PASS |
| 10 | Survivorship bias | Weekly universe built from bhavcopies that include later-delisted stocks; held stocks that stop trading are liquidated at their last price | `signals/screens.py::universe`, `engine/backtest.py::_delist_check` | PASS (residual stated) |
| 11 | Corporate-action errors | Bonus/split/rights/dividend/demerger parsed from NSE history; value conserved in returns and holdings; real crashes not "adjusted" away | `test_parse_corporate_action_subjects`, `test_bonus_conserves_value_*`, `test_split_inference_ignores_real_crashes` | PASS |
| 12 | Point-in-time universe | Liquidity rank uses only the trailing 126 sessions inside the view | covered by #5 | PASS |
| 13 | Fitting on the full series | No parameter is fitted. Candidates are fixed in config; selection uses in-sample only; out-of-sample is evaluated once | `engine/gate.py` protocol | PASS |
| 14 | Data snooping / multiple testing | Every configuration ever evaluated is recorded in `ledger/trials.jsonl`; DSR uses the cumulative N | `ledger.register_trials`, gate DSR column | PASS (all play DSR < 0.80) |
| 15 | Backtest overfitting | PBO via CSCV (16 blocks, 12,870 splits) over the play family and over all trials | gate report | Reported: play family 0.88 → play disabled |
| 16 | Selection-metric sensitivity | In-sample ranking repeated with TWR instead of XIRR | gate report "Sensitivity" | Same selection |
| 17 | Cost blindness | STT, exchange, SEBI, stamp, GST, per-scrip DP charge, slippage, whole shares | `test_zerodha_delivery_costs`, `engine/costs.py` | PASS |
| 18 | Cost fragility | Selected configuration rerun with 3× slippage and 2× DP charge | gate robustness | Reported (index-only config barely moves) |
| 19 | Capacity / liquidity | Universe = top-100 by median traded value; orders are a few shares, negligible vs ADV | `universe()` | PASS |
| 20 | Regime overfitting | Calendar-year table; separate in-sample (2013–19) and out-of-sample (2020–26, including the COVID crash) | gate report | Reported |
| 21 | Fresh-start dependence | Out-of-sample also run from ₹0 at its first date | gate robustness | Reported |
| 22 | Non-determinism | Two runs give identical decision hashes; the live ledger replay equals the backtest | `test_backtest_is_deterministic`, gate determinism, `test_live_ledger_replay_reproduces_backtest` | PASS |
| 23 | Train/serve skew | The live path calls the same `decide()` and the same fill and corporate-action code as the backtest | `test_live_ledger_replay_reproduces_backtest` | PASS |
| 24 | Cap violations | Property test (hypothesis): buys can never push play above 20%; no overspending; integer shares; sells ≤ holdings; core only buys the ETF | `test_allocator_never_breaches_cap_or_overspends`, `test_backtest_play_cap_holds_after_reviews` | PASS |
| 25 | Benchmark mismatch | Strategy is total return, so the benchmark is a TRI (price + dividend yield), cross-checked against a real index-fund NAV with the same flows | gate report benchmark rows | PASS |
| 26 | LLM memorisation of history | Rules taken from published methodology, not discovered by the LLM; no LLM is in the decision loop; the residual risk (the builder knows 2020–26 history) is stated | dossier + report limitations | Stated |
| 27 | Order placement / credentials | No broker library, order call, token or secret anywhere; output is files only | `test_no_order_placement_or_credentials_anywhere` | PASS |
| 28 | Self-improvement overfitting | The operator may not edit parameters ad hoc: changes go through the gate as new trials (DSR-deflated); rules are in `self_review.md` | `ledger/ledger.py::self_review` | Enforced by process |
| 29 | **Chooser peeking** | The strategy chooser is nested walk-forward: each January's pick uses only data ≤ that day; poisoning everything after T leaves every pick ≤ T identical (synthetic end-to-end simulation) | `test_chooser_on_simulations_is_immune_to_future_poison`, `test_chooser_pick_depends_only_on_data_up_to_selection` | PASS |
| 30 | **Knife-edge parameters** | Flatness rule: every ±20% one-at-a-time neighbour must also beat the base, and the centre may not be a spike (neighbour mean ≥ ½ centre) | `test_flatness_rule`, `test_chooser_rejects_spiky_and_noise_candidates`, gate flatness table | PASS |
| 31 | **Idea backlog p-hacking itself** | Append-only, hash-chained hypothesis registry; ids immutable; tests before registration and unregistered active candidates are flagged; the gate refuses to run if the check fails | `test_registry_*`, `test_live_registry_is_valid` | PASS |
| 32 | Pruning failed trials to raise DSR | DSR variance includes every trial Sharpe ever recorded (`ledger/trial_stats.jsonl`) and is floored at 1/T | `metrics.deflated_sharpe`, `test_dsr_penalises_many_trials` | PASS |
| 33 | Code tweaks escaping the trial count | A trial's identity includes a hash of all strategy/signal/engine/data-adjustment code and the cost/universe/backtest config | `pipeline.code_digest` | PASS |
| 34 | Multiple testing across everything simulated | Hansen SPA (stationary bootstrap, 26-week blocks) over every centre, neighbour, phase and the chooser vs core_sip; benchmark-identical series dropped | gate report | Reported (p ≈ 0.4: no superior strategy) |
| 35 | Rebalance-calendar luck | Semi-annual/quarterly books averaged over 4 rebalance phases; spread reported | gate play table | PASS |
| 36 | Pre-tax illusion | FIFO lots, historical Indian CGT regimes by sale date, cess, set-off/carry-forward; tax paid from cash after each FY | `test_tax_*`, `test_selling_strategies_pay_tax_and_sip_does_not` | PASS |
| 37 | Limit-order mismatch | Backtest models the report's 1% limit: a gap beyond it means no fill | `test_limit_order_lapses_on_gap_up` | PASS |
| 38 | Missing special sessions | PREVCLOSE-mismatch detector finds sessions the calendar omits (17 recovered: Muhurat Sundays, Budget Saturdays, DR sessions); runs on every fetch | `test_prevclose_detector_finds_a_missing_session`, fetch status `qa_gaps_after = 0` | PASS |
| 39 | Two decisions in one week | One W-FRI week definition shared by backtest, live run and ledger; official records keyed by week | `test_weekend_sessions_belong_to_next_week`, `test_ledger_keeps_one_official_per_week` | PASS |
| 40 | Evening-published data used same day | Delivery % and insider disclosures placed on the session AFTER publication | `test_alt_data_is_lagged_one_session` | PASS |
| 41 | Unaudited execution | Real fills logged (`nsepipe fill`), matched to recommendations, slippage vs next open / model and fill rate reported weekly; live state rebuilt from real fills | `test_fill_audit_and_state_from_real_fills` | PASS |
| 42 | Strategy switches carrying stale targets | A switch forces a fresh review; disabling play exits leftover positions | `test_schedule_switch_forces_fresh_review`, `test_play_disabled_exits_leftover_positions` | PASS |
| 43 | Flip-flopping selections | Risk-adding changes enact only in January after two agreeing gates ≥ 3 weeks apart; risk-reducing changes are immediate | `pipeline.enact_selection` | Enforced |
| 44 | Historical data can't be truly unseen | Forward shadow record from each candidate's registration date; a play pick needs ≥ 52 forward weeks with positive excess | gate forward-shadow table | Enforced |
| — | Purged/embargoed CV, short borrow | Not applicable: no ML model is trained and the system is long-only | — | N/A |
| — | White RC / Hansen SPA | Superseded here by DSR + PBO, which use the same trial family; can be added if candidates grow beyond ~10 | — | Not run |
