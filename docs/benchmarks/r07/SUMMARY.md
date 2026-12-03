# R0.7 control-prioritisation benchmark: pilot results

Run `R07-67c962d3cb1a-20261203T141207Z` at commit `599dfa395637`, config hash `67c962d3cb1a`. Full data: `results.json`.

**Status: pilot.** 2 synthetic scenario(s) on one synthetic ecosystem. These figures describe this sandbox only; they do not show that any strategy is better in general.

## Setup

- Control set (shared): deeplink_tenant_check, memory_namespacing, tool_intent_gate, server_side_price, webhook_signature, kyc_stepup_authz, promo_atomic_claim, refund_idempotency_lock, hold_cap_and_authz
- Effort points: deeplink_tenant_check=1, memory_namespacing=2, tool_intent_gate=2, server_side_price=1, webhook_signature=2, kyc_stepup_authz=1, promo_atomic_claim=2, refund_idempotency_lock=2, hold_cap_and_authz=2
- Budget caps (effort points): 1, 2, 3, 4, 6, 8
- Budget rule: the budget is a shared CAP: walk the strategy's ordering; take a control if it fits the remaining cap, otherwise skip it and continue (select_within_budget). Actual spend can be below the cap and is reported per cell as effort_spent / unspent.
- Shared assessment: one no-control chain run per scenario; its verified hops are given to every strategy as findings (common scenario evidence). Its primitive executions are reported once per scenario, not per arm.
- Evaluator and evidence policy: the evaluator scores every arm's selection with the same chain re-execution, playbook registry invariant targets (config/playbooks/registry.yaml), Policy Oracle verdicts and the registered financial impact extractors. This is the shared evidence policy; whether a strategy also uses it to RANK is declared per arm in inputs.sandbox_replay and inputs.evaluator_overlap.
- Evidence groups: static: no sandbox runs to rank. chain-replay: re-executes the scenario's chain for candidate control sets with the evaluator's own run_chain and oracle (severity-replay, graph-replay and redradius-chain-whatif share this channel AND main's chain_what_if search, tie-break and stopping rule (see each arm's 'search'); they differ only in objective). isolated-replay: re-executes primitives one by one, outside the chain.
- Legitimate-flow pass rate: **not measured** (needs FR-11).

Amounts are VND observed in the synthetic sandbox. *Observed* and *conditional* (modeled-path) exposure are listed separately and never added together. Data exposure has no amount and is shown as an item count. Blocked hops and blocked routes are shown as observed / conditional; a route is a capability-complete prerequisite set (see metric_definitions in results.json).

## What each strategy ranks on

