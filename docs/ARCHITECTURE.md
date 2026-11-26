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
Each component is one `Protocol` in `engines.py` with a **shipped implementation**
(no longer interface-only) — one job, one place, never duplicated (req #4).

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

## Pluggable engine — playbooks are plugins
Adding a playbook (P1–P9) is **new isolated files, not a new code path** — the shared
engine files are already generic:

| Mechanism | Where | What it does |
|---|---|---|
| Playbook auto-import + self-register | `attacks/__init__.py` → `_registry.py` | importing the package imports every `pN_*.py`; each `@register_attack(id)` fills `ATTACKS`, each `@register_check(inv)` appends to `CHECKS[inv]` — a **list per invariant**, so P5+P6 and P7+P8 co-register on a shared invariant without clobbering |
| Router auto-discovery | `src/sandbox_target/app/routers/__init__.py` | `all_routers()` imports every sibling module and collects its `router`; `main.py` includes them generically |
| Data-driven planner | `planner.py` (`DeterministicPlanner`) | reads `playbooks/registry.yaml`: honors a campaign's `playbook: Pn`, else picks the first whose `targets` intersect the in-scope invariants; hypothesis + remediation are registry data, not code |
| Oracle as thin dispatcher | `oracle.py` (`PolicyOracle`) | routes each invariant id to its registered `CHECKS` and collects verdicts; owns no attack logic |

Both discovery loops are **fault-tolerant**: a broken/in-progress plugin is caught
and `warn`-ed — it does not crash the engine or the target. See
[PLAYBOOK_AUTHORING.md](PLAYBOOK_AUTHORING.md) for the five-file recipe.

## Continuous monitor (`momo_sim`)
`src/momo_sim/` is a self-driving synthetic MoMo super-app (FastAPI:
topup/transfer/refund/order/kyc/promo) whose lifespan auto-starts a background
**traffic generator** emitting events onto an in-process **BUS**.
`src/momo_sim/monitor.py`'s `ContinuousMonitor` subscribes to that live feed and, on every
self-generated event, runs the **same** `minired.oracle.PolicyOracle` over the live
state snapshot — a reuse, not a second implementation. The instant an invariant breaks
in the live traffic it raises a `Finding` (`Verdict.CONFIRMED`, de-duplicated
per breach) and writes it under `artifacts/momo-sim-monitor/`. Real-data detection on a
live, self-generated target, not a pre-scripted assertion. (Synthetic — every value is fake.)

## Open-source reuse map (req #1)
Logic to lift instead of rewriting. Licences unverified — check before vendoring.

| MiniRed component | Reuse from | Why |
|---|---|---|
| Multi-Hop Planner loop | **PentestAgent** (multi-agent+RAG), **xOffense**, **AutoPentest** (LangChain) | proven observe→reason→act pentest agent loops |
| GenAI attack agents (P2/P8) | **Microsoft PyRIT** (orchestrator, model-agnostic), **garak**, **promptfoo** (YAML-config) | prompt-injection / jailbreak payloads + config-driven red-team |
| Surface Mapper + BOLA/IDOR (P4) | **OWASP OFFAT** (tests from OpenAPI), **peerigon/access-control-testing**, Unit42 LLM-BOLA | OpenAPI → attack surface; multi-identity access tests |
| Blast-Radius Analyzer | **Infection Monkey** (BAS, MITRE map), **BloodHound** (attack graph), **azath** (scope-scored blast radius) | assume-breach reachability + graph scoring |
| Safety Proxy / kill-switch | house build | scope whitelist + tagging + token-bucket rate-limit + 5xx/latency circuit-breaker; thin, keep ours |
| PoC Verifier | house build | deterministic invariant checks; the differentiator |

Config-driven philosophy (contracts + `playbooks/registry.yaml`) mirrors
**promptfoo**/**garak**: attacks are data, the engine is generic.

## Orchestration (req #5)
See `orchestration/topology.yaml`. **Opus 5.5** leads (plan + deterministic verify);
**Codex, Grok, Gemini** CLIs are workers on component lanes; agents exchange JSON
contracts via `artifacts/`. Antigravity has no headless CLI on this machine →
optional human-driven lane. The P1–P9 slices were built this way under Orca
multi-agent orchestration — one worker per isolated slice.
