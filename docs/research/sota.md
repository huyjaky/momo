# MiniRed — SOTA Research (where the product sits in the 2026 literature)

Compiled 2026-11-25 via SciSpace + Talarion. Consensus quota was exhausted (resets Dec 1),
so the peer-reviewed set is SciSpace-weighted. Companion docs: `app_analysis.md` (the code),
`landscape.md` (reusable repos).

## 1. MiniRed's category — agentic LLM red-teaming — is the hot 2026 field

Direct academic peers (all 2026 unless noted):
- **AgentXploit** — authorized white-box pre-deployment auditing; attacks must act through a
  task-defined attacker interface and be **confirmed by an external verifier** (59.3% e2e). This
  is almost exactly MiniRed's deterministic PoC-Verifier philosophy.
- **MCPRedTeam** — autonomous multi-turn red-teaming for MCP tool invocation; scores tool-call
  traces against configurable safety policies; 3.8x more policy violations than single-turn.
- **Red-MIRROR** (Vietnamese team) — multi-agent pentest with reflective verification +
  knowledge augmentation; evaluated on Vulhub + XBOW.
- **Co-RedTeam** — execution-grounded multi-agent, long-term memory, >60% exploitation.
- **ASPIRE**, **AutoRedTeamer**, **AgenticRed** — automated red-team pipelines (behavior graph /
  lifelong attack memory / self-designing systems).
- Survey: *LLM-Based Intelligent Agents for Cybersecurity* (IEEE Access 2026).

Industry signal: Stripe's **Abuse Research Group** runs "agentic testing + adversary-simulation"
(stripe.com/jobs/search?gh_jid=8172503); OpenAI shipped **GPT-Red** self-play; UK **AISI**
evaluates agentic cyber-risk. Autonomous-pentest benchmarks now span 300 servers, 19 LLMs,
10.7-69.3% success (arxiv.org/abs/2606.13079).

## 2. MiniRed's differentiator — "LLM generates, code adjudicates" — is doubly validated

**2a. Agentic-security side.** Field consensus (Talarion, 2026-09-29): tool-using LLM security
is a *systems-security* problem; model-level safeguards are insufficient, so the answer is
deterministic, fail-closed runtime controls (sandboxing, least privilege, provenance). The
canonical architecture is **CaMeL** — a privileged LLM generating restricted programs + a
quarantined LLM for untrusted content, with capability-gated tool calls
(zylos.ai/research/2026-04-12-indirect-prompt-injection-defenses-agents-untrusted-content).
AgentXploit's "external verifier" is the same instinct.

**2b. Business-logic / invariant-oracle lineage (15 years).** MiniRed's `invariants.yaml` +
Policy Oracle is the modern, plugin/config-driven descendant of a long line:
- **Felmetsger et al. 2010 (USENIX, 191 cites)** — infer behavioral specifications from normal
  operation, then model-check for violations. The seminal work.
- **Stergiopoulos et al. 2016** — combine invariant violation + execution-path classification to
  find logic errors *and* race conditions.
- **Omaraliev et al. 2025 (Django)** — formalizes domain-logic invariants and turns them into
  verifiable **"oracles"** for tests. This is literally MiniRed's Policy Oracle, published 2025.
- **Anota 2025** — business-logic vulns via lightweight annotations (invariant-like).
- **LLM-SID 2026** — LLM-driven business-logic vuln discovery in microservice APIs (88% recall):
  the LLM + business-logic combination MiniRed targets is itself a hot 2026 direction.

## 3. The P1 refund-race (TOCTOU) is well-grounded

- **Semantic Web Racer (2022)** — logic-aware race detection via a trace pattern + race window
  (exactly MiniRed's seeded sandbox window).
- **Raccoon (2020)** — detects *and verifies* race conditions by **replicating the attack** —
  the same "report only what you can reproduce" rule as MiniRed's CONFIRMED-only verdict.
- **Detecting Logic Vulnerabilities in E-commerce (NDSS 2014)** — tracks the payment-status
  invariant = MiniRed's INV-REFUND-LE-PAID.
- **QUIC-er Races (2026)** — TOCTOU persists over HTTP/3, so the class stays relevant.

## 4. Domain tailwind (fintech super-app)

- **VK MAX super-app** (2026-09): mini-apps found with local-storage read/write, JS injection,
  network mediation, token/session control — *exactly* the mini-app <-> gateway trust boundary
  MiniRed models (thehackernews.com/2026/09/threatsday-ai-search-poisoning-ai.html).
- **Visa VVAH** open-source + agent-identity standards for agentic commerce; **Mastercard**
  tightened fraud rules (Jul 2026); India **RBI** reports ~$2.5B digital-fraud losses (2025).
- Regulatory tailwind: **FTC** investigating AI-agent risk; UK AISI funding (£115m).

## 5. What the literature says MiniRed must build next (maps to app_analysis.md §6)

1. **A live LLM planning loop** — every serious peer (Co-RedTeam, Red-MIRROR, AgenticRed,
   AutoRedTeamer) has an LLM observe->hypothesize->act loop with memory/reflection. MiniRed's is
   a stub. This is the credibility gap. → backlog #1.
2. **Prompt injection as P2** — the dominant attack family on tool-using agents is "prompt
   injection + tool-mediated control-flow hijacking" (2026 survey). On-theme and reusable
   (PyRIT/garak/ASPIRE/MCPRedTeam patterns). → backlog #2.
3. **Generalize invariant evaluation** — the Felmetsger->Django-2025 lineage is all about
   evaluating declared invariants, not hardcoding checks. → backlog #3.
4. **Differentiate on APP business-logic, not LLM jailbreaks** — most agentic red-teamers attack
   the model (jailbreaks). MiniRed attacks the *app's* business-logic invariants via an
   assume-breach identity with deterministic money-proof. That is less crowded ground; lean in.

## Sources
Peer-reviewed papers: see the SciSpace table shared in-session (AgentXploit, MCPRedTeam,
Red-MIRROR, Co-RedTeam, ASPIRE, Felmetsger 2010, Stergiopoulos 2016, Omaraliev 2025, Anota 2025,
LLM-SID 2026, Semantic Web Racer 2022, Raccoon 2020, QUIC-er Races 2026, e-commerce logic 2014,
IEEE survey 2026). Industry/current-events via Talarion with source URLs inline above. Figures
and dates are external data, not independently re-verified.