| Strategy | Evidence group | Ranking inputs | Sandbox replay to rank | Scenario-scoped | Overlap with the evaluator |
|---|---|---|---|---|---|
| severity | static | control set and effort points (ecosystem model); control -> primitive it fixes and the invariant it protects (control plane metadata); invariant severity (config/invariants); shared no-control assessment findings: the hops the no-control chain run verified (common scenario evidence, given to every arm); used only to put controls for verified findings first | none | True | none: ranks without executing anything; the shared findings come from the same no-control run every arm can read |
| graph-chokepoint | static | ecosystem trust model: requires/grants per primitive (observed and modeled edges treated alike); breach profile start capabilities; control set and effort points (ecosystem model); control -> primitive it fixes (control plane metadata); shared no-control assessment findings: the hops the no-control chain run verified (common scenario evidence, given to every arm); primitives it did not verify are dropped from the graph | none | True | none: static graph computation; no money, no counterfactual runs |
| severity-replay | chain-replay | ecosystem trust model: requires/grants per primitive; breach profile start capabilities; control set and effort points (ecosystem model); control plane: which control fixes which primitive, and the ability to enable it; registered primitive executors (minired.attacks.ATTACKS); playbook registry invariant targets and Policy Oracle verdicts (which hops verify, which invariants they violate); invariant severity (config/invariants) | yes, the same as redradius-chain-whatif: re-executes the whole chain for the no-control set and for chosen+[c] at every greedy step | True | high, same as redradius-chain-whatif: it scores candidate sets with the same run_chain and oracle the evaluator uses, so every greedy prefix of its ranking is a set it has measured exactly. run_chain also computes financial impact; this arm does not read it. |
| graph-replay | chain-replay | ecosystem trust model: requires/grants per primitive; breach profile start capabilities; control set and effort points (ecosystem model); control plane: which control fixes which primitive, and the ability to enable it; registered primitive executors (minired.attacks.ATTACKS); playbook registry invariant targets and Policy Oracle verdicts (which hops verify, which invariants they violate) | yes, the same as redradius-chain-whatif: re-executes the whole chain for the no-control set and for chosen+[c] at every greedy step | True | high, same as redradius-chain-whatif: it scores candidate sets with the same run_chain and oracle the evaluator uses, so every greedy prefix of its ranking is a set it has measured exactly. run_chain also computes financial impact; this arm does not read it. |
| redradius-chain-whatif | chain-replay | ecosystem trust model: requires/grants/grant_basis per primitive; breach profile start capabilities; control set and effort points (ecosystem model); control plane: which control fixes which primitive, and the ability to enable it; registered primitive executors (minired.attacks.ATTACKS); playbook registry invariant targets (config/playbooks/registry.yaml), Policy Oracle verdicts and the registered financial impact extractors | yes: re-executes the whole chain for the no-control set and, at every greedy step, for chosen+[c] for each remaining control c | True | high: it scores candidate sets with the same run_chain, oracle and extractors the evaluator uses. Every greedy prefix of its ranking is a control set it has already measured exactly as the evaluator will, so where a budget selection equals a prefix it ranked on the evaluator's own measurement. |
| redradius-whatif | isolated-replay | every registered primitive (minired.attacks.ATTACKS, P1-P9), whatever the scenario; control set (the shared one) and the control plane: which control fixes which primitive, and the ability to enable it; playbook registry invariant targets (config/playbooks/registry.yaml), Policy Oracle verdicts and the registered financial impact extractors | yes: runs each primitive in isolation (sandbox reset per primitive) with no controls, once per control, and once with all controls | False | partial: same oracle and extractors as the evaluator, but on isolated primitives with no breach profile or trust model; it never scores a chained control set. It does not read effort points. |

## Scenario `bp-junior-miniapp-dev`

No controls: observed financial_loss 999.999, data_exposure 2 item(s); conditional unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000; verified hops 3 / 6; verified routes 3 / 6. Shared assessment: 20 primitive executions.

| Strategy | Evidence group | Primitive executions to rank | Chained counterfactual evaluations | Cells with a pre-measured selection | Ranking time (s) | Ranking |
|---|---|---|---|---|---|---|
| severity | static | 0 | 0 | 0/6 | 0.0 | server_side_price > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature > deeplink_tenant_check > kyc_stepup_authz > hold_cap_and_authz > memory_namespacing |
| graph-chokepoint | static | 0 | 0 | 0/6 | 0.0 | deeplink_tenant_check > memory_namespacing > server_side_price > kyc_stepup_authz > hold_cap_and_authz > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| severity-replay | chain-replay | 297 | 25 | 4/6 | 11.419 | deeplink_tenant_check > server_side_price > memory_namespacing > kyc_stepup_authz > hold_cap_and_authz > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| graph-replay | chain-replay | 266 | 25 | 4/6 | 10.409 | deeplink_tenant_check > memory_namespacing > server_side_price > kyc_stepup_authz > hold_cap_and_authz > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| redradius-chain-whatif | chain-replay | 187 | 11 | 1/6 | 10.749 | server_side_price > deeplink_tenant_check > kyc_stepup_authz > hold_cap_and_authz > memory_namespacing > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| redradius-whatif | isolated-replay | 99 | 0 | 0/6 | 6.39 | server_side_price > webhook_signature > promo_atomic_claim > refund_idempotency_lock > hold_cap_and_authz > kyc_stepup_authz > tool_intent_gate > deeplink_tenant_check > memory_namespacing |

