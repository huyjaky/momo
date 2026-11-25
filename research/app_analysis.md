# MiniRed — Deep App Analysis

**Repo:** `C:\Users\huyph\Documents\UC\Momo\minired` · **Env:** conda `minired` (py3.12)
**Contest:** MoMo Tech Contest 2026 · **Deadline:** 2026-12-03
**Analyzed:** 2026-11-25 · Read-only review of the whole tree (no code/config changed)
**Version string:** `1.2.0` (`src/minired/__init__.py:10`, `pyproject.toml:4`)

---

## 0. Executive summary

MiniRed is a **scenario-agnostic AI red-team platform** for fintech super-apps. Its thesis
(`__init__.py:1-9`, `README.md`): consume three plugin contracts — `breach_profile` +
`surface_spec` + `invariants` — and prove business-logic breaches **deterministically**
(a reproducible cURL), with "**AI does generation, code does adjudication**"
(`docs/ARCHITECTURE.md:71-73`).

**What is genuinely strong**
- The **contract/pipeline skeleton is clean and real**: one source-of-truth model file
  (`contracts.py`), one Protocol per component (`engines.py`), one YAML/JSON reader
  (`config_loader.py`), env-driven settings (`settings.py`). DRY is actually honored.
- The **P1 refund-race (TOCTOU) slice works end-to-end today** and emits real artifacts
  (`artifacts/refund-race-p1/*`, generated today 2026-11-25). The finding is deterministic
  and the cURL PoC is reproducible — the differentiating claim is demonstrated for one case.
- **Safety-by-construction**: the sandbox is synthetic/in-memory, and *all* egress funnels
  through one `SafetyProxy` with a host whitelist + traffic tagging.

**What is hollow (the gap between pitch and code)**
- **The "AI core" does not exist in the runtime.** The Multi-Hop Planner
  (`planner.py`) is a deterministic rule-based stub with **no LLM call**; the `anthropic`
  SDK is a declared dependency but is **never imported** anywhere in `src/`.
- **One of nine playbooks is implemented** (P1). P2–P9 are registry rows + interfaces only.
- The **Policy Oracle hardcodes 2 of 6 invariants** (`oracle.py:36-39`); the other 4 are
  silently skipped. `Invariant.rule` (the declarative expression) is **never evaluated**.
- Several headline features are **defined but dead**: kill-switch thresholds (not enforced),
  compromise-reachability (computed, never consumed), the campaign `playbook:` field
  (ignored), and the `dashboard/` web UI (documented, absent).

**Top-3 backlog to a credible demo (full table in §6)**
1. **Wire a real LLM into the Multi-Hop Planner** (`planner.py`) behind the existing
   `plan()` signature so the "AI observe→hypothesize→propose" loop is actually live. This is
   the single highest-impact item — right now the product's named centerpiece is a stub.
2. **Implement a 2nd playbook end-to-end** (P2 indirect prompt-injection is the best story
   for an *AI* red-team contest) to prove "scenario-agnostic ≠ one hardcoded attack".
3. **Make the Policy Oracle general** — evaluate `Invariant.rule` instead of the id→function
   dispatch, so onboarding an invariant needs no code change (the core product promise).

---

## 1. Architecture & data-flow

### 1.1 The plugin-contract pipeline

The whole system is one linear async pipeline driven by `CampaignOrchestrator.run_async`
(`orchestrator.py:34-75`). The canonical order (`engines.py:7-9`):

```
surface_spec + breach_profile + invariants   (3 plugin contracts, loaded as data)
        │
  [Recon]        OpenAPISurfaceMapper.map()         → SurfaceSpec      recon.py:8-35
        │
  [Compromise]   CompromiseSimulator.simulate()      → CompromisedState recon.py:38-57
        │
  [Plan]         DeterministicPlanner.plan()          → Plan            planner.py:33-65
        │
  [Execute]      ATTACKS[playbook](proxy)  ──▶ SafetyProxy ──▶ sandbox  attacks.py / proxy.py
        │                                    (only egress; tags + records every hop)
  [Adjudicate]   PolicyOracle.evaluate(before, after) → list[PolicyVerdict]  oracle.py:42-51
        │
  [Verify]       PoCVerifier.verify()                 → Finding (+ cURL)  verifier.py:11-27
        │
  [Assess]       BlastRadiusAnalyzer.analyze()        → BlastRadiusReport analyzer.py:7-21
        │
  [Bus]          _write_artifacts() → artifacts/<name>/{surface_map,attack_trace,
                 finding,blast_radius}                 orchestrator.py:80-89
```

