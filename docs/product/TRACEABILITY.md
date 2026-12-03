# Traceability: sources ↔ consolidated context (PC-001)

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

The consolidation was written by the coordinator (Claude). Codex qualifies it independently against
the original sources. Every item in the other files cites its sources inline. This file adds the
reverse view: where each part of the conversation went, and where the sources disagree.

## 1. Source coverage (conversation → consolidated docs)

| Message | Content | Consolidated into |
|---|---|---|
| U1 | PO asks for a direction so MiniRed does not duplicate Strix, Promptfoo, Xanima, XoRa Evaluation; attaches 6 project docs | VISION §1, DF-04/05 |
| A1.4 | First direction: Assume-Breach & Financial Blast Radius; unit-of-assessment framing; keep/reuse/deprioritize tables; 6 components; metrics (FER, residual exposure…); 5 issues (regex assistant, autonomy unproven, no generalization, no Strix benchmark, SE assumed); P0–P2; final date 11/12 | VISION (V-01 superseded line, CU-04); SCOPE CAP-1..4, NG-*, §6; ARCH §5 (superseded); USE_CASE §3 (P10); DD-004/005; ROADMAP §1, §3 |
| U2 / A2.1 | PO asks for a prompt for Claude → prompt v2 (critical requirements: critique, no exaggerated autonomy, no Xanima/XoRa code, review only, direction is a hypothesis) | S1 (repo file); SEC-05; NFR-03 |
| U3 / A3.3 | Overlap check against 12 LinkedIn tools → narrowed to Counterfactual Financial Exposure Validation; owned components; out of scope; prompt §6 | V-01; CAP-*; NG-02/03; DF-04; ARCH table |
| U4 / A4.1 | PO asks to add §6 to the prompt → done (the repo's S1 contains it) | Adoption evidence for V-01 / DD-001 |
| U5 / A5.1 | Summary: problem, 4 capabilities (3+4 = USP), central question, AI principle, differentiation | V-01, V-02, CAP-1..4, ARCH-P1 |
| U6 / A6.1 | Mermaid architecture, workflow, Financial Exposure Intelligence, AI layer, change matrix, pitch diagram | ARCH §1, §5; USE_CASE §1; NG-06/07 |
| U7 / A7.1, U8 / A8.1 | Two cleaner diagrams (5 subsystems); component table; "Understand → Assess → Verify → Quantify → Contain" | ARCH §1, §3, §5 |
| U9 / A9.1 | Names with "Radius" → RedRadius recommended | V-05, DD-007 |
| U10 / A10.3 | Top-5 assessment (7.4/10): PM / AI / Security views; onboarding barrier; ROI; AI necessity; invariants list; XM Cyber / SafeOps / Axio; decision-centric demo; judge questions; checklist; deadlines; eligibility and IP | VISION BO-*, DF-01/02/06, PB-05; SCOPE FR-07, FR-14; USE_CASE §2, §4; ROADMAP §1; OQ-03, OQ-10 |
| U11–U13 / A11.1–A13.1 | Artifact link unreadable; two empty exports | references/README (inaccessible sources) |
| U14 / A14.4 | Review of Claude's proposal: REPOSITION; Wave 2 chained what-if is the most valuable; disagrees with optional AI → AI Ecosystem Reasoning; observed vs modeled; business regression; competitive 8/10; revised architecture; P0 checklist; verdicts | FR-02, 08–13, 17; DD-003, 008–011; RJ-04/05; ARCH §2–3 |
| U15 / A15.3 (+ R1) | PO: write all comments to a .md; the attached prompt was sent to Claude → review file (R1, 14 sections) | R1 is the primary source for AC-*, ROADMAP §2, FR-05..16, NFR-*, SEC-* |
| U16 / A16.3 | PO: "what has been built wrong / not built" at `main@c936920` → CONTINUE BUILD, FOCUSED REFINEMENT; gaps: AI Ecosystem Reasoning, verified lateral movement, ranking, business regression, external adapter, flagship with AI agent, benchmark, deployment, `moto`/README | "Impl." columns in SCOPE and ARCH; FR-13, 18; NFR-05; DD-016; ROADMAP §2 |
| Hidden messages (12) | Partial/streamed copies of A1.4, A3.3, A10.3, A14.4, A16.3 | No unique content (checked line by line) |

## 2. Conflict register (sources disagree; PO decision needed)

| ID | Conflict | Sides | Blocks |
|---|---|---|---|
| C-01 | Product identity | PO setup brief: "autonomous AI red-teaming product" ↔ every conversation answer and R1 §2: not a generic autonomous red-teaming platform | All product tasks (OQ-01) |
| C-02 | AI's role | RP Deliverable 8: don't put AI at the centre; deterministic is enough ↔ A14.4 §3 / R1 §5: AI must be core ↔ RP Wave 3: LLM chain planner ↔ A16.3 §3.1: planner insufficient, add AI Ecosystem Reasoning | FR-12..14 (OQ-05) |
| C-03 | P10 | A1.4 / A10.3: P10 is the flagship (2,000,000 VND) ↔ RP and A16.3: P10 absent ↔ R1 §4.1: don't use its figures. `LATERAL.md` / `DEPLOY.md` not in repo | Demo (OQ-04, OQ-06) |
| C-04 | External Findings Adapter priority | A3.3: P1 component; A16.3 §6: P1 ↔ R1 §11–12: DEFER / P2 | R1.3 |
| C-05 | Which date is the product deadline | A1.4: work towards the final on 11/12 ↔ A10.3: submission 03/12 23:59:59, no updates after; R1 §10.2: don't assume the final is the edit deadline | Everything (OQ-03) |
| C-06 | Work scope of Claude's earlier task | S1 §10: review only, no code changes ↔ RP Deliverable 7: P0 and Wave 2 implemented (R1 §4.2). Historical; now merged to `main` | History only |
| C-07 | Test count | README: 99 passed ↔ report: 108 passed (A16.3 §4.5) | NFR-05 |
| C-08 | Codex's role | `orchestration/topology.yaml`: Codex implements ↔ AGENTS.md / `.orchestration/`: Codex reviews | OQ-11 |
| C-09 | Name | Code and docs: MiniRed ↔ PO usage: RedRadius ↔ R1 §2: rename not decided | OQ-02 |
| C-10 | Headline exposure figure | RP Wave 2: 1,749,998 VND "realized" (observed + modeled) ↔ R1 §6.1: not an observed-only or confirmed number | FR-09 |
| C-11 | Purple-Team Loop | Listed among out-of-core components (A16.3 §3.5) but with no decision row | OQ-07 |

## 3. Acceptance → requirement map
AC-REV-01 → R0.1 · AC-AI-01..03 → FR-12, FR-14, DD-017 · AC-EV-01..03 → FR-08, FR-09 ·
AC-FIN-01..03 → FR-05..07 · AC-REM-01..03 → FR-10, FR-11 · AC-DEP-01..03 → FR-19, NFR-05/06, SEC-03 ·
AC-DEMO-01..03 → FR-15, FR-18, NFR-03 · AC-RM-01 → ROADMAP.

## 4. Repository spot-checks by the coordinator (2026-12-03, `main@c936920`)
These are read-only checks of facts the sources assert. They are not a code review.

| Claim | Check | Result |
|---|---|---|
| No P10 (A16.3 §4.3) | `git grep P10 -- src tests` | No match. P10 appears only in docs |
| `moto` undeclared (A16.3 §4.5) | grep `pyproject.toml`, `environment.yml` | Absent; only in `src/momo_sim/aws/requirements.txt` |
| README says 99 tests (A16.3 §4.5) | `README.md:34` | "99 passed" |
| LLM Chain Planner exists (A16.3 §3.1) | `src/minired/chain_planner.py` | Present |
| Observed / modeled classification exists (R1 §6.1) | grep `observed`/`modeled` in `src/minired/` | `chain.py`, `ecosystem.py`, `cli.py` |
| No AI ecosystem reasoning (A16.3 §4.1) | grep `ecosystem reason` / `context extract` in `*.py` | No match |
| Business regression absent (A16.3 §3.4) | `src/minired/eval/benign.py` | Ambient benign traffic for AD evaluation, not a control regression gate |
| `LATERAL.md`, `DEPLOY.md`, "what has been built so far.md" | `git ls-files` | Not in repo |
