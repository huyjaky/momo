# Target Architecture and Component Responsibilities

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

This is the **target** architecture recorded in the sources. "Đây là Target Architecture, không phải
toàn bộ kiến trúc đã được implement" (A7.1). The descriptive docs (`docs/ARCHITECTURE.md`,
`docs/SENTINEL.md`, `docs/PLAYBOOKS.md`) say what exists. They do not say what must be built.

## 1. Principles

| ID | Principle | Status | Sources |
|---|---|---|---|
| ARCH-P1 | **AI does generation; code does adjudication.** AI reasons, plans and proposes. Deterministic code verifies violations, computes money, and certifies fixes | PROPOSED (consistent in every source) | docs/ARCHITECTURE.md; A5.1; A6.1 §5; A10.3 §4; R1 §3.3 |
| ARCH-P2 | Playbooks P1–P9 are reusable **assessment primitives** inside Execution & Verification, not separate components | PROPOSED | A1.4; A7.1; A16.3 §2 |
| ARCH-P3 | All execution goes through the Safety Proxy, against an isolated synthetic sandbox | PROPOSED | A6.1; R1 §11 |
| ARCH-P4 | The control plane is authorized and separate from the attacker path. Control toggles simulate control behaviour; they do not certify a production patch | PROPOSED | R1 §8.2, §10.2, §11.2 |
| ARCH-P5 | External security tools are optional inputs through an adapter, never hard dependencies | PROPOSED | A6.1 §7; A7.1 |
| ARCH-P6 | Keep it minimal: extend existing contracts, loaders and runners. No graph DB, no new evaluation engine, no multi-agent infrastructure. New modules may be functions | PROPOSED | A6.1 §7; A7.1; R1 §5.2, §11 |
| ARCH-P7 | End-to-end provenance: source/context → hypothesis → model edge → execution trace → oracle verdict → financial metric → remediation decision. AI-proposed or human-accepted relationships never become "observed" by themselves | PROPOSED | R1 §6.2 |
| ARCH-P8 | Exactly two feedback loops: adaptive planning (verified observations → planner) and controlled counterfactual retest (what-if → runner) | PROPOSED | A7.1 |
| ARCH-P9 | Do not rebuild. Reuse what Waves 1–2 built | PROPOSED | A14.4 §8; A16.3 §9; R1 §11 |

Mission in five verbs: **Understand → Assess → Verify → Quantify → Contain** (A7.1).

## 2. Target architecture (latest version: R1 §11, consistent with A14.4 §8 and A16.3 §5)

### 2.1 High level (R1 §11.1, verbatim)
```mermaid
flowchart TD
    IN[System Context and Assumed Breach] --> AI[AI Ecosystem Reasoning]
    EXT[Optional External Findings] -.-> AI
    AI --> GATE[Schema and Scope Validation / Human Review]
    GATE --> ASSESS[Exposure Assessment]
    ASSESS <--> SB[Isolated Synthetic Fintech Sandbox]
    ASSESS --> VERIFY[Deterministic Verification]
    VERIFY --> IMPACT[Financial Blast Radius]
    IMPACT --> WHATIF[Counterfactual Remediation]
    WHATIF -. Controlled Retest .-> ASSESS
    WHATIF --> REPORT[Financial Exposure and Containment Report]
```

### 2.2 Detailed components (R1 §11.2, verbatim)
```mermaid
flowchart TD
    subgraph L1[01 - Context and AI Reasoning]
        CTX[Contracts and System Context] --> AR[AI Context / Scenario Reasoning]
        AR --> VAL[Schema Validation and Human Review]
        VAL --> ECO[Approved Ecosystem Model]
    end
    subgraph L2[02 - Exposure Assessment]
        CS[Compromise Simulator] --> RUN[Campaign Orchestrator / Chain Runner]
        RUN --> PX[Safety Proxy]
    end
    subgraph L3[03 - Evidence and Financial Impact]
        OR[Policy Oracle / Impact Verifier] --> FE[Financial Impact Extractor]
        FE --> BR[Blast Radius Analyzer]
        BR --> EV[Observed and Conditional Exposure]
    end
    subgraph L4[04 - Containment Decision]
        WI[What-if Runner] --> REG[Business Regression Gate]
        REG --> RANK[Control Ranking and Residual Exposure]
    end
    SB[Authorized Synthetic Sandbox]
    CP[Authorized Control Plane]
    OUT[Dashboard and Evidence Report]
    ECO --> RUN
    PX <--> SB
    SB -->|State evidence| OR
    EV --> WI
    WI -->|Approved control| CP
    CP --> SB
    WI -. Controlled rerun .-> RUN
    EV --> OUT
    RANK --> OUT
```

## 3. Component responsibilities and decisions

Decisions merge R1 §11 (table) and A16.3 §6 (change matrix). "Reported state" is from A16.3,
based on a report about `main@c936920`. It is not reviewer-verified.