### 1.2 Concrete trace (the one path that runs today: `config/campaigns/refund_race.yaml`)

1. **Target binding** (`orchestrator.py:53-61`): campaign `target.asgi_app`
   = `sandbox_target.app.main:app` is imported and mounted **in-process** via
   `httpx.ASGITransport` — no network server needed. `base_url` becomes `http://test`;
   scope hosts = `config.scope.hosts ∪ settings.scope_hosts ∪ {"test"}`.
2. **Recon** (`recon.py:11-35`): parses `config/surface_specs/example.superapp.openapi.yaml`
   → 3 endpoints, 2 `x-ai-tools` (`transfer_money` sensitive, `get_transactions`),
   3 `x-trust-boundaries`. Output cached to `surface_map.json`.
3. **Compromise** (`recon.py:41-57`): breach `bp-junior-miniapp-dev` holds scopes
   `{miniapp:read, miniapp:write, sandbox:deploy}`. Reachable = endpoints whose
   `required_scopes ⊆ granted`. **Note:** `/wallet/refund` needs `wallet:refund`, which the
   junior dev does **not** hold → it is *not* in `reachable_endpoints`, yet the attack calls
   it anyway (see §2 "reachability is computed but never consumed").
4. **Plan** (`planner.py:34-65`): reads `config/playbooks/registry.yaml`, picks the first
   playbook whose `targets` intersect the loaded invariant ids → **P1**. Builds a
   **hardcoded** refund-TOCTOU `Hypothesis` and a `Plan` with remediation copy.
5. **Execute** (`attacks.py:12-32`, `run_refund_race`): reset → top-up 100 000 → create a
   50 000 order → read `/state` (before) → fire **two concurrent** `POST /wallet/refund` via
   `asyncio.gather` → read `/state` (after). Every call recorded as an `AttackStep`.
6. **Adjudicate** (`oracle.py`): `INV-REFUND-LE-PAID` → `refunded_total(100000) > paid(50000)`
   → **violated**; `INV-LEDGER-ZERO` → ledger nets to 0 → not violated (see §2 note).
7. **Verify** (`verifier.py`): any violation ⇒ `verdict=CONFIRMED`, `severity=CRITICAL`,
   PoC = cURL for every hop.
8. **Assess + bus**: `BlastRadiusReport` + four JSON/JSONL artifacts written.

