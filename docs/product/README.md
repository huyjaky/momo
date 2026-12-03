# RedRadius — Product Context Index

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001, readiness **APPROVED**.
Owner: Product Owner (sole approver)

Both agents read this folder before any task: the developer (Claude Code) and the independent
reviewer (Codex). Codex does not see the PO's ChatGPT conversations, so the original conversation is
stored here verbatim, next to the consolidated documents.

## 1. Version

| Field | Value |
|---|---|
| Context version | **PC-001** (`.orchestration/config.json` → `product_context_version`) |
| Version id quoted by agents | `PC-001@<last commit touching docs/product>`, as printed by `rr_task.py context` and recorded in every task |
| Status | APPROVED by the Product Owner on 2026-12-03 |
| Readiness | **APPROVED** (`product_context_status`) |
| Consolidated on | 2026-12-03, by the coordinator (Claude) from the sources in §3 |
| Independent check | Codex qualification task `PC-001-QUAL` (report path in §7) |

## 2. Consolidated documents

| File | Holds | Status |
|---|---|---|
| [PRODUCT_VISION.md](PRODUCT_VISION.md) | Positioning, customers and users, problems, differentiation, business objectives | APPROVED |
| [PRODUCT_SCOPE.md](PRODUCT_SCOPE.md) | Capabilities, FR / NFR / SEC requirements, non-goals, out-of-core components | APPROVED |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Principles, target architecture (2 diagrams), component responsibilities, superseded versions | APPROVED |
| [CORE_USE_CASE.md](CORE_USE_CASE.md) | Product workflow, decision-centric demo, flagship candidates, honesty rules | APPROVED |
| [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md) | Decisions DD-001..017, rejected approaches RJ-01..10 | APPROVED |
| [ACCEPTANCE_CRITERIA.md](ACCEPTANCE_CRITERIA.md) | AC-* with verification method | APPROVED |
| [ROADMAP.md](ROADMAP.md) | Dates, P0 / P1 / P2 priorities with status | APPROVED |
| [TRACEABILITY.md](TRACEABILITY.md) | Source coverage, conflict register C-01..11, repo spot-checks | APPROVED |

## 3. Authoritative sources (mandatory reading for both agents)

| Key | Source | Role |
|---|---|---|
| `U#`, `A#.#` | [references/CHATGPT_PRODUCT_CONTEXT_001.md](references/CHATGPT_PRODUCT_CONTEXT_001.md): the full conversation, verbatim | **Primary product-context source.** Per the PO, authoritative for intended direction, subject to PO approval of each decision |
| `R1 §n` | [references/CHATGPT_PRODUCT_CONTEXT_001_R1_REVIEW_FILE.md](references/CHATGPT_PRODUCT_CONTEXT_001_R1_REVIEW_FILE.md): the review file ChatGPT generated in A15.3, recovered verbatim | Part of the same conversation; the most detailed requirements and acceptance source |
| — | [references/README.md](references/README.md) | Provenance, hashes, hidden-message check, **list of inaccessible sources** |

Hashes are pinned in `.orchestration/config.json`. `rr ready` and `rr context` refuse to proceed
when a source is missing or differs.

## 4. Historical references (inputs, never specifications)

| Key | File | What it is |
|---|---|---|
| S1 | `MiniRed_Product_Repositioning_Architecture_Refinement_v2.md` | The prompt the PO sent to Claude (A2.1 + A4.1 §6; U15) |
| RP | `docs/strategy/REPOSITIONING_PROPOSAL.md` | Claude's proposal and implementation log (P0, Waves 2–3); reviewed in A14.4 / R1 |
| — | `PRODUCT.md` | Inferred product description with `[assumed]` labels |
| — | `README.md`, `docs/ARCHITECTURE.md`, `docs/SENTINEL.md`, `docs/PLAYBOOKS.md`, `docs/PLAYBOOK_AUTHORING.md` | Describe what was built |
| — | `orchestration/topology.yaml` | Earlier build process. Superseded (C-08) |

### Citation keys
`U#` / `A#.#` (conversation anchors), `R1 §n` (review file), `S1`, `RP`, `repo:` (coordinator
spot-check). "§" in a conversation citation means the numbered heading inside that message.

## 5. Precedence and status rules

1. Explicit Product Owner decisions (an entry whose "PO" column says Yes, or a file whose header says
   `Status: APPROVED (date, name)`).
2. Approved product documents in this folder.
3. Task-specific acceptance criteria in the task spec, when they do not contradict 1–2.
4. The reference sources (§3): evidence of intent. Use them to interpret and to detect deviation.
   They are not requirements by themselves.
5. Historical references and existing code (§4): evidence of what was built.

Item status values: PROPOSED / REJECTED / SUPERSEDED / OPEN describe standing **in the sources**.
APPROVED is used only after the PO confirms. In PC-001 **no item is APPROVED**.

