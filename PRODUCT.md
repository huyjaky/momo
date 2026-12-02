# PRODUCT.md — MiniRed

> Inferred from the build brief + repository (docs/SENTINEL.md, config/playbooks/registry.yaml,
> artifacts/eval/*). No human interview was possible in this automated run; assumptions are
> labelled **[assumed]** and should be confirmed by the team.

## What it is
MiniRed is a **purple-team console** for a fintech super-app (MoMo-class e-wallet). It runs a
**closed detection loop** against a synthetic sandbox target: trigger an attack playbook → detect
the broken business invariant on a live event feed → have an LLM agent reproduce the exploit →
raise a finding as `NEEDS_FIX` → a human fixes the code → **deterministically retest** until the
invariant holds ("fixed") or still breaks ("chưa"). It also benchmarks Abnormal-Detection (AD)
and Root-Cause-Analysis (RCA) methods over real in-process runs.

## Positioning (2026-12-02, see docs/strategy/REPOSITIONING_PROPOSAL.md)
**Counterfactual Financial Exposure Validation.** MiniRed tells you how many VND a specific
assumed compromise moves, which wallets, orders and tenants it touches, and how much each
security control removes. Every figure is proven by re-execution in a synthetic sandbox; none
is estimated. Vulnerability discovery and generic LLM red-teaming are out of scope: tools like
Strix and Promptfoo cover them, and their findings are inputs to MiniRed.

## Unique mechanism (one sentence)
Every finding is a **deterministic proof**: a reproducible PoC (cURL) against a named invariant,
together with the **observed** VND impact it caused. A control's value is certified the same way,
by re-running the scenario with that control on. The LLM's opinion never certifies anything.

## Audience & scene
Security engineers and purple-team operators (red+blue fused). **[assumed]** They work on
dark-mode screens, data-dense, often side-by-side with code and a terminal; they scan for status
and onset, drill into evidence, and trust numbers over prose. Reads happen under focus, not glance.

## What this build must prove
The loop is real and legible: nine playbooks (P1–P9) each map to an invariant; triggering one
surfaces a confirmed finding with a verdict badge, the violated invariant, and a copy-able PoC;
status semantics (NEEDS_FIX / chưa / fixed / NOT_EXPLOITABLE) are unmistakable; the benchmark
charts real AD/RCA numbers; a live anomaly feed streams as it happens.

## Surfaces
- **/** overview — system summary + headline metrics (AD oracle F1, best detector, RCA best Avg@5) + nav.
- **/loop** — the closed-loop console: a card per playbook with Trigger, a findings panel with status
  badges + per-finding Retest, and a live anomaly feed (SSE).
- **/campaigns** — the 9 campaigns + Run → the confirmed finding (verdict, invariant, PoC cURL).
- **/benchmark** — AD + RCA comparison tables and charts from `/api/benchmark.json`.

All surfaces are **Operate** mode (working console), dark-mode-first.

## Brand commitments
- "Purple team" is literal identity: **violet** is the shell accent (red attack + blue defense fused) —
  deliberately *not* the generic neon-green/cyan-on-black SOC look.
- Status is a disciplined signal palette doing real jobs: red = still-broken/critical,
  amber = needs-fix/plausible, green = fixed/healthy, slate = not-exploitable/neutral.
- Vietnamese status words ("chưa" = not yet fixed, "fixed") are shown as the team uses them.

## Constraints
- Frontend is a new `web/` Next.js app (TypeScript, Tailwind, Recharts) consuming the existing
  FastAPI backend at `NEXT_PUBLIC_API_BASE` (default `http://127.0.0.1:8050`).
- Backend is read-only except two additive edits (CORS + `/api/benchmark.json`). Findings are never
  faked; the UI only ever renders what the engine returns.