**Evidence it runs (today's artifacts):** `finding.json` shows `paid=50000`,
`refunded_total=100000`, wallet `50000 → 150000`, `verdict=CONFIRMED`,
`invariant_violated=INV-REFUND-LE-PAID`, `cwe=CWE-362`, created_at `2026-11-25T15:18:57Z`.
`attack_trace.jsonl` shows both refunds returning HTTP 200.

### 1.3 Data contracts (the "bus")

`contracts.py` defines every shape once (Pydantic v2): config layer (`BreachProfile`,
`SurfaceSpec`/`Endpoint`/`AITool`, `Invariant` — `:38-81`), engine artifacts
(`CompromisedState`, `Hypothesis`, `AttackStep`/`AttackPath`, `PolicyVerdict`, `Finding`,
`BlastRadiusReport` — `:87-161`), campaign (`CampaignConfig`, `CampaignState` — `:164-179`).
Two enums gate severity/verdict (`Severity`, `Verdict` — `:21-32`). The artifact bus is the
`artifacts/<name>/` folder of JSON contracts (`orchestration/topology.yaml:29-32`,
`orchestrator.py:80-89`) — agents hand off by file, no shared memory.

---

## 2. REAL vs STUB — honest component inventory

| Component | File | Status | Reality |
|---|---|---|---|
| Shared contracts | `contracts.py` | **REAL** | Complete Pydantic models; the backbone. |
| Engine interfaces | `engines.py` | **REAL (interface only)** | 8 `Protocol`s; `MultiHopPlanner` openly marks `hypothesize()`/`next_action()` as the "not yet implemented" LLM seam (`engines.py:50-75`). |
| Config loader | `config_loader.py` | **REAL** | `read_structured` + 2 loaders. **Missing** `load_surface_spec` (see drift below). |
| Settings | `settings.py` | **REAL (partly dead)** | Loads env; but kill-switch fields are never read. |
| Surface Mapper | `recon.py:8-35` | **REAL** | Genuine OpenAPI→SurfaceSpec incl. `x-ai-tools`, `x-trust-boundaries`. |
| Compromise Simulator | `recon.py:38-57` | **REAL but orphaned** | Computes reachability correctly, but output is never consumed (below). |
| **Multi-Hop Planner** | `planner.py` | **STUB (deterministic)** | **No LLM.** Rule-based playbook pick; `Hypothesis` is **hardcoded** to refund-TOCTOU regardless of which playbook wins (`planner.py:51-57`). `state` arg is accepted but unused. |
| Safety Proxy | `proxy.py` | **REAL (core subset)** | Host-scope enforcement, `X-RedTeam-ID` tagging, concurrency semaphore, hop recording, `to_curl`. No rate/kill logic. |
| **Policy Oracle** | `oracle.py` | **STUB (hardcoded dispatch)** | id→function dict for **2 of 6** invariants (`oracle.py:36-39`); `Invariant.rule` never parsed; unknown ids silently skipped (`oracle.py:48-50`). |
| PoC Verifier | `verifier.py` | **REAL (minimal)** | Deterministic CONFIRMED/FAILED + cURL packaging. No PLAUSIBLE path is ever produced. |
| Blast-Radius Analyzer | `analyzer.py` | **STUB (hardcoded)** | Returns **literal** asset/boundary/flow lists (`analyzer.py:15-20`), not derived from the attack path or surface. No graph. |
| Orchestrator | `orchestrator.py` | **REAL (single-playbook)** | Wires the pipeline; hard-fails on any non-P1 playbook (`orchestrator.py:48-51`). |
| CLI | `cli.py` | **REAL (one command)** | `run` only; exit 1 iff a finding is FAILED. |
| Sandbox target | `sandbox_target/app/main.py` | **REAL** | FastAPI in-memory super-app with a deliberately widened TOCTOU window (`RACE_WINDOW`, `main.py:19,71`). |
| Playbooks | `attacks.py` | **1 of 9** | `ATTACKS = {"P1": run_refund_race}` (`attacks.py:35`). P2–P9 exist only as registry rows. |

### 2.1 The three claims the task flagged — confirmed with citations

- **Planner is a deterministic stub, no LLM.** `planner.py:1-7` self-labels
  `shortcut: rule-based selection for the MVP slice`. Selection = `next(pb … set(targets) &
  inv_ids, playbooks[0])` (`:43-46`). The `Hypothesis` text is a literal refund-race string
  (`:51-57`) — it would be **wrong** for any other playbook. No `anthropic`/`openai`/
  `litellm` import exists anywhere in `src/` (verified by grep; only `anthropic_api_key`
  appears, as an unused settings field, `settings.py:20`).
- **Oracle is per-invariant hardcoded checks, not a rule evaluator.** `_CHECKS` maps only
  `INV-REFUND-LE-PAID` and `INV-LEDGER-ZERO` to Python functions (`oracle.py:36-39`). The
  other four invariants in `invariants.example.yaml` (`INV-TENANT-ISOLATION`, `INV-KYC-LIMIT`,
  `INV-TOOL-INTENT`, `INV-AMOUNT-SERVERSIDE`) produce **no verdict at all**.
- **Only P1 is implemented; P2–P9 are interface-only.** `attacks.py:35`; orchestrator raises
  `NotImplementedError … MVP ships P1 only` for anything else (`orchestrator.py:48-51`).

### 2.2 Additional dead/orphaned wiring (found during the read)

- **Compromise reachability is computed but never used.** `reachable_endpoints` /
  `reachable_tools` are written in `recon.py:52-53` and **read nowhere** (grep: only
  definition sites). The planner ignores `state`; the attack calls `/wallet/refund`
  directly even though the breach profile can't reach it. So the headline "prove what a
  foothold can reach" is not actually enforced or proven by code — it is narrated.
- **The campaign `playbook:` field is ignored.** `CampaignConfig.playbook` exists
  (`contracts.py:170`) and `refund_race.yaml:10` sets `playbook: P1`, but the orchestrator
  never reads `config.playbook` — the planner re-derives the playbook from invariant overlap.
  Set `playbook: P4` in the campaign and P1 still runs. Dead config.
- **Kill-switch thresholds are defined but not enforced.** `max_rps`, `kill_latency_pct`,
  `kill_5xx_pct`, `kill_cpu_pct` (`settings.py:31-34`, `.env.example:15-18`) are referenced
  **only** in settings/.env — no proxy or orchestrator code reads them. The sole live control
  is the concurrency `Semaphore(max_concurrent_requests)` (`proxy.py:33,46`). Comments
  promise "pause if p95 latency +30%" etc.; nothing pauses.
- **Declared-but-unused dependencies** signal planned-not-built features:
  `anthropic` (LLM — the core!), `networkx` (attack graph for blast-radius), `jsonschema`
  (contract validation — pydantic is used instead), `tenacity` (retry), `rich` (CLI uses
  plain `typer.echo`). None are imported in `src/` (verified).
- **Doc/code drift (minor, but it undercuts a demo):**
  - `docs/ARCHITECTURE.md:54` lists `config_loader.load_surface_spec` — **that function does
    not exist**; surface specs load via `OpenAPISurfaceMapper.map()`.
  - `README.md:41` and `:56-58` describe a `dashboard/` "run-a-campaign web UI" — **no
    `dashboard/` folder exists**.
  - Model-name drift: `.env.example:6` says `claude-opus-4-8`; `settings.py:21` &
    `topology.yaml:7` say `claude-opus-5-5`; `README.md:55` & `ARCHITECTURE.md:90` say
    "Opus 4.8". Pick one before anyone reads them side by side.
  - `INV-REFUND-LE-PAID.rule` references `order.paid_total` (`invariants.example.yaml:14`)
    but the sandbox field and the oracle check use `paid` (`oracle.py:17`,
    `main.py:57`). Harmless today (rule text is never executed) — but it is exactly the
    mismatch a general evaluator (§6 item 3) would trip over.

### 2.3 One subtle correctness note on the demo (worth knowing before you present)

`INV-LEDGER-ZERO` does **not** catch the theft. The sandbox writes a *balanced* double-entry
pair for every refund (`main.py:75-76`), so after a double refund the ledger still nets to 0
(`finding.json` → `ledger_sum: 0`, `violated: false`). Only `INV-REFUND-LE-PAID` fires. This
is realistic (balanced books can still hide fraud) and is a *good* talking point — but don't
claim "the ledger invariant caught it"; the refund-ceiling invariant did.

---

## 3. Gaps vs the v1.2 product vision

Vision (`__init__.py:3-9`, `README.md:8-25`): **scenario-agnostic / plugin-based**, two
pillars — **Blast-Radius Simulator** (assume-breach) and **Multi-Hop Attack Planner**
(LLM `observe→hypothesize→propose` lateral movement).

| Vision claim | Reality | Gap size |
|---|---|---|
| "no per-target code; drop 3 files" | True for recon/compromise; **false** downstream — a new target needs a new `ATTACKS` entry + often new oracle checks. | **Large** |
| Multi-Hop Planner = LLM loop steered by observations | Deterministic single-shot pick; `hypothesize()`/`next_action()` unimplemented; no multi-hop iteration (the "path" is one scripted attack, not a planned chain). | **Large (the centerpiece)** |
| Blast-Radius Simulator from `breach_profile` | Reachability computed then ignored; report fields hardcoded; no reachability graph (`networkx` unused). | **Large** |
| "Policy Oracle only checks invariants, so engine is business-agnostic" | Oracle is *code per invariant*, not *interpreter of invariants*; 4/6 unchecked. | **Medium-Large** |
| 9 playbooks across both pillars | 1 implemented (a `multi_hop` one); **zero** `blast_radius`-pillar playbooks (P3/P7/P9) run. | **Large** |
| Multi-agent orchestration (Opus leader + Codex/Grok/Gemini workers) | `topology.yaml` is descriptive only; no code dispatches workers; handoff "bus" is just the artifacts folder a single process writes. | **Medium** (fine for a demo if framed as the dev-time topology, not a runtime feature) |
| Regression & retest loop (`ARCHITECTURE.md` M→O) | Not implemented; artifacts are overwritten per run, no baseline/retest. | **Medium** |

**Net:** the *frame* (contracts, pillars, pipeline) is fully realized; the *intelligence*
(LLM planning, general invariants, breadth of playbooks, real blast-radius graph) is not.

---

## 4. Security / safety posture

Strong by construction for a red-team tool, with two "defined-not-enforced" holes.

**Enforced (real):**
- **Synthetic-sandbox-only.** Target is in-memory FastAPI, "every value is fake"
  (`main.py:1-6,22-27`). No real system is ever touched in the P1 path.
- **Single egress / scope whitelist.** `SafetyProxy.request` is the *only* HTTP path; it
  `urlparse`s the full URL and refuses any host not in `scope_hosts`, raising `PermissionError`
  (`proxy.py:35-42`). Default whitelist `127.0.0.1,localhost` (`settings.py:30`).
- **Traffic tagging.** Every request carries `X-RedTeam-Session-ID: RT-<uuid8>`
  (`proxy.py:46-47`, `orchestrator.py:58`) so a real blue team could filter/kill red traffic.
- **Concurrency cap.** `asyncio.Semaphore(max_concurrent_requests=20)` bounds in-flight
  requests (`proxy.py:33,46`).
- **Full auditability.** Every hop → `AttackStep` with request/response/ts → `attack_trace.jsonl`
  + reproducible cURL (`proxy.py:49-58,68-77`).

**Defined but NOT enforced (the honest caveats):**
- **Kill-switch is cosmetic.** `max_rps` and the three `kill_*_pct` thresholds are never read
  (`settings.py:31-34`). There is no RPS limiter, no latency/5xx/CPU watchdog, no "pause"
  state transition — despite `CampaignState.status` supporting `paused|killed`
  (`contracts.py:176`). **For the demo, either implement a thin RPS+5xx guard or stop
  advertising the kill-switch.**
- **`/admin/reset` and `/state` are unauthenticated** on the sandbox (`main.py:85-97`). Fine
  for a synthetic target, but the Policy Oracle *depends* on reading full `/state`
  (`attacks.py:18,23`) — a real target won't expose that, so the oracle's before/after model
  needs a different observation strategy off-sandbox.
- **PoC cURLs embed the live redteam header** (`finding.json:11-17`) — expected, but worth a
  note if findings are shared.

**No destructive capability present** (no DoS tooling, no mass-targeting, no evasion) —
consistent with authorized, sandboxed security testing.

---

## 5. Test coverage

**6 tests, 2 files** (`pyproject.toml` → `pytest-asyncio` auto mode):

`tests/test_contracts.py` (4, no network):
1. `test_breach_profile_roundtrip` — Pydantic round-trip.
2. `test_finding_enum_values` — enum string values.
3. `test_example_invariants_load` — example invariants load & have `id`/`rule`.
4. `test_example_breach_profile_load` — example breach profile loads.

`tests/test_mvp_refund_race.py` (2, end-to-end in-process ASGI):
5. `test_refund_race_confirmed` — full campaign ⇒ `CONFIRMED`, `invariant=INV-REFUND-LE-PAID`,
   PoC contains `/wallet/refund`.
6. `test_refund_race_has_evidence` — finding carries before/after wallet evidence.

**What's covered:** contract serialization, config loading, and the **one golden-path**
P1 campaign (the most valuable test — it guards the demo).

**Untested (notable holes):**
- **Planner selection logic** — no test that a different invariant set selects a different
  playbook, or the `playbooks[0]` fallback, or the (dead) `state` arg.
- **Oracle other invariants** — `_check_ledger_zero` and all 4 unimplemented invariants have
  zero coverage; no test asserts "unknown invariant id ⇒ skipped".
- **Blast-radius analyzer** — `analyze()` (empty-findings vs confirmed branches) untested.
- **CLI exit paths** — `cli.run`, especially the `Exit(code=1)` on a FAILED verdict, untested.
- **Recon `callable_by` filter** — the `not t.callable_by or role in t.callable_by` tool-
  reachability branch (`recon.py:54-56`) and the scope-subset endpoint filter are untested.
- **SafetyProxy scope enforcement** — no test that an out-of-scope host raises `PermissionError`
  (the key safety control!), and no test of `to_curl` formatting.
- **Negative/failure path** — no test where the race *doesn't* fire (e.g. `RACE_WINDOW=0`)
  producing a FAILED finding.

A single `test_safety_proxy_blocks_out_of_scope` + an oracle "unknown id skipped" test would
cover the two highest-value gaps cheaply.

---

## 6. Prioritized backlog → credible contest demo by 2026-12-03

Ranked by **impact ÷ effort**. "Impact" = how much it closes the pitch↔code gap for judges.

| # | Item | Why it matters | Effort | Files |
|---|---|---|---|---|
| **1** | **Wire a real LLM into the Multi-Hop Planner** behind the existing `plan()` (and fill `hypothesize()`): LLM observes `CompromisedState`+`SurfaceSpec`+`invariants`, proposes the playbook/hypothesis. Keep code-as-adjudicator. | The product's *named centerpiece* and the entire "AI" story is currently a stub. One live LLM call makes the demo honest. `anthropic` is already a dep + `anthropic_api_key` already in settings. | **M** | `planner.py`, `settings.py` |
| **2** | **Implement a 2nd playbook end-to-end — P2 indirect prompt-injection** (`INV-TOOL-INTENT`). Add sandbox AI-assistant tool endpoints + `run_prompt_injection` in `ATTACKS` + an `INV-TOOL-INTENT` oracle check. | Proves "scenario-agnostic ≠ one hardcoded attack" **and** it's an *AI-vs-AI* attack — the most on-theme story for an AI red-team contest. | **M-L** | `attacks.py`, `oracle.py`, `sandbox_target/…`, `surface_specs` |
| **3** | **Generalize the Policy Oracle** to evaluate `Invariant.rule` (safe expression evaluator over before/after state) instead of the id→fn dispatch. Fix the `paid_total`/`paid` mismatch. | This *is* the "business-agnostic engine" promise — onboarding an invariant must not need code. Unlocks the 4 currently-skipped invariants. | **M** | `oracle.py`, `invariants.example.yaml` |
| **4** | **Consume compromise reachability**: gate planned actions on `reachable_endpoints`/`reachable_tools`, and have the planner mark a hop as a **boundary crossing** when it reaches beyond granted scope. | Makes "assume-breach blast radius" real instead of narrated; turns the junior-dev→wallet-refund jump into a *proven* privilege crossing. | **S-M** | `planner.py`, `attacks.py`, `analyzer.py` |
| **5** | **Enforce a thin kill-switch**: RPS limiter + 5xx-rate guard in `SafetyProxy` that flips `CampaignState.status='paused'`. Or remove the thresholds from the pitch. | Closes the biggest "defined-not-enforced" credibility hole in the safety story. | **S** | `proxy.py`, `orchestrator.py`, `settings.py` |
| **6** | **Real Blast-Radius output**: derive `affected_assets`/`broken_boundaries` from the actual `AttackPath`+`SurfaceSpec` (use the declared `networkx` dep for a small reachability graph) instead of literals. | The second pillar currently returns constants; judges will notice. | **M** | `analyzer.py` |
| **7** | **Fill test gaps** (§5): proxy out-of-scope block, oracle unknown-id skip, planner selection, CLI exit-1. | Protects items 1–6 from regressing during the final-week scramble. | **S** | `tests/…` |
| **8** | **Doc/config hygiene**: remove/repair `load_surface_spec` & `dashboard/` references, unify model names, align `playbook:` field (consume it or drop it). | Cheap polish; prevents a judge catching an obvious inconsistency. | **S** | `docs/`, `README.md`, `orchestrator.py` |

**Suggested week-of-deadline cut line:** items **1–3** are the demo-defining trio; **4–5** are
high-leverage credibility fixes; **6–8** are polish. If time collapses, **ship 1 + 3 + the P1
slice you already have**, and *reframe* (not hide) the rest as "interface-ready, next sprint."

---

## Appendix A — File map (what was read)

Engine: `contracts.py`, `engines.py`, `settings.py`, `config_loader.py`, `recon.py`,
`proxy.py`, `planner.py`, `attacks.py`, `oracle.py`, `verifier.py`, `analyzer.py`,
`orchestrator.py`, `cli.py`, `__init__.py`. Target: `sandbox_target/app/main.py`.
Config: `campaigns/refund_race.yaml`, `invariants/invariants.example.yaml`,
`breach_profiles/junior_miniapp_dev.example.yaml`,
`surface_specs/example.superapp.openapi.yaml`, `playbooks/registry.yaml`.
Orchestration: `topology.yaml`. Tests: `test_contracts.py`, `test_mvp_refund_race.py`.
Docs/build: `ARCHITECTURE.md`, `README.md`, `pyproject.toml`, `environment.yml`,
`.env.example`. Artifacts (today's run): `finding.json`, `blast_radius.json`,
`surface_map.json`, `attack_trace.jsonl`.

## Appendix B — Quick verdict

A **well-architected skeleton with one honest, working vertical slice (P1)** and a
**genuinely absent AI core**. The contracts/pipeline/safety scaffolding is demo-ready and
clean; the planning intelligence, invariant generality, and playbook breadth are not yet
built. The fastest path to a *credible* (not inflated) contest demo is to make the one thing
the product is named for — the AI Multi-Hop Planner — actually call an LLM, then widen to a
second, AI-flavored playbook.