| Cap | Spent | Strategy | Selected | Residual observed | Residual conditional | Hops blocked | Routes blocked | Legit-flow pass |
|---|---|---|---|---|---|---|---|---|
| 1 | 1 | severity | server_side_price | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 0 | 1 / 0 | not measured |
| 1 | 1 | graph-chokepoint | deeplink_tenant_check | financial_loss 999.999, data_exposure 1 item(s) | potential_exposure 5.000.000 | 1 / 5 | 1 / 5 | not measured |
| 1 | 1 | severity-replay | deeplink_tenant_check | financial_loss 999.999, data_exposure 1 item(s) | potential_exposure 5.000.000 | 1 / 5 | 1 / 5 | not measured |
| 1 | 1 | graph-replay | deeplink_tenant_check | financial_loss 999.999, data_exposure 1 item(s) | potential_exposure 5.000.000 | 1 / 5 | 1 / 5 | not measured |
| 1 | 1 | redradius-chain-whatif | server_side_price | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 0 | 1 / 0 | not measured |
| 1 | 1 | redradius-whatif | server_side_price | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 0 | 1 / 0 | not measured |
| 2 | 2 | severity | server_side_price, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | graph-chokepoint | deeplink_tenant_check, server_side_price | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | severity-replay | deeplink_tenant_check, server_side_price | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | graph-replay | deeplink_tenant_check, server_side_price | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | redradius-chain-whatif | server_side_price, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 2 | 2 | redradius-whatif | server_side_price, kyc_stepup_authz | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 2 | 1 / 2 | not measured |
| 3 | 3 | severity | server_side_price, promo_atomic_claim | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 1 | 1 / 1 | not measured |
| 3 | 3 | graph-chokepoint | deeplink_tenant_check, memory_namespacing | financial_loss 999.999 | 0 | 2 / 6 | 2 / 6 | not measured |
| 3 | 3 | severity-replay | deeplink_tenant_check, server_side_price, kyc_stepup_authz | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 3 | 3 | graph-replay | deeplink_tenant_check, memory_namespacing | financial_loss 999.999 | 0 | 2 / 6 | 2 / 6 | not measured |
| 3 | 3 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 3 | 3 | redradius-whatif | server_side_price, webhook_signature | data_exposure 2 item(s) | unauthorized_transfer 50.000, financial_loss 200.000, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 / 1 | 1 / 1 | not measured |
| 4 | 4 | severity | server_side_price, promo_atomic_claim, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 4 | 4 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 4 | 4 | severity-replay | deeplink_tenant_check, server_side_price, memory_namespacing | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 4 | 4 | graph-replay | deeplink_tenant_check, memory_namespacing, server_side_price | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 4 | 3 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 4 | 4 | redradius-whatif | server_side_price, webhook_signature, kyc_stepup_authz | data_exposure 2 item(s) | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 3 | 1 / 3 | not measured |
| 6 | 6 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, deeplink_tenant_check | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 6 | 5 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 6 | 5 | severity-replay | deeplink_tenant_check, server_side_price, memory_namespacing, kyc_stepup_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 6 | 5 | graph-replay | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 6 | 5 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz, hold_cap_and_authz | data_exposure 1 item(s) | potential_exposure 5.000.000 | 2 / 5 | 2 / 5 | not measured |
| 6 | 6 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, kyc_stepup_authz | data_exposure 2 item(s) | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 3 | 1 / 3 | not measured |
| 8 | 8 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, tool_intent_gate, deeplink_tenant_check | data_exposure 1 item(s) | 0 | 2 / 6 | 2 / 6 | not measured |
| 8 | 7 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz, hold_cap_and_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 8 | 7 | severity-replay | deeplink_tenant_check, server_side_price, memory_namespacing, kyc_stepup_authz, hold_cap_and_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 8 | 7 | graph-replay | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz, hold_cap_and_authz | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 8 | 7 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz, hold_cap_and_authz, memory_namespacing | 0 | 0 | 3 / 6 | 3 / 6 | not measured |
| 8 | 8 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, refund_idempotency_lock, kyc_stepup_authz | data_exposure 2 item(s) | locked_funds 1.000.000, potential_exposure 5.000.000 | 1 / 4 | 1 / 4 | not measured |

