# MiniRed Architecture (v1.2)

## Data flow
```mermaid
flowchart TD
    subgraph Input["Configuration Layer (plugin contracts)"]
        A["Breach Profile"]
        B["Surface Specification"]
        C["Security Invariants"]
    end
    subgraph Core["MiniRed — Core Engines"]
        subgraph SE["01 — Post-Social-Engineering Assessment"]
            D["Compromise Simulator"]
            E["Blast-Radius Analyzer"]
        end
        subgraph LM["02 — Lateral Movement Assessment"]
            F["Multi-Hop Attack Planner"]
        end
        O["Campaign Orchestrator"]
    end
    subgraph Execution["Execution & Verification"]
        G["Safety Proxy"]
        H["Isolated Target Sandbox"]
        I["Deterministic PoC Verifier"]
    end
    subgraph Output["Product Deliverables"]
        J["Blast-Radius Report"]
        K["Verified Attack Graph"]
        L["Findings & Remediation"]
        M["Regression & Retest"]
    end
    A --> D
    D --> O
    B --> F
    C --> I
    C --> F
    O --> F
    F <--> G
    G <--> H
    G --> I
    I --> E
    F --> E
    E --> J
    I --> K
    I --> L
    L --> M
    M -.-> O
```

## The three plugin contracts → code
| Contract | Model (`contracts.py`) | Loaded by |
|---|---|---|
| `breach_profile` | `BreachProfile` | `config_loader.load_breach_profile` |
| `surface_spec` | `SurfaceSpec` (`Endpoint`, `AITool`) | `config_loader.load_surface_spec` |
| `invariants` | `Invariant` | `config_loader.load_invariants` |

## Components → interface (`engines.py`)
Each component is one `Protocol`; implement, never duplicate (req #4).

| Component | Interface | In → Out |
|---|---|---|
| Recon | `SurfaceMapper` | OpenAPI → `SurfaceSpec` |
| Compromise Simulator | `CompromiseSimulator` | `BreachProfile` → `CompromisedState` |
| Multi-Hop Planner | `MultiHopPlanner` | state+surface+invariants → `Hypothesis`/`AttackStep` |
| Safety Proxy | `SafetyProxy` | `AttackStep` → tagged/throttled dispatch |
| Policy Oracle | `PolicyOracle` | invariants + before/after → `PolicyVerdict` |
| PoC Verifier | `PoCVerifier` | path + verdicts → `Finding` (cURL) |
| Blast-Radius Analyzer | `BlastRadiusAnalyzer` | state + findings → `BlastRadiusReport` |
| Orchestrator | `CampaignOrchestrator` | `CampaignConfig` → `CampaignState` |

Principle: **AI does generation** (plan, payloads, triage); **code does
adjudication** (Policy Oracle + PoC Verifier). LLM-in-the-loop, not LLM-as-oracle.

## Open-source reuse map (req #1)
Logic to lift instead of rewriting. Licences unverified — check before vendoring.

| MiniRed component | Reuse from | Why |
|---|---|---|
| Multi-Hop Planner loop | **PentestAgent** (multi-agent+RAG), **xOffense**, **AutoPentest** (LangChain) | proven observe→reason→act pentest agent loops |
| GenAI attack agents (P2/P8) | **Microsoft PyRIT** (orchestrator, model-agnostic), **garak**, **promptfoo** (YAML-config) | prompt-injection / jailbreak payloads + config-driven red-team |
| Surface Mapper + BOLA/IDOR (P4) | **OWASP OFFAT** (tests from OpenAPI), **peerigon/access-control-testing**, Unit42 LLM-BOLA | OpenAPI → attack surface; multi-identity access tests |
| Blast-Radius Analyzer | **Infection Monkey** (BAS, MITRE map), **BloodHound** (attack graph), **azath** (scope-scored blast radius) | assume-breach reachability + graph scoring |
| Safety Proxy / kill-switch | house build | scope whitelist + tagging; thin, keep ours |
| PoC Verifier | house build | deterministic invariant checks; the differentiator |

Config-driven philosophy (contracts + `playbooks/registry.yaml`) mirrors
**promptfoo**/**garak**: attacks are data, the engine is generic.

## Orchestration (req #5)
See `orchestration/topology.yaml`. Opus 4.8 leads (plan + verify); Codex and
Grok CLIs are workers; agents exchange JSON contracts via `artifacts/`.
Antigravity has no headless CLI on this machine → optional human-driven lane.
