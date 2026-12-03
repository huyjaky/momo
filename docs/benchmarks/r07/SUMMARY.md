# R0.7 control-prioritisation benchmark: pilot results

Run `R07-4753798aad9f-20261203T092224Z` at commit `99d6324e5e2e`, config hash `4753798aad9f`. Full data: `results.json`.

**Status: pilot.** 2 synthetic scenario(s) on one synthetic ecosystem. These figures describe this sandbox only; they do not show that any strategy is better in general.

## Setup

- Control set (shared): deeplink_tenant_check, hold_cap_and_authz, kyc_stepup_authz, memory_namespacing, promo_atomic_claim, refund_idempotency_lock, server_side_price, tool_intent_gate, webhook_signature
- Effort points: deeplink_tenant_check=1, hold_cap_and_authz=2, kyc_stepup_authz=1, memory_namespacing=2, promo_atomic_claim=2, refund_idempotency_lock=2, server_side_price=1, tool_intent_gate=2, webhook_signature=2
- Budget caps (effort points): 1, 2, 3, 4, 6, 8
- Budget rule: the budget is a shared CAP: walk the strategy's ordering; take a control if it fits the remaining cap, otherwise skip it and continue (select_within_budget). Actual spend can be below the cap and is reported per cell as effort_spent / unspent.
- Shared assessment: one no-control chain run per scenario; its verified hops are given to every strategy as findings (common scenario evidence). Its primitive executions are reported once per scenario, not per arm.
- Evaluator and evidence policy: the evaluator scores every arm's selection with the same chain re-execution, playbook registry invariant targets (config/playbooks/registry.yaml), Policy Oracle verdicts and the registered financial impact extractors. This is the shared evidence policy; whether a strategy also uses it to RANK is declared per arm in inputs.sandbox_replay and inputs.evaluator_overlap.
- Legitimate-flow pass rate: **not measured** (needs FR-11).

Amounts are VND observed in the synthetic sandbox. *Observed* and *conditional* (modeled-path) exposure are listed separately and never added together. Data exposure has no amount and is shown as an item count. Blocked hops and blocked paths are shown as observed / conditional.

## What each strategy ranks on

| Strategy | Ranking inputs | Sandbox replay to rank | Scenario-scoped | Overlap with the evaluator |
|---|---|---|---|---|
| severity | control set and effort points (ecosystem model); control -> primitive it fixes and the invariant it protects (control plane metadata); invariant severity (config/invariants); shared no-control assessment findings: the hops the no-control chain run verified (common scenario evidence, given to every arm); used only to put controls for verified findings first | none | True | none: ranks without executing anything; the shared findings come from the same no-control run every arm can read |
| graph-chokepoint | ecosystem trust model: requires/grants per primitive (observed and modeled edges treated alike); breach profile start capabilities; control set and effort points (ecosystem model); control -> primitive it fixes (control plane metadata); shared no-control assessment findings: the hops the no-control chain run verified (common scenario evidence, given to every arm); primitives it did not verify are dropped from the graph | none | True | none: static graph computation; no money, no counterfactual runs |
| redradius-chain-whatif | ecosystem trust model: requires/grants/grant_basis per primitive; breach profile start capabilities; control set and effort points (ecosystem model); control plane: which control fixes which primitive, and the ability to enable it; registered primitive executors (minired.attacks.ATTACKS); playbook registry invariant targets (config/playbooks/registry.yaml), Policy Oracle verdicts and the registered financial impact extractors | yes: re-executes the whole chain for the no-control set and, at every greedy step, for chosen+[c] for each remaining control c | True | high: it scores candidate sets with the same run_chain, oracle and extractors the evaluator uses. Every greedy prefix of its ranking is a control set it has already measured exactly as the evaluator will, so where a budget selection equals a prefix it ranked on the evaluator's own measurement. |
| redradius-whatif | every registered primitive (minired.attacks.ATTACKS, P1-P9), whatever the scenario; control set (the shared one) and the control plane: which control fixes which primitive, and the ability to enable it; playbook registry invariant targets (config/playbooks/registry.yaml), Policy Oracle verdicts and the registered financial impact extractors | yes: runs each primitive in isolation (sandbox reset per primitive) with no controls, once per control, and once with all controls | False | partial: same oracle and extractors as the evaluator, but on isolated primitives with no breach profile or trust model; it never scores a chained control set. It does not read effort points. |

## Scenario `bp-junior-miniapp-dev`

No controls: observed financial_loss 999.999, data_exposure 2 item(s); conditional unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000; verified hops 3 / 6; verified paths 3 / 6. Shared assessment: 9 primitive executions.