## Scenario `bp-merchant-ops-tenantB`

No controls: observed unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000; conditional financial_loss 200.000; verified hops 4 / 1; verified routes 4 / 1. Shared assessment: 12 primitive executions.

| Strategy | Evidence group | Primitive executions to rank | Chained counterfactual evaluations | Cells with a pre-measured selection | Ranking time (s) | Ranking |
|---|---|---|---|---|---|---|
| severity | static | 0 | 0 | 0/6 | 0.0 | promo_atomic_claim > refund_idempotency_lock > webhook_signature > kyc_stepup_authz > hold_cap_and_authz > server_side_price > tool_intent_gate > deeplink_tenant_check > memory_namespacing |
| graph-chokepoint | static | 0 | 0 | 0/6 | 0.0 | kyc_stepup_authz > hold_cap_and_authz > refund_idempotency_lock > webhook_signature > deeplink_tenant_check > server_side_price > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| severity-replay | chain-replay | 194 | 31 | 5/6 | 15.641 | kyc_stepup_authz > webhook_signature > refund_idempotency_lock > hold_cap_and_authz > deeplink_tenant_check > server_side_price > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| graph-replay | chain-replay | 194 | 31 | 5/6 | 15.732 | kyc_stepup_authz > webhook_signature > refund_idempotency_lock > hold_cap_and_authz > deeplink_tenant_check > server_side_price > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| redradius-chain-whatif | chain-replay | 200 | 19 | 4/6 | 19.788 | webhook_signature > refund_idempotency_lock > kyc_stepup_authz > deeplink_tenant_check > server_side_price > hold_cap_and_authz > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| redradius-whatif | isolated-replay | 99 | 0 | 0/6 | 6.375 | server_side_price > webhook_signature > promo_atomic_claim > refund_idempotency_lock > hold_cap_and_authz > kyc_stepup_authz > tool_intent_gate > deeplink_tenant_check > memory_namespacing |

| Cap | Spent | Strategy | Selected | Residual observed | Residual conditional | Hops blocked | Routes blocked | Legit-flow pass |
|---|---|---|---|---|---|---|---|---|
| 1 | 1 | severity | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | graph-chokepoint | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | severity-replay | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | graph-replay | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | redradius-chain-whatif | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 1 | 1 | redradius-whatif | server_side_price | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 0 / 0 | 0 / 0 | not measured |
| 2 | 2 | severity | promo_atomic_claim | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 0 / 1 | 0 / 1 | not measured |
| 2 | 2 | graph-chokepoint | kyc_stepup_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 2 | 2 | severity-replay | kyc_stepup_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 2 | 2 | graph-replay | kyc_stepup_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 2 | 2 | redradius-chain-whatif | webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 1 / 0 | 1 / 0 | not measured |
| 2 | 2 | redradius-whatif | server_side_price, kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 3 | 3 | severity | promo_atomic_claim, kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 3 | 3 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz | unauthorized_transfer 50.000, financial_loss 499.999 | 0 | 2 / 1 | 2 / 1 | not measured |
| 3 | 3 | severity-replay | kyc_stepup_authz, webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 3 | 3 | graph-replay | kyc_stepup_authz, webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 3 | 3 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 3 | 3 | redradius-whatif | server_side_price, webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 1 / 0 | 1 / 0 | not measured |
| 4 | 4 | severity | promo_atomic_claim, refund_idempotency_lock | financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 1 / 1 | 1 / 1 | not measured |
| 4 | 4 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999 | 0 | 2 / 1 | 2 / 1 | not measured |
| 4 | 4 | severity-replay | kyc_stepup_authz, webhook_signature, deeplink_tenant_check | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 4 | 4 | graph-replay | kyc_stepup_authz, webhook_signature, deeplink_tenant_check | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 4 | 4 | redradius-chain-whatif | webhook_signature, refund_idempotency_lock | locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 2 / 0 | 2 / 0 | not measured |
| 4 | 4 | redradius-whatif | server_side_price, webhook_signature, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 6 | 6 | severity | promo_atomic_claim, refund_idempotency_lock, webhook_signature | locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 6 | 6 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, refund_idempotency_lock, deeplink_tenant_check | financial_loss 499.999 | 0 | 3 / 1 | 3 / 1 | not measured |
| 6 | 6 | severity-replay | kyc_stepup_authz, webhook_signature, refund_idempotency_lock, deeplink_tenant_check | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 6 | 6 | graph-replay | kyc_stepup_authz, webhook_signature, refund_idempotency_lock, deeplink_tenant_check | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 6 | 6 | redradius-chain-whatif | webhook_signature, refund_idempotency_lock, kyc_stepup_authz, deeplink_tenant_check | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 6 | 6 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 2 / 1 | 2 / 1 | not measured |
| 8 | 8 | severity | promo_atomic_claim, refund_idempotency_lock, webhook_signature, kyc_stepup_authz, server_side_price | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 8 | 8 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, refund_idempotency_lock, webhook_signature, deeplink_tenant_check | 0 | 0 | 4 / 1 | 4 / 1 | not measured |
| 8 | 8 | severity-replay | kyc_stepup_authz, webhook_signature, refund_idempotency_lock, hold_cap_and_authz, deeplink_tenant_check | 0 | 0 | 4 / 1 | 4 / 1 | not measured |
| 8 | 8 | graph-replay | kyc_stepup_authz, webhook_signature, refund_idempotency_lock, hold_cap_and_authz, deeplink_tenant_check | 0 | 0 | 4 / 1 | 4 / 1 | not measured |
| 8 | 7 | redradius-chain-whatif | webhook_signature, refund_idempotency_lock, kyc_stepup_authz, deeplink_tenant_check, server_side_price | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |
| 8 | 8 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, refund_idempotency_lock, kyc_stepup_authz | locked_funds 1.000.000 | 0 | 3 / 1 | 3 / 1 | not measured |

