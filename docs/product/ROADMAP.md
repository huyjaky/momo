# Roadmap and MVP Priorities

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

## 1. Dates (OPEN, OQ-03: must be confirmed by the Product Owner)

| Event | Date as stated | Source | Note |
|---|---|---|---|
| Submission deadline | **03/12/2026 23:59:59**. "Đội thi không được cập nhật bài dự thi sau hạn nộp" | A10.3 §1 (ChatGPT, citing the contest rules) | **That is today (2026-12-03).** Timezone not stated |
| Top 5 announced | 08/12/2026 | A10.3 §1 | |
| Final round | 11/12/2026 | A10.3 §1; A1.4 (citing `DEPLOY.md`) | R1 §10.2: "không giả định ngày chung kết là hạn chỉnh sửa sản phẩm" |

## 2. Priorities (latest: R1 §12, refined by A16.3 §6–7)

Status labels follow AC-RM-01. "Reported" means stated in A16.3 or RP; nothing here has been
verified by a reviewer.

| ID | Priority | Item | Acceptance | Current status | Sources |
|---|---|---|---|---|---|
| R0.1 | P0, first | Reconcile canonical revision and permissions; find P10 / `LATERAL.md` / `DEPLOY.md` | AC-REV-01 | `main@c936920` reported as reviewed revision; P10 question **open** (OQ-04) | R1 §4; A16.3 §9 |
| R0.2 | P0, first | Verify the online demo: judge journey, auth, HTTPS, scope, controls, reset; fix dependency spec and README | AC-DEP-01..03 | Unverified; `moto` undeclared, README says 99 (repo) | R1 §10.2; A16.3 §4.5, §7 |
| R0.3 | P0 | AI core value pilot: thin AI Ecosystem Reasoning slice, compared with a baseline | AC-AI-01..03 | Not built | R1 §5; A16.3 §4.1, §7 |
| R0.4 | P0 | Evidence separation and metric correctness: observed vs conditional ranking, assumptions, delta and dedup tests for the flagship | AC-EV-01..03, AC-FIN-01..03 | Partial | R1 §6–7; A16.3 §3.2–3.3 |
| R0.5 | P0 | What-if plus business regression for flagship controls; residual risk | AC-REM-01..03 | What-if built; regression not built | R1 §8; A16.3 §3.4 |
| R0.6 | P0 | Pitch, dashboard and reproducibility: evidence, limitations, run IDs, execution mode; no unproven claims | AC-DEMO-01..02 | Partial | R1 §10; A16.3 §6 |
| R0.7 | P0 if feasible | Business-value benchmark: severity vs graph choke-point vs financial ranking, same budget | R1 §9.2 | Not run | R1 §9.2; A16.3 §4.4 |
| R1.1 | P1 | Generalization: one new topology / context; measure customization effort | — | Not started | R1 §12; A14.4 §9 |
| R1.2 | P1 | Fully verified cross-system flagship path; multi-entity (multi-wallet) fidelity; oracle quality | AC-DEMO-03 | Not built | R1 §12; A16.3 §6–7 |
| R1.3 | P1 (A16.3) / P2 (R1) | Normalized external-findings contract plus a sample import | — | Not built — **priority conflict C-04** | A16.3 §6–7; R1 §12 |
| R2.1 | P2 | Full external adapters (Strix, Promptfoo) with provenance and re-verification | — | — | R1 §12; A14.4 §9 |
| R2.2 | P2 | Advanced optimization (multi-scenario, uncertainty, cost), enterprise-scale session isolation | — | — | R1 §12 |
| — | Not before submission | AD/RCA expansion, continuous-monitoring expansion, more playbooks, generic agents | — | Frozen | A16.3 §6, §8 |

If time runs out (R1 §12): R0.1, R0.2, a pilot of R0.3, and honest reporting (R0.4 / R0.6) first;
limit R0.5 to the flagship controls. "Không quảng bá các capability chưa hoàn thành."

## 3. Earlier recorded state (history)
RP Deliverable 7, as of 2026-12-02:
- P0.1–P0.6 reported implemented on `feat/financial-exposure`, merged via PR #1 (99 tests).
- Wave 2 (chain runner, ecosystem trust model, chained what-if) reported implemented (105 tests).
- Wave 3 (LLM chain planner, commit `ec0d7d2`) reported implemented.

A16.3 reports 108 tests at `main@c936920`. R1 §12 notes that RP lists Wave 2 both as implemented and
as planned P1/P2 items; the roadmap must remove that ambiguity (AC-RM-01).

Superseded roadmap: A1.4 P0/P1/P2 (P10 flagship, real LLM sandbox assistant, Strix comparison) was
replaced by the R1 §12 ordering above.
