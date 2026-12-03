# R0.7 control-prioritisation benchmark: pilot results

Run `R07-4753798aad9f-20261203T084757Z` at commit `6e4a449e6ff5`, config hash `4753798aad9f`. Full data: `results.json`.

**Status: pilot.** Two synthetic scenarios on one synthetic ecosystem. These figures describe this sandbox only; they do not show that any strategy is better in general.

## Setup

- Control set (shared): deeplink_tenant_check, hold_cap_and_authz, kyc_stepup_authz, memory_namespacing, promo_atomic_claim, refund_idempotency_lock, server_side_price, tool_intent_gate, webhook_signature
- Effort points: deeplink_tenant_check=1, hold_cap_and_authz=2, kyc_stepup_authz=1, memory_namespacing=2, promo_atomic_claim=2, refund_idempotency_lock=2, server_side_price=1, tool_intent_gate=2, webhook_signature=2
- Budgets (effort points): 1, 2, 3, 4, 6, 8
- Budget rule: walk the strategy's ordering; take a control if it fits the remaining budget, otherwise skip it and continue (select_within_budget)
- Evaluator: the same chain re-execution with the selected controls; Policy Oracle verdicts + observed financial impact (evidence policy shared by all arms)
- Legitimate-flow pass rate: **not measured** (needs FR-11).

Amounts are VND observed in the synthetic sandbox. *Observed* and *conditional* (modeled-path) exposure are listed separately and never added together.

## Scenario `bp-junior-miniapp-dev`

No controls: observed financial_loss 999.999; conditional unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000; 9 verified hops.

| Strategy | Re-executions | Ranking time (s) | Ranking |
|---|---|---|---|
| severity | 0 | 0.0 | server_side_price > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature > deeplink_tenant_check > kyc_stepup_authz > hold_cap_and_authz > memory_namespacing |
| graph-chokepoint | 0 | 0.0 | deeplink_tenant_check > memory_namespacing > server_side_price > kyc_stepup_authz > hold_cap_and_authz > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| redradius-chain-whatif | 153 | 7.216 | server_side_price > deeplink_tenant_check > kyc_stepup_authz > hold_cap_and_authz > memory_namespacing > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature |
| redradius-whatif | 99 | 5.064 | server_side_price > webhook_signature > promo_atomic_claim > refund_idempotency_lock > hold_cap_and_authz > kyc_stepup_authz > tool_intent_gate > deeplink_tenant_check > memory_namespacing |

| Budget | Strategy | Selected | Residual observed | Residual conditional | Paths blocked | Legit-flow pass |
|---|---|---|---|---|---|---|
| 1 | severity | server_side_price | 0 | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 | not measured |
| 1 | graph-chokepoint | deeplink_tenant_check | financial_loss 999.999 | potential_exposure 5.000.000 | 6 | not measured |
| 1 | redradius-chain-whatif | server_side_price | 0 | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 | not measured |
| 1 | redradius-whatif | server_side_price | 0 | unauthorized_transfer 50.000, financial_loss 699.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 1 | not measured |
| 2 | severity | server_side_price, deeplink_tenant_check | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 2 | graph-chokepoint | deeplink_tenant_check, server_side_price | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 2 | redradius-chain-whatif | server_side_price, deeplink_tenant_check | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 2 | redradius-whatif | server_side_price, kyc_stepup_authz | 0 | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 5.000.000 | 3 | not measured |
| 3 | severity | server_side_price, promo_atomic_claim | 0 | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 23.000.000 | 2 | not measured |
| 3 | graph-chokepoint | deeplink_tenant_check, memory_namespacing | financial_loss 999.999 | 0 | 8 | not measured |
| 3 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 3 | redradius-whatif | server_side_price, webhook_signature | 0 | unauthorized_transfer 50.000, financial_loss 200.000, locked_funds 1.000.000, potential_exposure 23.000.000 | 2 | not measured |
| 4 | severity | server_side_price, promo_atomic_claim, deeplink_tenant_check | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 4 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price | 0 | 0 | 9 | not measured |
| 4 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 4 | redradius-whatif | server_side_price, webhook_signature, kyc_stepup_authz | 0 | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 5.000.000 | 4 | not measured |
| 6 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, deeplink_tenant_check | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 6 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz | 0 | 0 | 9 | not measured |
| 6 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz, hold_cap_and_authz | 0 | potential_exposure 5.000.000 | 7 | not measured |
| 6 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, kyc_stepup_authz | 0 | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 5.000.000 | 4 | not measured |
| 8 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, tool_intent_gate, deeplink_tenant_check | 0 | 0 | 8 | not measured |
| 8 | graph-chokepoint | deeplink_tenant_check, memory_namespacing, server_side_price, kyc_stepup_authz, hold_cap_and_authz | 0 | 0 | 9 | not measured |
| 8 | redradius-chain-whatif | server_side_price, deeplink_tenant_check, kyc_stepup_authz, hold_cap_and_authz, memory_namespacing | 0 | 0 | 9 | not measured |
| 8 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, refund_idempotency_lock, kyc_stepup_authz | 0 | locked_funds 1.000.000, potential_exposure 5.000.000 | 5 | not measured |

## Scenario `bp-merchant-ops-tenantB`

No controls: observed unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000; conditional financial_loss 200.000; 5 verified hops.

