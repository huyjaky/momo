# Product Scope and Requirements

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

> Requirement IDs are stable and may be referenced by task specs. While this file is not
> `Status: APPROVED`, the ledger refuses product tasks that reference it (`rr ready` → BLOCKED).
> "Impl." summarises **reported** state (A16.3, based on a report of `main@c936920`) plus the
> coordinator's repository spot-checks marked "repo". Neither is a reviewer verification.
> Full mapping: [TRACEABILITY.md](TRACEABILITY.md).

## 1. In scope: core capabilities

| ID | Capability | Status | Sources |
|---|---|---|---|
| CAP-1 | **Post-compromise (assume-breach) assessment.** Start from an assumed compromised identity or component. Phishing is assumed, never performed | PROPOSED | A1.4; A5.1; R1 §3.1 |
| CAP-2 | **Cross-system exposure assessment / lateral movement.** AI forms hypotheses; execution evidence verifies them across trust boundaries | PROPOSED | A1.4; A5.1; A16.3 §3.2 |
| CAP-3 | **Financial blast radius analysis.** Verified financial impact by category and affected entities | PROPOSED; USP candidate | A1.4; A5.1; A7.1 (subsystem 04) |
| CAP-4 | **Counterfactual remediation analysis.** Compare controls by re-execution and measure residual exposure | PROPOSED; USP candidate | A3.3; A5.1; A7.1 (subsystem 05) |
| CAP-5 | **AI ecosystem reasoning.** AI helps model a new ecosystem and generate exposure hypotheses, under human review | PROPOSED (added after reviewing Claude's proposal) | A14.4 §4; R1 §5.2; A16.3 §4.1 |

## 2. Functional requirements

| ID | Requirement | Status | Sources | Impl. (reported / repo) |
|---|---|---|---|---|
| FR-01 | Assessment starts from a breach profile (assumed compromised identity). Reachability follows that profile | PROPOSED | A1.4; A14.4 §1; A16.3 §1 | Built (A16.3) |
| FR-02 | Ecosystem trust model: identities, permissions, services, financial assets, trust relationships, with `requires` / `grants` and per-relationship provenance (`grant_basis` observed / modeled) | PROPOSED | A7.1; A14.4 §2; R1 §6.1; A16.3 §6 | Implemented; provenance and verification status to add (A16.3 §6). repo: `src/minired/ecosystem.py` |
| FR-03 | Exposure assessment composes reusable primitives (P1–P9) on one shared state. Each step is labelled reachable / blocked / unreachable / untested | PROPOSED | A7.1; R1 §3.2; A16.3 §2 | Implemented (A16.3). repo: `src/minired/chain.py` |
| FR-04 | Every violation and financial consequence is adjudicated by deterministic code (Policy Oracle / Impact Verifier). The LLM never certifies a finding, an amount, or a fix | PROPOSED | A6.1 §5; A10.3 §4; R1 §3.3 | Implemented (A16.3) |
| FR-05 | Financial impact is extracted per category: unauthorized transfer, financial loss, locked funds, potential exposure. Categories are reported separately and locked/potential amounts are never added to realized loss | PROPOSED | A1.4; R1 §6.1, §7; A16.3 §3.3 | Implemented; correctness unverified (A16.3 §3.3) |
| FR-06 | Financial semantics: delta-aware (a baseline violation is not credited to a new run; dirty baseline handled); money in integer VND; deduplicate by economic event and asset identity across hops and paths; affected users/merchants/wallets tracked by entity ID; no multi-wallet claim if the sandbox has one wallet | PROPOSED | R1 §7; A16.3 §3.3 | Not evidenced (A16.3 §6 P0) |
| FR-07 | Independent financial invariants, not only ledger balance: transaction authorization, user intent, tenant isolation, refund conservation, server-side pricing, KYC/limit integrity, ledger conservation, financial availability | PROPOSED | A10.3 §4; R1 §7 | Partial (Policy Oracle exists; delta/semantics to check, A16.3 §6) |
| FR-08 | Evidence levels for every relationship and path: Hypothesized, Modeled, Locally verified, Fully verified path, Blocked, Untested. A hop verified locally does not make the path verified | PROPOSED | A16.3 §3.2; R1 §6.2 | Partial (observed/modeled exists; repo: `chain.py`, `ecosystem.py`) |
| FR-09 | Two rankings: **Verified Exposure Ranking** (observed-path only, the default) and **Conditional Exposure Ranking** (modeled paths, with assumption IDs). Scenario sensitivity is optional. Observed and modeled are never summed into one "Verified Financial Exposure" headline | PROPOSED | A14.4 §5; R1 §6.3; A16.3 §3.3 | Not done: ranking mixes both (A16.3 §3.3, R1 §6.1) |
| FR-10 | Counterfactual what-if: re-execute with a control on, from an equivalent state (same scenario, seed, scope, policy; state reset between runs). Cascade-aware for chains. Greedy marginal reduction ÷ effort, recomputed after each pick. No global-optimum claim. Effort S/M/L is an assumption | PROPOSED | A3.3; A14.4 §6; R1 §8.1; A16.3 §2 | Implemented (what-if runner, chained what-if; repo: `src/minired/whatif.py`) |
| FR-11 | **Business Functionality Regression gate:** a control is a validated recommendation only if it reduces exposure *and* a positive test shows legitimate operations still work (refund, checkout, tenant access, consented tool action, legitimate hold). Otherwise it is excluded or flagged needs-review | PROPOSED | A14.4 §6; R1 §8.2; A16.3 §3.4 | Not built (A16.3 §6). repo: `src/minired/eval/benign.py` is ambient AD traffic, not this gate |
| FR-12 | **AI Ecosystem Reasoning, thin slice:** permitted context (system docs, OpenAPI, business rules, optional findings) → structured draft of ecosystem model / scenarios with source references → deterministic schema + scope validation → human review → approved model → existing deterministic assessment. AI output is a hypothesis, never evidence. One LLM call plus a validator is enough for the MVP. Reuse existing loaders and contracts | PROPOSED | A14.4 §4; R1 §5.2; A16.3 §3.1, §4.1 | Not built (A16.3); repo: no matching module |
| FR-13 | Keep the LLM Chain Planner ("AI proposes the hop order, the oracle still verifies"), but do not invest further in it only to order playbooks. AI value comes upstream (FR-12) | PROPOSED | A16.3 §3.1 | Exists. repo: `src/minired/chain_planner.py` |
| FR-14 | Measure AI contribution against a baseline (manual / rule-based / graph search) and label results as AI-generated, AI-assisted, deterministic replay, or fallback | PROPOSED | A10.3 §3; R1 §5.3, §10.1; A16.3 §4.4, §7 | Not done (A16.3) |
| FR-15 | Reporting dashboard: baseline vs after-control per category, observed and conditional shown apart; graph edges annotated with evidence / assumption / blocked / unreachable / untested; control comparison with effort assumptions, business regression, residual risk; execution mode; evidence references; run IDs; explicit loading, timeout, no-result, LLM-unavailable and error states (failure is never shown as zero exposure) | PROPOSED | R1 §10.1; A16.3 §6 | Partial (UI pages exist; provenance, assumptions and residual risk to add) |
| FR-16 | Financial Exposure & Containment Report export with limitations and run identifiers | PROPOSED | A6.1 §1; R1 §10 step 6 | Not evidenced |
| FR-17 | External Findings Adapter: a normalized JSON finding contract and one sample import (Strix / Promptfoo / manual) with scope and evidence re-validation | PROPOSED; **priority conflicting (C-04)** | A3.3; A6.1; A16.3 §4.2 (P1); R1 §11–12 (DEFER / P2) | Not built (A16.3) |
| FR-18 | At least one end-to-end flagship scenario where an assumed compromise spreads across interconnected systems, reaches an AI agent, and causes a verified financial state change (synthetic identities, funds, services). It need not be called P10 | PROPOSED | A16.3 §4.3 | Not met: P2 records `transfer_money` without a wallet debit (A16.3 §4.3); repo: no P10 |
| FR-19 | Online judge access: the judge uses the product alone from login to report, without CLI or team help | PROPOSED | A1.4; A10.3 §7–8; R1 §10.2 | Unverified (A16.3 §4.5) |

## 3. Non-functional requirements

| ID | Requirement | Status | Sources |
|---|---|---|---|
| NFR-01 | Reproducibility: deterministic retest. Every result is tied to a revision, run ID, seed and config | PROPOSED | PRODUCT.md; R1 §5.3, §12 |
| NFR-02 | Honesty: no figure the system did not produce. Unmeasured → `not measured` / `not applicable`. Insufficient evidence → `unverified`, never zero. Planned benchmarks are stated as planned, never invented | PROPOSED | R1 §5.3, §6.3, §7, §9.2, §13; PRODUCT.md |
| NFR-03 | Claims discipline: no "live LLM target" for a regex assistant, no "AI discovery" for deterministic replay, no "autonomous" without evidence, no global optimum, no absolute residual-risk claim | PROPOSED | A1.4; R1 §8, §10; S1 |
| NFR-04 | Simplicity: new modules may be functions or contract extensions. No new services, graph database, multi-agent framework or generic evaluation engine | PROPOSED | A6.1 §7; A7.1; R1 §3.1, §11 |
| NFR-05 | Fresh install works: every dependency declared (e.g. `moto`) and documentation matches reality (README says 99 tests; report says 108) | PROPOSED | A16.3 §4.5. repo: `moto` only in `src/momo_sim/aws/requirements.txt`, not in `pyproject.toml` / `environment.yml`; README says "99 passed" |
| NFR-06 | Deployment for judges: HTTPS, authentication, trial account, session/data isolation or a declared single-session constraint, reset/cleanup between runs, LLM rate/cost limits, fail-closed | PROPOSED | A10.3 §8; R1 §10.2; A16.3 §4.5 |

## 4. Security constraints

These are PROPOSED for the product. For development work, the coordinator already applies SEC-01, SEC-02 and SEC-05 as safety rules, per the PO's setup brief.

| ID | Constraint | Sources |
|---|---|---|
| SEC-01 | Execute only against the authorized, isolated synthetic sandbox. Never real MoMo systems, production targets or real data | A6.1; R1 §5.2, §10, §13; docs/ARCHITECTURE.md |
| SEC-02 | No secrets, real credentials or unauthorized internal data sent to an LLM or stored in the product | R1 §5.2, §10.2 |
| SEC-03 | The control plane is separate. Only an authorized operator changes controls, enforced server-side. The attacker path cannot toggle controls | R1 §10.2, §11.2; RP P0.4 |
| SEC-04 | AI cannot grant itself permissions, widen execution scope, modify the oracle or controls, decide amounts, or certify a path or fix | A6.1 §5; A14.4 §4; R1 §3.3 |
| SEC-05 | No proprietary code or data from Xanima / XoRa or the team's workplace without permission | S1 critical requirements; A10.3 §8; R1 §13 |
| SEC-06 | All traffic goes through the Safety Proxy (scope, limits) | A6.1 §6; A16.3 §2 |

## 5. Out of scope and non-goals

| ID | Not doing | Status | Sources |
|---|---|---|---|
| NG-01 | Generic autonomous pentesting / AI red-teaming platform; competing with Strix on attack discovery | REJECTED (in sources) — conflicts with setup brief (C-01) | A1.4; A3.3; A14.4 §4; R1 §2, §3.1 |
| NG-02 | Generic AI attack / payload generator (Promptfoo / PyRIT territory) | REJECTED (in sources) | A3.3; R1 §9.1 |
| NG-03 | Generic vulnerability scanner; automated source-code fixer | REJECTED (in sources) | A3.3 |
| NG-04 | Generic Anomaly Detection / RCA / evaluation platform as a product pillar | REJECTED as a pillar; keep existing code (see §6) | A1.4; A6.1 §6; R1 §3.1; A16.3 §3.5 |
| NG-05 | Executing real phishing or social engineering | REJECTED (in sources) | A1.4; RP |
| NG-06 | Integrating all 12 LinkedIn tools; making any external tool a hard dependency | REJECTED (in sources) | A6.1 §7; A10.3 §8; R1 §3.1 |
| NG-07 | Graph database, new evaluation engine, multi-agent / microservice AI infrastructure | REJECTED (in sources) | A6.1 §7; R1 §5.2, §11 |
| NG-08 | Adding more playbooks or generic security agents before submission | REJECTED (in sources) | A16.3 §8; R1 §10 |
| NG-09 | Production-grade fidelity or multi-tenant enterprise scale before the contest | PROPOSED (deferred to P2) | R1 §12 |

## 6. Existing components outside the core (keep the code, stop investing)

| Component | Decision | Sources |
|---|---|---|
| Anomaly Detection, RCA Engine, AD/RCA Benchmark | DEPRIORITIZE | A1.4; A7.1; A16.3 §3.5 |
| Self-driving `momo_sim`, Continuous Monitoring / Live Monitor | OPTIONAL (demo aid only) | A1.4 ("KEEP MINIMAL"); A16.3 §3.5 |
| Generic LLM Exploit Agent | FREEZE | A16.3 §3.5 |
| Purple-Team Loop | Not core (listed in A16.3 §3.5 without a decision) | A16.3 §3.5 |
| Sentinel Retest | KEEP (reuse for regression verification) | A16.3 §3.5 |

"Tôi không đề xuất xóa code đã build. Chỉ cần ngừng đầu tư thêm" (A16.3 §3.5; also A1.4).
**The PO's earlier Q3 (in or out of scope) remains OPEN as OQ-07.**

## 7. MVP priorities
See [ROADMAP.md](ROADMAP.md). The deadline facts are an open question (OQ-03).