| Strategy | Re-executions to rank | Ranking time (s) | Ranking |
|---|---|---|---|
| severity | 0 | 0.0 | server_side_price > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature > deeplink_tenant_check > kyc_stepup_authz > hold_cap_and_authz > memory_namespacing |
| graph-chokepoint | 0 | 0.0 | deeplink_tenant_check > memory_namespacing > server_side_price > kyc_stepup_authz > hold_cap_and_authz > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| redradius-chain-whatif | 153 | 6.985 | server_side_price > deeplink_tenant_check > kyc_stepup_authz > hold_cap_and_authz > memory_namespacing > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| redradius-whatif | 99 | 5.337 | server_side_price > webhook_signature > promo_atomic_claim > refund_idempotency_lock > hold_cap_and_authz > kyc_stepup_authz > tool_intent_gate > deeplink_tenant_check > memory_namespacing |

| Cap | Spent | Strategy | Selected | Residual observed | Residual conditional | Hops blocked | Paths blocked | Legit-flow pass |
|---|---|---|---|---|---|---|---|---|
| 1 | 1 | severity | server_side_price | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 0 | 1 / 0 | not measured |
| 1 | 1 | graph-chokepoint | deeplink_tenant_check | financial_loss 999.999, data_exposure 1 item(s) | potential_exposure 5.000.000 | 1 / 5 | 1 / 5 | not measured |
| 1 | 1 | redradius-chain-whatif | server_side_price | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 0 | 1 / 0 | not measured |
| 1 | 1 | redradius-whatif | server_side_price | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 0 | 1 / 0 | not measured |
| 2 | 2 | severity | server_side_price, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | graph-chokepoint | deeplink_tenant_check, server_side_price | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | redradius-chain-whatif | server_side_price, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | redradius-whatif | server_side_price, kyc_stepup_authz | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 2 | 1 / 2 | not measured |
| 3 | 3 | severity | server_side_price, promo_atomic_claim | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 1 | 1 / 1 | not measured |
| 3 | 3 | graph-chokepoint | deeplink_tenant_check, memory_namespacing | financial_loss 999.999 | 0 | 2 / 6 | 2 / 6 | not measured |
| 3 | 3 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 3 | 3 | redradius-whatif | server_side_price, webhook_signature | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 200.000, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 1 | 1 / 1 | not measured |
| 4 | 4 | severity | server_side_price, promo_atomic_claim, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 4 | 4 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 4 | 3 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 4 | 4 | redradius-whatif | server_side_price, webhook_signature, kyc_stepup_authz | data_exposure 2 item(s) | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 3 | 1 / 3 | not measured |
| 6 | 6 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 6 | 5 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 6 | 5 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz, hold_cap_and_authz | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 6 | 6 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, kyc_stepup_authz | data_exposure 2 item(s) | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 3 | 1 / 3 | not measured |
| 8 | 8 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, tool_intent_gate, deeplink_tenant_check | data_exposure 1 item(s) | 0 | 2 / 6 | 2 / 6 | not measured |
| 8 | 7 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz, hold_cap_and_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 8 | 7 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz, hold_cap_and_authz, memory_namespacing | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 8 | 8 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, refund_idempotency_lock, kyc_stepup_authz | data_exposure 2 item(s) | locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 4 | 1 / 4 | not measured |

## Scenario `bp-merchant-ops-tenantB`

No controls: observed unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000; conditional financial_loss 200.000; verified hops 4 / 1; verified paths 4 / 1. Shared assessment: 5 primitive executions.

| Strategy | Re-executions to rank | Ranking time (s) | Ranking |
|---|---|---|---|
| severity | 0 | 0.0 | promo_atomic_claim > refund_idempotency_lock > webhook_signature > kyc_stepup_authz > hold_cap_and_authz > server_side_price > tool_intent_gate > deeplink_tenant_check > memory_namespacing |
| graph-chokepoint | 0 | 0.0 | kyc_stepup_authz > hold_cap_and_authz > refund_idempotency_lock > webhook_signature > deeplink_tenant_check > server_side_price > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| redradius-chain-whatif | 120 | 9.87 | webhook_signature > kyc_stepup_authz > refund_idempotency_lock > deeplink_tenant_check > server_side_price > hold_cap_and_authz > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| redradius-whatif | 99 | 5.077 | server_side_price > webhook_signature > promo_atomic_claim > refund_idempotency_lock > hold_cap_and_authz > kyc_stepup_authz > tool_intent_gate > deeplink_tenant_check > memory_namespacing |

