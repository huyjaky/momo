# MiniRed — Counterfactual Financial Exposure Validation

For fintech super-apps. MiniRed **assumes an identity is already compromised**, runs
the attack primitives that identity can reach against an authorized synthetic sandbox,
and answers two questions with **observed, reproducible evidence**, never an LLM guess:

1. **How much money and which assets are affected?** Observed VND per impact kind
   (unauthorized transfer, financial loss, locked funds, potential exposure, data
   exposure), deduplicated per asset and never summed into one "loss" figure. Each
   amount comes with the broken business invariant and a PoC cURL.
2. **Which security control removes how much of it?** Each control is enabled alone
   through an admin-only control plane, the scenario is **re-executed**, and the
   exposure each control removes is measured, along with the residual left once all
   controls are on.

MiniRed does not try to find more vulnerabilities than Strix, Nuclei or Promptfoo do.
Their findings are inputs; MiniRed's deliverable is the financial exposure and the
verified control ranking. The rationale and competitive research are in
[docs/strategy/REPOSITIONING_PROPOSAL.md](docs/strategy/REPOSITIONING_PROPOSAL.md).

## Status — what's implemented
- **Nine primitives (P1–P9)**, each an isolated slice against the synthetic
  `sandbox_target` that yields a **CONFIRMED** deterministic finding with its
  observed financial impact.
- **Financial Impact Extractor** (`minired/financial.py`): playbooks register
  `@register_impact` extractors next to their oracle checks. Impact is the delta
  between `before` and `after`, so a breach already present before the run is never
  credited to it.
- **Financial Blast-Radius Analyzer** (`minired/analyzer.py`): boundaries, assets and
  exposed data are derived from the findings themselves, with no hard-coded values.
- **Control plane + what-if** (`sandbox_target/app/controls.py`, `minired/whatif.py`):
  9 controls, one per seeded vulnerability. Their state is a Python API only, so
  nothing reachable over HTTP can change it.
- **Evidence-aware, regression-gated what-if** (`minired/chain.py`, `minired/regression.py`):
  each verified hop is `fully_verified` (every enabling grant observed) or
  `locally_verified` (rests on a modeled edge). Both chained what-if rankings
  (Verified and Conditional, see FR-09) are gated by business regression. Every control has one positive-path
  check (honest checkout, a single valid refund, the owning tenant opening its own
  mini-app …). A control that breaks its check is rejected and never ranked, and the
  recommended set is re-checked with all of its controls on together.
- **AI ecosystem reasoning slice** (`minired/ecosystem_reasoner.py`,
  `python -m minired.cli ecosystem-reason`): an LLM reads a synthetic context document
  (`config/ecosystem/context/`) and proposes trust edges, each with a verbatim quote.
  Code accepts an edge only if its primitive and capability are known and the quote is
  really in the document. Accepted edges are `hypothesized` until a human approves them.
  Results are scored against a held-out truth file next to two deterministic baselines
  (the static model and a lexical reader). Without an LLM key, the LLM row reports
  "unavailable" and nothing is faked.
- `conda run -n minired python -m pytest tests/ -q` → **217 passed** (6 CLI tests symlink a temp `config/`, which on Windows
  needs Developer Mode). A fresh env from
  `pip install -e .[dev]` collects all of them (boto3 + moto are pinned in `[dev]` and
  `environment.yml`).
- Every `config/campaigns/*.yaml` prints `[CONFIRMED] … invariant=INV-…` plus the observed VND.

- **Cross-system chained assessment** (`minired/chain.py`, `minired/ecosystem.py`): an
  ecosystem trust model declares what each primitive `requires` and `grants`. A chain
  resets once, then runs primitives in capability order — a hop is reachable only when an
  earlier **verified** hop granted its scopes. Impact is attributed per hop, and any hop
  reached through a `modeled` propagation edge is reported separately from `observed` ones.