Deviation (for reviewers): an implementation deviates when it contradicts a PROPOSED item without
a PO decision, revives a REJECTED or SUPERSEDED approach, or claims something the honesty rules
forbid (NFR-02/03). While PC-001 is unapproved, report deviation as a finding; it can only lead to
BLOCKED, never be "fixed" by the reviewer's own interpretation.

## 6. Open questions (Product Owner)

| ID | Question | Why it matters | Sources |
|---|---|---|---|
| **OQ-03** | **Deadline.** ChatGPT says submission closes **03/12/2026 23:59:59** (today) and entries cannot be updated afterwards; Top 5 on 08/12; final on 11/12. Correct? Which timezone? What may change after submission? **PO answer (2026-12-03): Correct. Timezone is ICT (UTC+7). The submitted entry is frozen; work can continue for the Top 5 (08/12) and final (11/12) demo.** | Decides what work is still useful | A10.3 §1; R1 §10.2, §12; C-05 |
| OQ-01 | **Identity.** Confirm PC-001's positioning (V-01: AI-Powered Counterfactual Financial Exposure Validation, *not* generic autonomous red-teaming) versus the setup brief's "autonomous AI red-teaming product" **PO answer (2026-12-03): V-01 confirmed. RedRadius is AI-Powered Counterfactual Financial Exposure Validation, not generic autonomous red-teaming.** | Every product review depends on it | C-01; DD-001; RJ-01 |
| OQ-02 | **Name.** Is RedRadius the official name? Rename user-visible strings now or after the contest? | Code and docs say MiniRed | V-05; DD-007; C-09 |
| OQ-04 | **Canonical revision.** Does P10 / `LATERAL.md` / `DEPLOY.md` exist on a teammate's branch? Please provide those files if they exist | Avoid duplicate work; P10 figures are banned until verified | R1 §4; A16.3 §9; C-03 |
| OQ-05 | **AI role.** Approve the AI Ecosystem Reasoning thin slice (FR-12) as the AI core value? Keep the chain planner as is? | Contest requires AI as core | C-02; DD-008; DD-017 |
| OQ-06 | **Flagship demo.** Junior mini-app developer chain, an end-to-end AI-agent scenario (FR-18), or both? One-sentence demo success statement? | Defines demo scope | CORE_USE_CASE §3, §5 |
| OQ-07 | **Out-of-core components.** Confirm DEPRIORITIZE / OPTIONAL / FREEZE for AD, RCA, AD/RCA benchmark, momo_sim self-driving, monitoring, generic exploit agent; decide the Purple-Team Loop | Prevents investment drift | SCOPE §6; C-11 |
| OQ-08 | **External Findings Adapter.** P1 (A16.3) or DEFER / P2 (R1)? | Roadmap | C-04 |
| OQ-09 | **Onboarding contract.** What must a new customer provide (mandatory vs optional; AI-assisted vs engineer-confirmed)? | Adoption risk | PB-05; R1 §9.3 |
| OQ-10 | **Eligibility and IP.** Do all members meet the age and student conditions (Điều 4)? Confirm no workplace proprietary code (XoRa / Xanima) is used | Disqualification risk | A10.3 §8; SEC-05 |
| OQ-11 | **Legacy topology.** Retire `orchestration/topology.yaml` or keep it as history? | Agent role confusion | C-08 |
| OQ-12 | **Missing sources.** Please provide, if available: "MiniRed what has been built so far.md" (U16), `LATERAL.md`, `DEPLOY.md`, the HTML proposal (U14), and the contest rules (Điều 4, 18) | Claims rest on ChatGPT's paraphrase | references/README |
| OQ-13 | **Claude's response to R1 §13** (point-by-point AGREE / DISAGREE, canonical state, revised scope). Was it produced? Is it still wanted? | R1 asked for it before more code | R1 §13 |

## 7. Readiness and approval procedure

Current readiness: **APPROVED**.
- Ready: sources captured verbatim and checked; content consolidated with source anchors; IDs usable
  by tasks; the ledger binds tasks to the version.
- Missing: OQ-12 sources are missing;
  Codex qualification is pending (report: `.rr-out/PC-001-QUAL/qualification.md` in the Codex review
  worktree).

To approve:
1. The PO reviews the files (or dictates corrections) and sets each item's "PO" column, or the file header
   to `Status: APPROVED (YYYY-MM-DD, <name>)`.
2. The PO sets `product_context_status` to `"APPROVED"` in `.orchestration/config.json`.
3. Commit on a branch and merge after the PO's own review. Agents never edit this folder (protected
   path: Claude deny rules plus the ledger diff check).

## 8. Change control
- Any change to a document a task references, observed on `main` after the task was created,
  **invalidates that task's earlier reviews**. The ledger moves the task to BLOCKED; the PO must
  `unblock --repin`, and a fresh review is required.
- A new consolidation, such as a new conversation or major PO corrections, bumps the version
  (PC-002…). Product tasks pinned to the old version are blocked the same way.
- A new reference source goes in `references/` with its SHA-256 added to `config.json`.
