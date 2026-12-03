# Design Decision Log

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

Status values describe each item's standing **in the sources**:
- PROPOSED: recommended.
- REJECTED: recommended against.
- SUPERSEDED: replaced by a later item.
- OPEN: undecided or conflicting.

Only the "PO" column makes an entry binding, and it is "No" for every entry in PC-001. Reviewers treat
PROPOSED / REJECTED / SUPERSEDED items as context, not as requirements.

## Decisions

| ID | Decision | Status | Rationale (as stated in the sources) | Sources | PO |
|---|---|---|---|---|---|
| DD-001 | Move away from a generic autonomous AI red-teaming platform to Counterfactual Financial Exposure Validation for fintech ecosystems | PROPOSED, with adoption evidence (U2, U4, U15, U16); **conflicts with the setup brief (C-01)** | Overlap with Strix, Promptfoo, NodeZero, Pentera, Codex Security, PyRIT; the gap is verified financial impact and counterfactual control validation | A1.4; A3.3; A5.1; A10.3 §10; R1 §2; RP Deliverable 8 | No |
| DD-002 | AI does generation; code does adjudication | PROPOSED (all sources agree) | Findings must be reproducible; an LLM cannot certify | docs/ARCHITECTURE.md; A6.1 §5; R1 §3.3 | No |
| DD-003 | Put the LLM chain planner at the centre (RP Wave 3) | SUPERSEDED by DD-008: keep the planner, do not invest further in ordering playbooks | With a fully declared `requires`/`grants`, graph search finds the same paths | RP Wave 3; A16.3 §3.1 | No |
| DD-004 | Deprioritize AD / RCA / AD-RCA benchmark; continuous monitoring and self-driving `momo_sim` optional; freeze the generic LLM exploit agent; keep Sentinel retest. Do not delete code | PROPOSED | Not the core problem; avoid competing with investigation and red-team platforms | A1.4; A7.1; A16.3 §3.5 | No |
| DD-005 | Do not use the P10 figures (3 hops / 4 users / 2 tenants / 2,000,000 VND) until the revision and execution evidence are verified | PROPOSED; supersedes "P10 as flagship" (A1.4) | P10 is absent from the reviewed revisions | R1 §4.1; RP §5.1; A16.3 §4.3 | No |
| DD-006 | Codex is the independent reviewer, never the implementer. `orchestration/topology.yaml` lanes are superseded | PROPOSED (orchestration setup) | Separation of duties | .orchestration/README.md | No |
| DD-007 | Product name RedRadius ("One compromise. Every consequence.") | PROPOSED; formal rename **OPEN** (OQ-02) | Keeps MiniRed's red-team DNA and reflects blast radius | A9.1; R1 §2; U16 | No |
| DD-008 | Add a thin-slice **AI Ecosystem Reasoning** upstream of the planner (context → structured draft with provenance → validation → human review → deterministic assessment) | PROPOSED | The contest requires AI as core; this reduces manual onboarding; AI stays out of adjudication | A14.4 §4; R1 §5; A16.3 §3.1, §4.1 | No |
| DD-009 | Separate observed-path from conditional (modeled) exposure; Verified Exposure Ranking is the default; evidence levels per path | PROPOSED | The USP is evidence-based validation; mixing them undermines it | A14.4 §5; R1 §6; A16.3 §3.2–3.3 | No |
| DD-010 | Business Functionality Regression gate on every recommended control | PROPOSED | "Chặn mọi giao dịch cũng có thể làm exposure về 0" | A14.4 §6; R1 §8.2; A16.3 §3.4 | No |
| DD-011 | Greedy marginal-reduction ÷ effort ranking is acceptable for the MVP; no global-optimum claim | PROPOSED | Simple and explainable; effort is an assumption | A14.4 §6; R1 §8.1 | No |
| DD-012 | External tools are optional inputs via a normalized adapter; not hard dependencies | PROPOSED; adapter priority **OPEN** (C-04) | Reuse, do not rebuild; reduce complexity | A3.3; A6.1 §7; A16.3 §4.2; R1 §11 | No |
| DD-013 | Do not pivot again, do not rebuild, stop expanding scope; focus all effort on one excellent use case | PROPOSED | Little time remains; the gap is evidence, not features | A10.3 §9–10; A14.4 §10; A16.3 §9; R1 §14 | No |
| DD-014 | Use the existing financial impact categories (unauthorized transfer, financial loss, locked funds, potential exposure) and never sum them into one figure | PROPOSED | Different economic meanings | A1.4; R1 §6.1, §7; A16.3 §3.3 | No |
| DD-015 | Differentiation is stated as a hypothesis, with the R1 §9.1 wording | PROPOSED | Competitors cover every capability individually | A10.3 §5; R1 §9.1 | No |
| DD-016 | Fix the competition basics first: dependency spec (`moto`), README test count, online deployment with auth and HTTPS | PROPOSED | A fresh install fails; claims must match reality | A16.3 §4.5, §7 | No |
| DD-017 | If AI does not measurably improve the workflow, reduce the "AI-powered" claim and reassess contest fit, rather than inventing an AI requirement | PROPOSED | Honesty over a forced fit | R1 §5.3 | No |

## Rejected approaches

| ID | Approach | Status | Why (sources) |
|---|---|---|---|
| RJ-01 | "Autonomous AI Red-Teaming Platform đa năng" / generic autonomous pentest | REJECTED in sources; **conflicts with the setup brief (C-01)** | Direct overlap with Strix, NodeZero, Pentera, Promptfoo (A1.4; A3.3; R1 §2) |
| RJ-02 | Generic AI attacker or attack generator competing with Strix; payload engines (Promptfoo/PyRIT) | REJECTED in sources | A3.3; A14.4 §4; R1 §5.2 |
| RJ-03 | Generic vulnerability scanner; automated source-code fixer | REJECTED in sources | A3.3 |
| RJ-04 | AI as an optional capability deferred until after the contest (RP Deliverable 8: "Không đặt AI ở trung tâm pitch") | REJECTED in sources | Contest requires AI as core (A14.4 §3; R1 §5.1) |
| RJ-05 | One "Verified Financial Exposure" headline mixing observed and modeled paths | REJECTED in sources | R1 §6.3; A14.4 §5 |
| RJ-06 | Claiming novelty for blast radius, multi-hop, what-if or prioritization individually; "competitors don't measure money" | REJECTED in sources | A1.4; A10.3 §5; R1 §9.1 |
| RJ-07 | Graph database, new generic evaluation engine, multi-agent / microservice AI infrastructure, integrating all 12 tools | REJECTED in sources | A6.1 §7; R1 §3.1, §5.2 |
| RJ-08 | Investing in the LLM only to order predefined playbooks | REJECTED in sources | A16.3 §3.1 |
| RJ-09 | More playbooks, AD/RCA models or generic security agents before submission | REJECTED in sources | A16.3 §8; R1 §10 |
| RJ-10 | Earlier ideas DelegationRed, GHOST, Campaign Pre-flight, and the original MiniRed framing | SUPERSEDED (history only; scored lower in A10.3 §9) | A10.3 §9; A1.4 |