| Component | Responsibility | Decision | Reported state (A16.3) | Sources |
|---|---|---|---|---|
| Contracts / Surface Mapper | Ingest API specs and system context | KEEP / REFACTOR to context ingestion | Exists | A6.1 §6; A7.1; R1 §11 |
| **AI Ecosystem Reasoning** (Context Extractor, Trust Relationship Reasoner, Scenario Generator, Primitive Mapper, Model Validator) | Turn permitted context into a structured draft model and scenarios with provenance, for review | NEW (thin slice, P0) | Not built | A14.4 §4; R1 §5.2; A16.3 §4.1 |
| Schema / Scope Validation + Human Review | Validate AI drafts deterministically. A human approves assumptions before execution | NEW | Not built | A14.4 §4; R1 §11 |
| Ecosystem Trust Model | Identities, permissions, trust relationships, `requires` / `grants`, provenance and verification status | KEEP / ENHANCE (provenance) | Implemented | A7.1; A16.3 §6 |
| Compromise Simulator | Initialize the assumed-compromise state | KEEP | Built | A6.1 §6; A16.3 §2 |
| Campaign Orchestrator / Chain Runner | Assessment lifecycle; compose primitives by capability on one state | KEEP / ENHANCE (end-to-end evidence for the flagship path) | Implemented | R1 §11; A16.3 §6 |
| LLM / Rule-based Chain Planner (AI Exposure Planner) | Propose hop order and adapt to verified observations | KEEP; prove its contribution; separate planning from replay | Partial | A7.1; A16.3 §3.1, §6 |
| Safety Proxy | Enforce scope, authorization, execution limits | KEEP | Built | A6.1 §6; A16.3 §2 |
| Policy Oracle / Financial Impact Verifier | Check security and financial invariants deterministically; delta-aware | ENHANCE (delta, dirty baseline, financial semantics) | Implemented | A7.1; R1 §7; A16.3 §6 |
| Financial Impact Extractor | Turn state evidence into monetary impact per category | KEEP / ENHANCE (metric correctness, attribution) | Implemented | R1 §3.2; A16.3 §6 |
| Financial Blast Radius Analyzer | Classify, deduplicate, aggregate exposure; track affected entities | ENHANCE (deduplication, entity tracking) | Implemented | A6.1 §4; A16.3 §6 |
| Observed / Conditional Exposure | Keep evidence classes apart in data and reports | ENHANCE | Partial | R1 §6; A16.3 §3.3 |
| Control Plane | Authorized security-control toggles in the synthetic target | KEEP / ENHANCE (authorization) | Built | R1 §10.2; A16.3 §2 |
| What-if Runner / Chained What-if (Counterfactual Replay Engine) | Re-execute with controls on, from comparable conditions; cascade-aware | KEEP / ENHANCE (comparable replay) | Implemented | A6.1 §6; A16.3 §6 |
| **Business Regression Gate** | Positive legitimate-operation tests per candidate control | NEW (reuse existing valid-flow tests first) | Not built | A14.4 §6; R1 §8.2, §11 |
| Control Ranking / Residual Exposure / Remediation Prioritizer | Evidence-separated ranking, residual risk, effort assumptions | ENHANCE (observed vs modeled) | Implemented, mixes both | R1 §6.3; A16.3 §6 |
| Evidence & Campaign Store | Traces, snapshots, findings | REUSE (no new database) | Exists | A7.1 |
| Reporting Dashboard (FastAPI + Next.js console) | Present results and support decisions | KEEP / ENHANCE (provenance, assumptions, residual risk) | Implemented | A16.3 §2, §6 |
| External Findings Adapter | Normalize external findings into the model | DEFER / optional; priority **conflicting** (C-04) | Not built | A16.3 §6 (P1) vs R1 §11 (DEFER) |
| Sentinel AD, RCA, AD/RCA benchmark, generic exploit agent | Not core | DEPRIORITIZE / FREEZE (keep the code) | Exists | A6.1 §6; R1 §11; A16.3 §3.5 |

## 4. Interfaces / data contracts (candidate)
`breach_profile`, `surface_spec`, `invariants`, `ecosystem` (`requires` / `grants` / `grant_basis`),
`controls`. Proposed additions: a normalized external-finding JSON contract (FR-17), and an AI draft
model with source references and an assumption list (FR-12). Sources: docs/ARCHITECTURE.md; RP
Deliverable 2; R1 §5.2, §6.2; A16.3 §4.2. None is approved.

## 5. Superseded architecture versions (history; do not implement)

| Version | What changed next | Source |
|---|---|---|
| 6 core components: Ecosystem Trust Model, Compromise Simulator, Cross-System Exposure Planner, Financial Impact Verifier, Financial Blast Radius Analyzer, Remediation Optimizer | Re-cut into layers | A1.4 |
| 6-layer diagram with Strix / Promptfoo / Codex Security / Cloudflare boxes feeding the core | PO called it "khá là rối" (U7); simplified | A6.1 |
| 5 subsystems: Ecosystem Modeling → Exposure Assessment → Execution & Verification → Financial Blast Radius → Counterfactual Remediation (04–05 = differentiation) | AI Ecosystem Reasoning added at the input; business regression and observed/conditional split added at the output | A7.1; A8.1 |
| Claude's architecture (RP): deterministic chain runner with an *optional* LLM hypothesis generator | Rejected as making AI optional; replaced by §2 | A14.4 §3; R1 §5.1 |