- **Chained what-if** (`minired/chain.py::chain_what_if`): two greedy remediation orderings,
  each by VND removed per effort point, re-executing the whole chain so a control that
  blocks an early hop is credited for the downstream hops that then become unreachable.
  The **Verified Exposure Ranking** (default) counts observed-path hops only; the
  **Conditional Exposure Ranking** counts hops reached through a modeled edge and names the
  assumption IDs (`A-<primitive>`) it rests on. The two are never summed. Only
  oracle-verified hops carry money. A hop with no oracle verdict (run failed or exceeded its
  `HOP_BUDGET_S` deadline, a targeted check missing or crashed, no executable primitive, or
  it needs a grant only such a hop gives) is `unverified`, and its sandbox writes are rolled
  back. Then the realized totals are `null` and shown as `unverified`, never as zero; the
  `*_measured_vnd` subtotals and step deltas are labelled as measurements, and a ranking is
  marked `incomplete`. A hop that changes between observed and modeled under a control is
  listed as `reclassified` and is not credited as removed; a control whose re-run loses
  evidence on any hop is `unmeasured`, never credited. Money counts only for invariants the
  oracle confirmed, and a crashed check or impact extractor is an evidence gap even beside a
  positive verdict, and a money delta needs the same extractor to read both snapshots.
  Observed-path hops run first, before any modeled grant is released, so their verdicts and
  money never rest on state changed by a modeled-path hop. Each hop that ran before a
  modeled-path hop changed sandbox state is re-tested once, on the final state: money it adds
  there is conditional (`<hop>~modeled-state`, increase only), and a re-test with no verdict
  is `unverified`, never 0. Intermediate modeled-path states are not tested. A hop that runs on
  state a modeled-path hop wrote carries that hop's assumptions, and an unverified hop
  reachable through several pending routes lists the assumptions of every route (an observed
  route wins), whatever the model order. Evidence is scoped per class: an observed-path gap
  makes both figures incomplete, a modeled-path gap only the conditional one; an unreachable
  hop that becomes reachable only through a modeled grant does not count as an observed gap. The hop budget is cooperative: async work is cancelled at the deadline,
  and synchronous work that overruns it is discarded as `unverified`. Chain runs share the
  sandbox state and control plane, so `run_chain` holds one process-wide lock: within a
  process, runs on any thread or event loop never interleave, and a cancelled waiter never
  strands the lock, even if its event loop is closed (other sandbox users such as
  `whatif.py` are serialized only by the dashboard's lock). Blocked, unreachable and a zero residual hold "within the tested model,
  scope and budget" only.
  API change: the what-if's `greedy`, `realized_vnd` and `realized_removed_vnd` fields are
  replaced by `verified_ranking` / `conditional_ranking`, `verified_realized_vnd` /
  `conditional_realized_vnd` (nullable, plus `*_measured_vnd`, `evidence`, `unverified_hops`,
  `evidence_gap_hops` and an `assumptions` mapping per run), `ranking_evidence`,
  `unmeasured_controls` and `removed_vnd`. Chain reports add `evidence`, `exposure` and
  `acquired_capabilities`; `start_capabilities` is now the starting foothold only.
- **LLM chain planner** (`minired/chain_planner.py`): an optional LLM proposes the chain's
  hop order (AI generates); the oracle still verifies each hop and capabilities are granted
  only on a verified hop (code decides). Falls back to the deterministic planner with no
  provider. Default stays deterministic.

**Not implemented (do not claim):**
- Primitives are **composed by capability, not chained into one hand-crafted exploit**;
  this proves verified reachability, not autonomous discovery.
- Much of the junior-dev chain is **modeled-path** (it assumes the leaked merchant payload
  carries ops credentials); modeled impact is reported apart from observed impact.
- Each control fixes exactly one seeded vulnerability; the cascade comes from capability
  propagation, not one control fixing several bugs. `effort` (S/M/L) is a team estimate.
- The planner is rule-based, not autonomous; the LLM exploit agent is an optional
  one-request-per-step prototype. There is no P10.
- The P2 assistant only records `transfer_money` and does not debit a wallet, which is
  why P2 is reported as *potential* exposure.

### Verified what-if (the headline demo)
```bash
conda run -n minired python -m minired.cli whatif                  # all primitives, all controls
conda run -n minired python -m minired.cli whatif --playbooks P1,P6,P9
```
The command prints the baseline exposure, then each control ranked by the realized
VND it removed (re-executed), then the residual with all controls enabled. The full
report is written to `artifacts/whatif/report.json` and is also served at
`POST /api/whatif` on the dashboard.

### Cross-system chain + chained what-if (the §4 flagship)
```bash
# Propagate one compromise across trust boundaries and verify each hop:
conda run -n minired python -m minired.cli chain config/breach_profiles/junior_miniapp_dev.example.yaml
# Let an LLM plan the hop order (AI generates); the oracle still verifies each hop:
conda run -n minired python -m minired.cli chain config/breach_profiles/junior_miniapp_dev.example.yaml --planner llm
# Greedy, cascade- and effort-aware remediation ordering on that chain:
conda run -n minired python -m minired.cli chain-whatif config/breach_profiles/junior_miniapp_dev.example.yaml
```
From the junior mini-app developer foothold, the deeplink hijack (P7) is the pivot that
grants merchant credentials and unlocks the rest. `chain-whatif` shows that two controls
(`server_side_price`, then `deeplink_tenant_check`) at total effort 2 take realized
exposure to zero — the second one cheap but blocking six hops through the cascade. Also at
`POST /api/chain/run` and `POST /api/chain/whatif`.

**AI planner (AI generates, code decides).** With `--planner llm` (or `{"planner":"llm"}`
on `POST /api/chain/run`, or the toggle on the console's `/chain` page), a provider-agnostic
LLM observes the capabilities held and the reachable frontier and **proposes the next hop
plus a one-line hypothesis** — prioritising a pivot that unlocks the rest. It only picks from
the reachable frontier; the deterministic Policy Oracle still verifies every hop, and a hop
grants capabilities only when verified, so the LLM cannot invent propagation. With no provider
configured it falls back to the deterministic planner, so the loop never breaks. Configure a
provider with `MINIRED_LLM_*` (see `.env.example`).

### Microservice topology + request-trace diagrams
**Failure cascade** (`minired/cascade.py`, `web/components/FailureCascade.tsx`; on `/chain`
and `/campaigns`): an animated playback of what each injected fault does. For every stage
it shows where the fault entered, the requests the gateway forwarded, the business rule
that broke, the damage, and what it handed over to open the next service. Services turn
red one by one while a damage meter climbs, keeping each impact kind separate. Everything
comes from the run itself. "Compromised" means an invariant broke through that service;
the processes keep running, so the collapse is one of integrity, not uptime.

The sandbox runs as **nine domain microservices behind an API gateway**
(`src/sandbox_target/app/services.py`): `wallet-svc`, `checkout-svc`, `settlement-svc`,
`kyc-svc`, `promo-svc`, `miniapp-registry-svc`, `assistant-svc`, `memory-svc` and
`holds-svc`, each owning its own state namespace and datastore. The gateway (`main.app`)
forwards every request to its owning service over HTTP and records one span per hop,
tagged with the attacker's `X-RedTeam-Session-ID`. `GET /topology` lists the services.

Every campaign and chain report now carries two **Mermaid** diagrams built only from those
spans (`minired/diagram.py`): a **service map** (which microservices each playbook reached,
red = oracle-verified breach, green = blocked by a control) and a **sequence diagram**
(attacker → gateway → service → datastore, one shaded block per hop). The console renders
both in a *Request trace* panel on `/chain` (with a per-hop focus) and `/campaigns`.
Honest scope: services share one process (in-process ASGI), so the control plane and
what-if keep working; it is a realistic topology and request path, not a distributed
system. Run one service alone with
`python -m sandbox_target.app.services wallet-svc --port 8101`.

### Control-prioritisation benchmark (R0.7, pilot)
```bash
python -m minired.benchmark --config config/benchmark/r07_pilot.yaml --out docs/benchmarks/r07
```
Compares severity, graph choke-point and RedRadius what-if orderings, scored by the same
evaluator (a chain re-execution) on the same evaluation scenarios, control set and effort
**cap**. The cap is shared, but some selections spend less than it (see the Spent column).
Ranking inputs differ by arm: the static baselines execute nothing to rank; severity-replay,
graph-replay and the RedRadius chain arm re-execute candidate control sets on the scenario's
chain; the isolated RedRadius arm ranks on all registered primitives, whatever the scenario.
Strategies are pluggable (`minired.benchmark.register_strategy`). Results:
[docs/benchmarks/r07/SUMMARY.md](docs/benchmarks/r07/SUMMARY.md). A pilot on two synthetic
scenarios, not a general result. One run per process at a time. Legitimate-flow pass rate is
`not measured` by the benchmark yet (the chain what-if now applies the business regression gate).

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
#   => 217 passed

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
(findings are deterministic PoCs, never faked). Binds `127.0.0.1` only, and the API is
**unauthenticated**, so do not expose it publicly. Runs against the shared in-process
sandbox are serialized by a lock, which lets concurrent users queue instead of corrupting
each other's state.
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