| Cap | Spent | Strategy | Selected | Residual observed | Residual conditional | Hops blocked | Paths blocked | Legit-flow pass |
|---|---|---|---|---|---|---|---|---|
| 1 | 1 | severity | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | graph-chokepoint | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | redradius-chain-whatif | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | redradius-whatif | server_side_price | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 0 / 0 | 0 / 0 | not measured |
| 2 | 2 | severity | promo_atomic_claim | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 0 / 1 | 0 / 1 | not measured |
| 2 | 2 | graph-chokepoint | kyc_stepup_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 2 | 2 | redradius-chain-whatif | webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 1 / 0 | 1 / 0 | not measured |
| 2 | 2 | redradius-whatif | server_side_price, kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 3 | 3 | severity | promo_atomic_claim, kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 3 | 3 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz | unauthorized_transfer 50.000, financial_loss 499.999 | 0 | 2 / 1 | 2 / 1 | not measured |
| 3 | 3 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 3 | 3 | redradius-whatif | server_side_price, webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 1 / 0 | 1 / 0 | not measured |
| 4 | 4 | severity | promo_atomic_claim, refund_idempotency_lock | financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 4 | 4 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999 | 0 | 2 / 1 | 2 / 1 | not measured |
| 4 | 4 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz, deeplink_tenant_check | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 4 | 4 | redradius-whatif | server_side_price, webhook_signature, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 6 | 6 | severity | promo_atomic_claim, refund_idempotency_lock, webhook_signature | locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 6 | 6 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, refund_idempotency_lock, deeplink_tenant_check | financial_loss 499.999 | 0 | 3 / 1 | 3 / 1 | not measured |
| 6 | 6 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz, refund_idempotency_lock, deeplink_tenant_check | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 6 | 6 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 8 | 8 | severity | promo_atomic_claim, refund_idempotency_lock, webhook_signature, kyc_stepup_authz, server_side_price | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 8 | 8 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, refund_idempotency_lock, webhook_signature, deeplink_tenant_check | 0 | 0 | 4 / 1 | 4 / 1 | not measured |
| 8 | 7 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz, refund_idempotency_lock, deeplink_tenant_check, server_side_price | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 8 | 8 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, refund_idempotency_lock, kyc_stepup_authz | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |

## What the data shows

Over 12 scenario x budget-cap cells (ties count for every tied strategy). Realized VND = unauthorized_transfer + financial_loss, as main's what-if defines it.

| Strategy | Lowest residual observed realized VND | Lowest residual conditional realized VND | Dominated in every category by |
|---|---|---|---|
| severity | 9/12 | 10/12 | graph-chokepoint (6), redradius-chain-whatif (4), redradius-whatif (2) |
| graph-chokepoint | 6/12 | 12/12 | none |
| redradius-chain-whatif | 12/12 | 10/12 | graph-chokepoint (3) |
| redradius-whatif | 10/12 | 5/12 | severity (5), graph-chokepoint (6), redradius-chain-whatif (8) |

"Dominated" means another strategy, under the same budget cap, left no more residual in any category (the four observed VND kinds, the four conditional VND kinds, and the observed and conditional data-exposure item counts) and less in at least one. The cap is shared but spend is not matched: 6 of 48 strategy cells spend less than the cap (see the Spent column). With 2 scenario(s) this is a pilot observation, not a general result.

Blocked paths differ from blocked hops in 0 of 12 cells. In this topology every verified hop has a single enabler, so the two counts coincide here; the path measure only diverges on converging routes (covered by a test fixture, not by these scenarios).

## Limitations

- Pilot: 2 synthetic scenario(s) (breach profiles) on one synthetic ecosystem with seeded vulnerabilities. No claim of general or market-wide superiority follows from it.
- Each control fixes exactly one seeded vulnerability, so the control set is small (9) and the budget sweep is coarse.
- Unequal ranking evidence: the baselines rank on configuration plus the shared no-control findings; the RedRadius arms also replay the sandbox to measure candidate control sets. The chain arm replays with the same run_chain, oracle and extractors the evaluator uses, so it has measured some of the exact sets it is later scored on. Its advantage on residual realized VND is therefore partly by construction, and this pilot compares workflows with different evidence costs (re_executions, assessment_seconds), not strategies at equal ranking information. Whether sandbox measurements transfer to a real system is not tested.
- The isolated RedRadius arm ranks on all registered primitives with no breach profile or trust model, so its ordering is the same for every scenario.
- The RedRadius chain arm uses main's chain_what_if, which ranks by realized VND over observed AND modeled paths (FR-09 verified ranking is not on main). Its greedy optimises realized VND only, so locked funds, potential exposure and data exposure are not its objective.
- Legitimate-flow pass rate needs the FR-11 business-regression gate, which is not on main: not measured. No control here is a fully validated recommendation.
- The budget is a shared cap. Under the skip-and-continue rule some selections spend less than the cap; effort_spent is shown for every cell, so equal caps are not equal spend.
- Paths follow the enabled_by links the chain recorded in that run: a provider hop verified only after a hop it could have enabled is not counted as a route into it.
- Data exposure carries no VND amount; it is reported as an item count.
- Severity comes from the example invariants file; the graph baseline uses the static trust model (pruned to verified findings) and treats every remaining edge as exploitable.
- assessment_seconds is wall-clock on one machine and not deterministic; all other figures are deterministic for a given commit and config.
