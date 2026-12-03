# Core Workflows and Demo Use Case

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

## 1. Core product workflow (assessment lifecycle)

PROPOSED. Sources: A6.1 §3 (end-to-end workflow); A7.1; R1 §5.2, §8.2.

1. The Security team configures an assessment: system context, synthetic breach profile, financial invariants.
2. *(Target)* AI Ecosystem Reasoning drafts the ecosystem model and exposure scenarios with source
   references. Schema/scope validation runs, then a human reviews and approves the assumptions (FR-12).
3. The assumed compromise is initialized (Compromise Simulator).
4. AI / rule-based planning proposes hypotheses and hop order (FR-13). Authorized sandbox tests
   run through the Safety Proxy.
5. Deterministic verification. Not verified: update observations and retry while budget remains,
   otherwise mark it unverified. Verified: add it to the Verified Attack Graph with an evidence level (FR-08).
6. Aggregate the financial blast radius, per category and per evidence class (FR-05, FR-09).
7. Select candidate controls → counterfactual replay from a comparable state → residual exposure
   → business regression gate (FR-10, FR-11).
8. Compare containment effectiveness → prioritized remediation plan. The team applies a fix →
   regression and exposure retest → residual risk report (FR-16).

## 2. Demo flow (decision-centric)

PROPOSED. Sources: A10.3 §6; R1 §10.

The demo must show **decision support**, not vulnerability finding. Contrast from A10.3 §6:
- "Demo hiện tại": run agent → verify vulnerability → show impact → export finding.
- "Demo đề xuất": judge chooses → AI assesses → verify → judge compares controls → residual risk.

Steps (R1 §10):
1. The judge picks a system context and a synthetic breach profile.
2. AI drafts the model or scenario. Provenance and the review step are shown before execution.
3. Deterministic assessment verifies the exposures within authorized scope.
4. The dashboard shows observed impact, conditional impact, affected entities and evidence, each separately.
5. The judge compares security controls and sees residual exposure, cascade effect and the
   legitimate-business regression result.
6. Export the Financial Exposure & Containment Report with limitations and run IDs.

WOW moment: step 5, "Find the Best Tested Containment" (A10.3 §6). A10.3's P10 example makes the
point: Controls A and B both remove 100% of the financial impact but give different containment.
The product must make that difference visible.

## 3. Flagship scenario: candidates (OPEN, OQ-06)

| Candidate | What the sources say | Status |
|---|---|---|
| **P10** (3 hops, 4 users, 2 tenants, 2,000,000 VND simulated; Tenant Authorization fix gives 100% reduction) | Flagship in A1.4 and the basis of A10.3's demo concept. But P10 is **absent** from `main@c936920` (A16.3 §4.3; repo: no P10 in `src/` or `tests/`), and `LATERAL.md` is not in the repo. R1 §4.1: do not use these figures until the revision and execution evidence are verified | SUPERSEDED as a pitch figure (DD-005); revision question OPEN (OQ-04) |
| **Compromised mini-app partner developer** (`bp-junior-miniapp-dev`, chained what-if) | Reported: 9/9 hops verified, P7 pivot, only P6 on an observed path, most downstream reachability *modeled* (assumes the merchant payload exposes ops credentials). Baseline 1,749,998 VND = observed 999,999 + modeled 749,999. Two of 9 controls (server-side pricing, tenant authorization) bring it to 0 in the tested scenario | PROPOSED basis for the demo, **with** the observed/conditional split (A16.3 §2, §3.2; R1 §6.1). Figures reported, not verified |
| End-to-end scenario with an AI agent causing a *verified* financial state change | Required by A16.3 §4.3. In current code P2 records the `transfer_money` call but does not debit a wallet, so 5,000,000 VND is potential exposure only | PROPOSED requirement (FR-18); not built |

## 4. Demo honesty rules

PROPOSED. Sources: A1.4; A10.3; R1 §10; A16.3.
- Phishing / social engineering is assumed and stated as such.
- Do not call the regex-based assistant a live LLM target, or deterministic replay AI discovery.
- Sandbox figures are "observed in a synthetic sandbox", not production losses. Seeded
  vulnerabilities are disclosed.
- A two-control result is "within the tested scenario", not "all risk removed".
- No real MoMo systems or data.
- Contest submission constraints as paraphrased by ChatGPT (A10.3 §8): video ≤ 3 minutes, slides
  ≤ 10 pages, guide ≤ 1 A4 page, product online for judges. Source rules not in the repo (OQ-12).

## 5. Demo success statement
OPEN (OQ-06): one sentence from the Product Owner. The closest candidate in the sources is "RedRadius
giúp Security Team đưa ra một quyết định remediation tốt hơn, nhanh hơn và dựa trên financial
execution evidence" (A10.3 §10).
