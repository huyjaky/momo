# Product Acceptance Criteria

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

Task specs reference criteria by ID, e.g. `{"doc": "docs/product/ACCEPTANCE_CRITERIA.md",
"id": "AC-EV-01"}`. The ledger refuses a product task whose referenced ID is missing or whose file
is not APPROVED. Every criterion below comes from the sources and none is approved.

| ID | Criterion | Verification | Covers | Sources |
|---|---|---|---|---|
| AC-REV-01 | One canonical revision (branch, SHA, remote, clean tree) for the submission. Every claimed feature is traced to revision → file/test → status. Test and demo results are bound to that revision. No unapproved duplicate refactoring | Capability table; `git` evidence; test log with SHA | R0.1 | R1 §4.1–4.2 |
| AC-AI-01 | Demo path: context → AI structured draft **with provenance** → validation / human review → assessment of the approved model → report. Compared with at least one baseline, with the AI contribution labelled correctly | Run the slice; inspect provenance and labels; baseline comparison artefact | FR-12, FR-14 | R1 §5.3; A16.3 §7 |
| AC-AI-02 | AI benchmark validity: at least one system-context variant not pre-written as ecosystem YAML, with ground truth independent of the LLM; no gold answers in the input; records correct/accepted relations, wrong or unsupported claims, review time, manual edits, cost, scenario→evidence rate, sample size, seed/config | Benchmark protocol and results file; if not run, stated as pilot or planned | FR-14 | R1 §5.3; A10.3 §3 |
| AC-AI-03 | If AI does not improve the workflow, the "AI-powered" claim is reduced (no artificial AI requirement) | Pitch and README wording review | DD-017 | R1 §5.3 |
| AC-EV-01 | A test proves a modeled dependency is **not** counted in the observed-only (Verified) ranking | Unit test | FR-09 | R1 §6.3 |
| AC-EV-02 | Each assumption is traceable to the paths it affects. Baseline and post-control reports use the same classification | Report inspection; test | FR-08, FR-09 | R1 §6.3 |
| AC-EV-03 | Insufficient evidence yields `unverified`, never zero exposure. Blocked / unreachable means "within the tested model, scope and budget" only | Test; UI states | FR-08, NFR-02 | R1 §6.2–6.3; A14.4 §5 |
| AC-FIN-01 | Unit tests cover a clean baseline, a dirty baseline, duplicate evidence, a legitimate transaction, an unauthorized-but-balanced transaction (if the target supports it), a potential-only event and locked-funds classification | Unit tests | FR-05, FR-06, FR-07 | R1 §7; A16.3 §3.3 |
| AC-FIN-02 | Metrics without data show `not measured` or `not applicable` | UI and report inspection | NFR-02 | R1 §7 |
| AC-FIN-03 | Money is in integer VND. Categories are never summed into one headline. Locked funds are not called lost funds; potential exposure is not called a transfer | Code and test inspection | FR-05, FR-06 | R1 §6.1, §7 |
| AC-REM-01 | Each flagship control has a negative security test **and** a positive business-regression test. A control that breaks a legitimate flow is excluded or marked needs-review | Tests per control | FR-11 | R1 §8.2; A16.3 §3.4 |
| AC-REM-02 | Zero monetary impact does not hide data-exposure or availability risk, which is shown separately. A control without a legitimate-flow test is not a "fully validated recommendation" | UI and report inspection | FR-11, FR-15 | R1 §8.2 |
| AC-REM-03 | Baseline and control-on runs start from equivalent state (same scenario, seed, scope, policy; reset between runs). No absolute residual-risk claim from replaying a known path set. Marginal benefit is recomputed after each selected control | Test; report wording | FR-10 | R1 §8.1–8.2 |
| AC-DEP-01 | An end-to-end smoke test passes on the deployed contest version. Control-authorization and scope tests pass. A concurrent-execution test passes (or a single-session constraint is declared). Logs are tied to the revision | Smoke-test log from outside the dev machine | FR-19, NFR-06, SEC-03 | R1 §10.2 |
| AC-DEP-02 | A judge goes from login to report without CLI or team help: HTTPS, authentication and a trial account work | Manual run of the judge journey | FR-19 | R1 §10.2; A10.3 §7–8 |
| AC-DEP-03 | A fresh environment installs and collects every test: all dependencies declared (`moto`), and the README test count matches the actual run | Clean install, then the `pytest` collection count | NFR-05 | A16.3 §4.5 |
| AC-DEMO-01 | The dashboard shows every FR-15 element (observed vs conditional per category, annotated graph, control comparison with effort, regression, residual risk, execution mode, evidence references, run IDs, error states) | UI inspection | FR-15 | R1 §10.1 |
| AC-DEMO-02 | No unproven claims in UI, report or pitch: no "live LLM" regex assistant, no "AI discovery" for replay, no unverified P10 figures, no first-to-market wording | Wording review | NFR-03, DD-005, DD-015 | R1 §4.1, §9.1, §10 |
| AC-DEMO-03 | One end-to-end flagship scenario shows a verified financial state change caused through an AI agent after cross-system propagation | Run the scenario; check oracle evidence | FR-18 | A16.3 §4.3 |
| AC-RM-01 | Each roadmap item is labelled `reported implemented / verified on canonical revision / partial / planned / blocked`, with owner/dependency, effort, acceptance and test reference | Roadmap inspection | ROADMAP | R1 §12 |

Superseded candidate criteria (from `PRODUCT.md`, inferred there): "Triggering a playbook surfaces a
confirmed finding with verdict, invariant and PoC" and "status semantics unmistakable" are still
valid engine behaviours, but they are not product acceptance criteria for PC-001.
