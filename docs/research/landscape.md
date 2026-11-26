# MiniRed — Reuse-Repo & Competitive Landscape

Compiled 2026-11-25 by the coordinator via web search (the grok worker assigned this lane hit
its free-tier token limit; the coordinator took it over). **Confirm every LICENSE on the
project's own GitHub LICENSE file before relying on it** — several data points below are from
secondary/vendor sources.

## License verdict table (license is the gating factor for a contest submission)

| Repo | Role | License | Reuse for MiniRed | Risk |
|---|---|---|---|---|
| **PyRIT** (microsoft/PyRIT) | framework for custom attack flows + scoring | **MIT** (secondary srcs) | P2 prompt-injection orchestration + scoring harness | low |
| **garak** (NVIDIA) | scanner of fixed probes | **Apache-2.0** | probe taxonomy for LLM / x-ai-tools attacks | low |
| **promptfoo** | CI/CD eval harness | **MIT** | regression harness so CONFIRMED findings don't rot | low |
| **OWASP OFFAT** | OpenAPI -> BOLA/IDOR/SQLi/mass-assignment | **MIT** | feed `surface_spec` -> auto API-abuse checks | medium (Beta, OAS v3 partial; last push ~2025-09-19) |
| **Infection Monkey** (guardicore/monkey, Akamai) | BAS, lateral-movement map, MITRE ATT&CK | **GPLv3** | ideas only for Blast-Radius graph | **HIGH — copyleft, do NOT ship its code** |
| **BloodHound** (SpecterOps) | identity / attack-path graph | Apache-2.0 *(unconfirmed in this pass)* | model for Blast-Radius path analysis | medium (verify license) |

## Top-5 reuse recommendations (ranked by value for the contest backlog)

1. **PyRIT (MIT)** for the **P2 prompt-injection** lane — it is precisely a "framework for
   custom attack flows + scoring", which maps onto MiniRed's attack executor + Policy-Oracle
   scoring seam. Highest-value, license-safe.
2. **OWASP OFFAT (MIT)** — pass MiniRed's `surface_spec` (OpenAPI) in to auto-generate BOLA/IDOR
   playbooks. Instant breadth beyond P1 with no new attack code per target.
3. **garak (Apache-2.0)** — borrow its probe taxonomy for the `x-ai-tools` surface instead of
   writing injection payloads from scratch.
4. **promptfoo (MIT)** — wire as the CI regression harness (protects the demo slice through the
   final-week scramble; complements app_analysis.md backlog #7).
5. **Blast-Radius graph** — study **BloodHound** (Apache, verify) for the path model and use the
   already-declared **networkx** dependency. **Do NOT embed Infection Monkey code (GPLv3)** —
   reimplement the concept.

## License-incompatibility flags

- **Infection Monkey = GPLv3 (copyleft).** Linking/shipping its code would impose copyleft on a
  contest submission. Use for inspiration only; do not vendor it.
- Everything else core (PyRIT, garak, promptfoo, OFFAT) is **MIT/Apache-2.0** = safe to reuse,
  pending direct LICENSE-file confirmation on GitHub.
- BloodHound's open-source license was not confirmed in this pass (search returned BloodHound
  *Enterprise* marketing) — verify before depending on it.

## Sources
book.st-hakky.com/en/security/llm-red-teaming-tools-comparison ·
promptfoo.dev/blog/promptfoo-vs-pyrit · braintrust.dev/articles/best-llm-red-teaming-tools-2026 ·
arxiv.org/html/2406.11036v1 (garak) · owasp.org/OFFAT · github.com/owasp/OFFAT ·
github.com/guardicore/monkey · akamai.com/infectionmonkey/breach-and-attack-simulation.