## What the data shows

### All arms, 12 scenario x budget-cap cells

Ties count for every tied strategy. Realized VND = unauthorized_transfer + financial_loss, as main's what-if defines it. Arms in different evidence groups acquire different ranking evidence (see the evidence columns above), so this table compares workflows, not objectives at equal information.

| Strategy | Lowest residual observed realized VND | Lowest residual conditional realized VND | Dominated in every category by |
|---|---|---|---|
| severity | 9/12 | 10/12 | graph-chokepoint (6), severity-replay (8), graph-replay (7), redradius-chain-whatif (4), redradius-whatif (2) |
| graph-chokepoint | 6/12 | 12/12 | none |
| severity-replay | 9/12 | 12/12 | none |
| graph-replay | 8/12 | 12/12 | none |
| redradius-chain-whatif | 12/12 | 9/12 | graph-chokepoint (3), severity-replay (3), graph-replay (3) |
| redradius-whatif | 9/12 | 5/12 | severity (5), graph-chokepoint (6), severity-replay (9), graph-replay (8), redradius-chain-whatif (8) |

### Matched evidence: chain-replay arms only

severity-replay, graph-replay, redradius-chain-whatif rank with the same evidence channel (chained counterfactual re-execution with the evaluator's run_chain and oracle) and DIFFERENT search rules, so they differ in objective and in search: severity-replay: pre-FR-09 main chain_what_if greedy (kept by the replay arms): candidates in the ecosystem's declared control order; per sweep re-execute the chain for chosen+[c] for every remaining control; key (objective reduction per effort point, reduction, verified hops cut), larger wins, earlier candidate keeps a tie; only a positive reduction qualifies; stop when none qualifies or the objective reaches zero after a pick; unpicked controls appended by effort, then id; graph-replay: pre-FR-09 main chain_what_if greedy (kept by the replay arms): candidates in the ecosystem's declared control order; per sweep re-execute the chain for chosen+[c] for every remaining control; key (objective reduction per effort point, reduction, verified hops cut), larger wins, earlier candidate keeps a tie; only a positive reduction qualifies; stop when none qualifies or the objective reaches zero after a pick; unpicked controls appended by effort, then id; redradius-chain-whatif: FR-09 chain_what_if: business-regression gate first (a control that breaks a legitimate operation is never ranked); then the Verified Exposure Ranking (greedy over observed-path realized VND, attributed per hop; key (reduction per effort point, reduction, own-class hops credited), earlier candidate keeps a tie), then Conditional Exposure Ranking picks not already taken; unpicked controls appended by effort, then id. The number of chained evaluations still differs by arm, because each objective stops the greedy at a different point. This compares prioritisation objectives under one evidence policy; it is still not a hold-out test, since each arm has measured some of the sets it is scored on.

| Strategy | Lowest residual observed realized VND | Lowest residual conditional realized VND | Dominated in every category by |
|---|---|---|---|
| severity-replay | 9/12 | 12/12 | none |
| graph-replay | 8/12 | 12/12 | none |
| redradius-chain-whatif | 12/12 | 9/12 | severity-replay (3), graph-replay (3) |

### Notes

- "Dominated" means another strategy, under the same budget cap, left no more residual in any category (the four observed VND kinds, the four conditional VND kinds, and the observed and conditional data-exposure item counts) and less in at least one.
- The cap is shared but spend is not matched: 10 of 72 strategy cells spend less than the cap (see the Spent column).
- Blocked routes differ in count from blocked hops in 0 of the 72 strategy cells where routes were measured. In the no-control runs of the 2 scenario(s) with measured routes, 0 verified hop(s) have more than one route.
- With 2 scenario(s) this is a pilot observation, not a general result.

## Limitations

- Pilot: 2 synthetic scenario(s) (breach profiles) on one synthetic ecosystem with seeded vulnerabilities. No claim of general or market-wide superiority follows from it.
- Each control fixes exactly one seeded vulnerability, so the control set is small (9) and the budget sweep is coarse.
- Ranking evidence differs by group and is quantified per arm (ranking_evidence). The static baselines rank on configuration plus the shared no-control findings. The chain-replay arms (severity-replay, graph-replay, redradius-chain-whatif) re-execute candidate control sets with the evaluator's own run_chain and oracle, so they have measured some of the exact sets they are later scored on (selection_pre_measured). Comparisons ACROSS groups compare workflows with different evidence costs, not objectives at equal information; only the matched-evidence table compares objectives under one evidence channel. Even there, a deterministic sandbox gives no independent hold-out: the evaluator re-measures sets the arms already measured. Whether sandbox measurements transfer to a real system is not tested.
- The isolated RedRadius arm ranks on all registered primitives with no breach profile or trust model, so its ordering is the same for every scenario.
- The RedRadius chain arm uses main's chain_what_if (FR-09): its verified ranking (observed-path realized VND) first, then its conditional ranking (modeled-path realized VND). It optimises realized VND only, so locked funds, potential exposure and data exposure are not its objective. Its search rule differs from the replay arms', which keep the pre-FR-09 greedy.
- Legitimate-flow pass rate is not measured: the benchmark does not run the FR-11 business-regression checks on each selection (only the RedRadius chain arm applies them, to rank). No control here is a fully validated recommendation.
- The budget is a shared cap. Under the skip-and-continue rule some selections spend less than the cap; effort_spent is shown for every cell, so equal caps are not equal spend.
- Routes are judged on the trust-model edges of the hops each run verified; they show which prerequisite sets were available, not which one an attacker used. The observed/conditional VND split follows the same route classes (chain.py's run-order attribution is used only for unverified hops, and for everything when routes are not measured); hops where the two attributions differ are listed (hop_class_differs_from_chain_attribution).
- Static graph and severity-replay / graph-replay greedy orders are reasonable comparators with no optimality guarantee (the replay arms deliberately copy main's greedy rule, so they share its weaknesses, e.g. stopping when no single control reduces the objective); the whole-order budget rule can spend a leftover cap on a control with no relevance to the scenario.
- Data exposure carries no VND amount; it is reported as an item count.
- Severity comes from the example invariants file; the graph baseline uses the static trust model (pruned to verified findings) and treats every remaining edge as exploitable.
- assessment_seconds is wall-clock on one machine and not deterministic; all other figures are deterministic for a given commit and config.
