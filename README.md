# MiniRed — Scenario-Agnostic AI Red-Team Platform

Autonomous red-team for fintech super-apps. MiniRed **assumes a social-engineering
breach already happened**, then measures the **blast radius** and hunts
**lateral-movement** paths that break your business rules — producing
**deterministic, reproducible** proof (a cURL), never an LLM guess.

Two pillars (v1.2):
- **Blast-Radius Simulator** — post-compromise assessment from a `breach_profile`.
- **Multi-Hop Attack Planner** — LLM `observe → hypothesize → propose-action` loop
  across trust boundaries, steered by what it observes (not a fixed test list).

## Why it's a product, not a script
Plug-and-play via three config contracts — **no per-target code**:

| Contract | Folder | What it is |
|---|---|---|
| `surface_spec` | `config/surface_specs/` | your OpenAPI/Swagger + AI tools |
| `breach_profile` | `config/breach_profiles/` | the assumed-compromised role |
| `invariants` | `config/invariants/` | the rules that must never break |

The **Policy Oracle + PoC Verifier** only check invariants, so the engine is
business-agnostic: any MoMo team onboards a feature by dropping in these three
files — the AI discovers the attack surface and proves violations itself.

## Layout
```
minired/
├─ config/                 # plugin contracts (data, not code)
│  ├─ surface_specs/       #   OpenAPI + AI-tool manifests
│  ├─ breach_profiles/     #   assume-breach starting points
│  ├─ invariants/          #   inviolable business rules
│  └─ playbooks/           #   data-driven attack registry
├─ src/minired/            # the engine
│  ├─ contracts.py         #   shared data models (single source of truth)
│  ├─ engines.py           #   component interfaces (1 job = 1 Protocol, DRY)
│  ├─ config_loader.py     #   the only YAML/JSON reader
│  └─ settings.py          #   env-driven runtime settings (.env)
├─ orchestration/          # leader/worker topology + agents
├─ sandbox_target/         # synthetic super-app to attack (FastAPI)
├─ dashboard/              # run-a-campaign web UI
├─ tests/                  # self-checks
└─ docs/                   # architecture + pitch
```

## Quickstart
```bash
conda env create -f environment.yml      # req #6
conda activate minired
cp .env.example .env                      # fill MINIRED_ANTHROPIC_API_KEY
pytest                                    # contracts self-check
```

## Orchestration (req #5)
**Opus 4.8 = leader** (plan + deterministic adjudication). **Workers = Codex +
Grok** CLIs (both present on this machine). See `orchestration/topology.yaml`.
Antigravity is IDE-only here → used as an optional human-driven lane, not a
headless worker. Agents hand off through JSON contracts in `artifacts/`.

## Status & limits
Target is a **self-built sandbox** (proof-of-method), not a real system — seeded
vulnerabilities, so present it as a method demo. Engines are interface-defined;
implementations land next. Architecture + OSS reuse map: `docs/ARCHITECTURE.md`.
