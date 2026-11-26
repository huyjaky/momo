# MiniRed Research Dossier — 2026-11-25

Produced by a /orchestration run (Orca). Three companion documents:

- **`app_analysis.md`** — deep, file:line-cited review of the whole app: architecture,
  REAL-vs-STUB inventory, vision gaps, safety posture, test coverage, ranked backlog.
  *(Orca worker: claude.)*
- **`sota.md`** — where MiniRed sits in the 2026 literature (agentic red-teaming + the
  invariant-oracle lineage + fintech tailwind). *(Coordinator: SciSpace + Talarion.)*
- **`landscape.md`** — reusable repos with license verdicts + reuse recommendations.
  *(Coordinator: web search.)*

## Unified verdict

MiniRed is a **well-architected, DRY skeleton with one honest, working vertical slice (P1
refund-race TOCTOU)** and a **genuinely absent AI core**. The research confirms the architecture
is **on-SOTA** — the "LLM generates, code adjudicates" design matches both 2026 agentic-security
work (AgentXploit's external verifier, CaMeL) and a 15-year business-logic invariant-oracle
lineage (Felmetsger 2010 -> Omaraliev 2025). What is missing is the *intelligence* layer: a live
LLM planner, general invariant evaluation, and playbook breadth.

## How the research maps onto the app backlog (app_analysis.md §6)

| Backlog item | Research support (sota.md) | Reuse (landscape.md) |
|---|---|---|
| **#1 Wire a real LLM into the Multi-Hop Planner** | every serious peer has a live LLM observe->hypothesize->act loop; MiniRed's is a stub (the credibility gap) | `anthropic` SDK (already a dependency) |
| **#2 P2 indirect prompt-injection** | prompt injection is the #1 attack family on tool-using agents; ASPIRE/MCPRedTeam patterns | **PyRIT (MIT)**, **garak (Apache-2.0)** |
| **#3 Generalize the Policy Oracle (evaluate `Invariant.rule`)** | the Felmetsger->Django-2025 invariant-oracle lineage is exactly this | — |
| **#6 Real Blast-Radius graph** | second pillar currently returns constants | **BloodHound** model + **networkx** (dep); **NOT** Infection Monkey (GPLv3) |

**Positioning advice:** differentiate on attacking the *app's business-logic invariants* via an
assume-breach identity with deterministic money-proof — most agentic red-teamers attack the LLM
itself (jailbreaks), which is more crowded ground.

## Provenance & caveats

- Orchestration reality: **codex** worker failed (selected model unavailable) and **grok** worker
  failed (free-tier token limit) — their lanes (engines.py alignment earlier; this landscape)
  were completed by the coordinator. **claude** worker produced `app_analysis.md`.
- **Consensus** research quota was exhausted (resets 2026-12-01), so the peer-reviewed set leans
  on SciSpace.
- Paper figures, repo licenses, and current-events dates are external data; confirm licenses on
  each project's GitHub LICENSE file before relying on them.
