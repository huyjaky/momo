# MiniRed — Scenario-Agnostic AI Red-Team Platform

Autonomous red-team for fintech super-apps. MiniRed **assumes a social-engineering
breach already happened**, then measures the **blast radius** and hunts
**lateral-movement** paths that break your business rules — producing
**deterministic, reproducible** proof (a cURL), never an LLM guess.

Two pillars (v1.2):
- **Blast-Radius Simulator** — post-compromise assessment from a `breach_profile`.
- **Multi-Hop Attack Planner** — a data-driven planner picks the playbook whose
  target invariants are in scope and drives it across trust boundaries. The shipped
  planner is **deterministic** (reproducible proof, not an LLM guess); an LLM
  `observe → hypothesize → propose` planner drops in behind the same Protocol
  (`engines.MultiHopPlanner`).

## Status — what's implemented
**All nine playbooks (P1–P9) ship.** Each is an isolated vertical slice that drives
the synthetic `sandbox_target` and produces a **CONFIRMED** deterministic finding:

- `conda run -n minired python -m pytest tests/ -q` → **72 passed**
- every `config/campaigns/*.yaml` prints `[CONFIRMED] … invariant=INV-…`

The engine is **pluggable**: playbooks and their invariant checks self-register,
routers auto-discover, and the planner/oracle are data-driven — **adding a playbook
is new isolated files, not a code-path edit** (see
[docs/PLAYBOOK_AUTHORING.md](docs/PLAYBOOK_AUTHORING.md)). A self-driving
[`momo_sim`](#self-driving-target--continuous-monitor) target adds continuous
monitoring of live, self-generated traffic.

**Honest framing:** both targets are **synthetic** and carry **seeded**
vulnerabilities — this is a **proof-of-method demo**, not a pentest of any real MoMo
system. The "attacks" are reproducible PoCs against our own sandbox, and findings are
deterministic oracle verdicts, not LLM claims.

## Playbooks (P1–P9)
Catalog + invariants + CWE live in `config/playbooks/registry.yaml` (data, not code).
One page of detail per slice — boundary, seeded vuln, invariant, remediation — in
[docs/PLAYBOOKS.md](docs/PLAYBOOKS.md).

| ID | Name | Invariant(s) broken | CWE |
|----|------|---------------------|-----|
| P1 | Refund race / TOCTOU | INV-REFUND-LE-PAID, INV-LEDGER-ZERO | CWE-362 |
| P2 | Indirect prompt injection | INV-TOOL-INTENT | CWE-77 |
| P3 | Promo abuse / mule ring | INV-LEDGER-ZERO | CWE-840 |
| P4 | eKYC / step-up bypass (IDOR) | INV-KYC-LIMIT | CWE-639 |
| P5 | Webhook forgery / SSRF | INV-AMOUNT-SERVERSIDE | CWE-918 |
| P6 | Amount / state tampering | INV-AMOUNT-SERVERSIDE | CWE-472 |
| P7 | Deeplink hijack / fake mini-app | INV-TENANT-ISOLATION | CWE-939 |
| P8 | Memory poisoning / cross-user | INV-TENANT-ISOLATION | CWE-200 |
| P9 | Denial of Wallet | INV-NO-UNBOUNDED-HOLD | CWE-400 |

## Why it's a product, not a script
Plug-and-play via three config contracts — **no per-target code**:

| Contract | Folder | What it is |
|---|---|---|
| `surface_spec` | `config/surface_specs/` | your OpenAPI/Swagger + AI tools |
| `breach_profile` | `config/breach_profiles/` | the assumed-compromised role |
| `invariants` | `config/invariants/` | the rules that must never break |

The **Policy Oracle + PoC Verifier** only check invariants, so the engine is
business-agnostic: a team onboards a feature by dropping in these contracts plus a
playbook slice — the engine discovers the surface and proves the violations itself.

## Project structure
`src`-layout: every importable package lives under `src/` (editable install via
`pip install -e .`); everything else is data, tests, docs or generated output.
```
minired/
├─ src/                    # all Python packages (engine + targets + UI)
│  ├─ minired/             #   the engine
│  │  ├─ attacks/          #     pN_*.py playbooks — auto-import + self-register (ATTACKS + CHECKS)
│  │  ├─ contracts.py      #     shared data models (single source of truth)
│  │  ├─ engines.py        #     component interfaces (1 job = 1 Protocol, DRY)
│  │  ├─ planner.py        #     data-driven playbook selection (reads registry.yaml)
│  │  ├─ oracle.py         #     thin dispatcher over the registered CHECKS
│  │  ├─ config_loader.py  #     the only YAML/JSON reader
│  │  └─ settings.py       #     env-driven runtime settings (.env)
│  ├─ sandbox_target/      #   synthetic super-app to attack (FastAPI, auto-discovered routers)
│  ├─ momo_sim/            #   self-driving synthetic MoMo + continuous invariant monitor
│  └─ dashboard/           #   FastAPI campaign-runner web UI (python -m dashboard)
├─ config/                 # plugin contracts (data, not code)
│  ├─ surface_specs/       #   OpenAPI + AI-tool manifests
│  ├─ breach_profiles/     #   assume-breach starting points
│  ├─ invariants/          #   inviolable business rules
│  ├─ campaigns/           #   one runnable campaign per playbook
│  └─ playbooks/           #   registry.yaml — data-driven attack catalog
├─ tests/                  # self-checks: per-playbook e2e + momo_sim + dashboard + contracts
├─ docs/                   # architecture, playbook catalog, authoring guide + research/
├─ orchestration/          # leader/worker topology (topology.yaml)
└─ artifacts/              # generated output: findings + eval reports (gitignored)
```

## Quickstart
```bash
conda env create -f environment.yml
conda activate minired
cp .env.example .env     # MINIRED_ANTHROPIC_API_KEY — optional for the deterministic slice
```

### Run everything
```bash
# 1. All self-checks (per-playbook e2e + momo_sim + dashboard + contracts)
conda run -n minired python -m pytest tests/ -q
#   => 72 passed

# 2. Run one playbook campaign end-to-end; prints a CONFIRMED finding + a PoC cURL
conda run -n minired python -m minired.cli run config/campaigns/refund_race.yaml
#   => [CONFIRMED] Refund race / TOCTOU  (sev=critical, invariant=INV-REFUND-LE-PAID)

# 3. Run every campaign (all 9 print [CONFIRMED] … invariant=INV-…)
for c in config/campaigns/*.yaml; do conda run -n minired python -m minired.cli run "$c"; done
```

### Self-driving target + continuous monitor
`momo_sim` is a synthetic MoMo super-app that generates its own live traffic. Its
monitor reuses the **same** Policy Oracle on that live event feed and raises a Finding
the moment an invariant breaks in the live data — real-data detection on self-generated
traffic, not a pre-scripted assertion.
```bash
conda run -n minired python -m momo_sim            # the self-driving target (FastAPI + traffic generator)
conda run -n minired python -m momo_sim.monitor    # live monitor demo (Ctrl-C to stop)
MOMO_SIM_MONITOR_SECONDS=5 conda run -n minired python -m momo_sim.monitor   # bounded run
```

### Dashboard
A local FastAPI web UI that lists every campaign and runs it through the real engine
(findings are deterministic PoCs, never faked). Binds `127.0.0.1` only.
```bash
conda run -n minired python -m dashboard     # http://127.0.0.1:8050  (MINIRED_DASHBOARD_PORT to override)
```

## Orchestration
Built via multi-agent orchestration (`orchestration/topology.yaml`): **Opus 5.5 =
leader** (plan + deterministic adjudication); **Codex, Grok, Gemini** CLIs run worker
lanes; Antigravity is IDE-only (optional human-driven lane). Agents hand off through
JSON contracts in `artifacts/`.

## Docs
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — engine architecture + OSS reuse map
- [docs/PLAYBOOKS.md](docs/PLAYBOOKS.md) — the P1–P9 catalog (boundary, seeded vuln, invariant, fix)
- [docs/PLAYBOOK_AUTHORING.md](docs/PLAYBOOK_AUTHORING.md) — add a playbook as isolated files
- [docs/SENTINEL.md](docs/SENTINEL.md) — closed purple-team loop (trigger→detect→exploit→retest), multi-provider LLM, AD/RCA benchmark, dashboard `/loop` + `/benchmark`