| Strategy | Re-executions | Ranking time (s) | Ranking |
|---|---|---|---|
| severity | 0 | 0.0 | server_side_price > promo_atomic_claim > refund_idempotency_lock > tool_intent_gate > webhook_signature > deeplink_tenant_check > kyc_stepup_authz > hold_cap_and_authz > memory_namespacing |
| graph-chokepoint | 0 | 0.0 | kyc_stepup_authz > hold_cap_and_authz > refund_idempotency_lock > webhook_signature > deeplink_tenant_check > server_side_price > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| redradius-chain-whatif | 120 | 9.331 | webhook_signature > kyc_stepup_authz > refund_idempotency_lock > deeplink_tenant_check > server_side_price > hold_cap_and_authz > memory_namespacing > promo_atomic_claim > tool_intent_gate |
| redradius-whatif | 99 | 5.057 | server_side_price > webhook_signature > promo_atomic_claim > refund_idempotency_lock > hold_cap_and_authz > kyc_stepup_authz > tool_intent_gate > deeplink_tenant_check > memory_namespacing |

| Budget | Strategy | Selected | Residual observed | Residual conditional | Paths blocked | Legit-flow pass |
|---|---|---|---|---|---|---|
| 1 | severity | server_side_price | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 0 | not measured |
| 1 | graph-chokepoint | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 2 | not measured |
| 1 | redradius-chain-whatif | kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 2 | not measured |
| 1 | redradius-whatif | server_side_price | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 0 | not measured |
| 2 | severity | server_side_price, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 0 | not measured |
| 2 | graph-chokepoint | kyc_stepup_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 2 | not measured |
| 2 | redradius-chain-whatif | webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 1 | not measured |
| 2 | redradius-whatif | server_side_price, kyc_stepup_authz | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000 | 0 | 2 | not measured |
| 3 | severity | server_side_price, promo_atomic_claim | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 1 | not measured |
| 3 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz | unauthorized_transfer 50.000, financial_loss 499.999 | 0 | 3 | not measured |
| 3 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 3 | not measured |
| 3 | redradius-whatif | server_side_price, webhook_signature | unauthorized_transfer 50.000, locked_funds 1.000.000, potential_exposure 18.000.000 | financial_loss 200.000 | 1 | not measured |
| 4 | severity | server_side_price, promo_atomic_claim, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 1 | not measured |
| 4 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, deeplink_tenant_check | unauthorized_transfer 50.000, financial_loss 499.999 | 0 | 3 | not measured |
| 4 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz, deeplink_tenant_check | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 3 | not measured |
| 4 | redradius-whatif | server_side_price, webhook_signature, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 3 | not measured |
| 6 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, deeplink_tenant_check | financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 2 | not measured |
| 6 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, refund_idempotency_lock, deeplink_tenant_check | financial_loss 499.999 | 0 | 4 | not measured |
| 6 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz, refund_idempotency_lock, deeplink_tenant_check | locked_funds 1.000.000 | 0 | 4 | not measured |
| 6 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, kyc_stepup_authz | unauthorized_transfer 50.000, locked_funds 1.000.000 | 0 | 3 | not measured |
| 8 | severity | server_side_price, promo_atomic_claim, refund_idempotency_lock, tool_intent_gate, deeplink_tenant_check | financial_loss 499.999, locked_funds 1.000.000, potential_exposure 18.000.000 | 0 | 2 | not measured |
| 8 | graph-chokepoint | kyc_stepup_authz, hold_cap_and_authz, refund_idempotency_lock, webhook_signature, deeplink_tenant_check | 0 | 0 | 5 | not measured |
| 8 | redradius-chain-whatif | webhook_signature, kyc_stepup_authz, refund_idempotency_lock, deeplink_tenant_check, server_side_price | locked_funds 1.000.000 | 0 | 4 | not measured |
| 8 | redradius-whatif | server_side_price, webhook_signature, promo_atomic_claim, refund_idempotency_lock, kyc_stepup_authz | locked_funds 1.000.000 | 0 | 4 | not measured |

## What the data shows

Over 12 scenario x budget cells (ties count for every tied strategy). Realized VND = unauthorized_transfer + financial_loss, as main's what-if defines it.

| Strategy | Lowest residual observed realized VND | Lowest residual conditional realized VND | Dominated in every category by |
|---|---|---|---|
| severity | 7/12 | 8/12 | graph-chokepoint (8), redradius-chain-whatif (7), redradius-whatif (4) |
| graph-chokepoint | 6/12 | 12/12 | none |
| redradius-chain-whatif | 12/12 | 10/12 | graph-chokepoint (3) |
| redradius-whatif | 10/12 | 5/12 | severity (4), graph-chokepoint (6), redradius-chain-whatif (8) |

"Dominated" means another strategy left no more exposure in any observed or conditional category and less in at least one, at the same budget. With two scenarios this is a pilot observation, not a general result.

## Limitations

- Pilot: 2 synthetic scenarios (breach profiles) on one synthetic ecosystem with seeded vulnerabilities. No claim of general or market-wide superiority follows from it.
- Each control fixes exactly one seeded vulnerability, so the control set is small (9) and the budget sweep is coarse.
- The RedRadius arms measure in the same deterministic sandbox and with the same oracle the evaluator uses. Their advantage on residual realized VND is therefore partly by construction; the price is shown as re_executions and assessment_seconds. Whether sandbox measurements transfer to a real system is not tested here.
- The RedRadius chain arm uses main's chain_what_if, which ranks by realized VND over observed AND modeled paths (FR-09 verified ranking is not on main). Its greedy optimises realized VND only, so locked funds and potential exposure are not its objective.
- Legitimate-flow pass rate needs the FR-11 business-regression gate, which is not on main: not measured. No control here is a fully validated recommendation.
- Data exposure carries no VND amount; it is reported as an item count.
- Severity comes from the example invariants file; the graph baseline uses the static trust model and treats every edge as exploitable.
- assessment_seconds is wall-clock on one machine and not deterministic; all other figures are deterministic for a given commit and config.
