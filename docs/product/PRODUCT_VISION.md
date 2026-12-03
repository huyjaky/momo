# Product Vision, Customers and Differentiation

Status: APPROVED (2026-12-03, Product Owner) — product context PC-001.

> Reviewer rule: nothing here binds until the Product Owner confirms it (column "PO").
> "Status" records how the item stands **in the sources**. Citation keys are explained in
> [README.md](README.md#citation-keys).

## 1. Positioning

| ID | Statement | Status | Sources | PO adoption evidence | PO |
|---|---|---|---|---|---|
| V-01 | **AI-Powered Counterfactual Financial Exposure Validation for Fintech Ecosystems.** "AI hỗ trợ hiểu hệ sinh thái và hình thành exposure hypotheses. Deterministic execution xác minh các vi phạm và financial consequences. Counterfactual analysis đánh giá security controls để hỗ trợ containment decisions." | PROPOSED (latest) | R1 §2; A3.3; A5.1; A10.3 §10 ("AI-Powered Financial Exposure Validation for Fintech Ecosystems") | U2/U4: PO asked for the prompt carrying this direction and extended it. U15: PO says the prompt was sent to Claude. U16: PO asks which parts were "build sai hướng", i.e. measures against this direction | No |
| V-02 | Central question: "If one identity is compromised, how much financial exposure does it create across our ecosystem, and what should we fix first to contain it?" | PROPOSED | A5.1; narrowed in A10.3 §6: "Nếu một security compromise xảy ra, nên ưu tiên security control nào để giảm thiểu hậu quả tài chính trên toàn hệ sinh thái?" | as V-01 | No |
| V-03 | Story line: "AI understands the ecosystem. Deterministic execution proves the financial consequences. Counterfactual analysis identifies the most effective tested containment." Usable as a claim **only after each clause is proven** | PROPOSED | A14.4 §10; R1 §14 | — | No |
| V-04 | The value is decision support: "biến security findings thành business decisions", not finding more vulnerabilities. Product moves from "Vulnerability Discovery Platform" to "Financial Exposure Decision Support Platform" | PROPOSED | A10.3 §10; A6.1 §7 | — | No |
| V-05 | Name **RedRadius**, tagline "One compromise. Every consequence." | PROPOSED; renaming **OPEN** (OQ-02) | A9.1; R1 §2 ("Tên RedRadius được dùng như tên đề xuất; việc đổi tên chính thức không thuộc phạm vi review này") | U16: PO calls the codebase "RedRadius". PO setup brief uses RedRadius | No |

Superseded or rejected positioning (detail in [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md)):
- SUPERSEDED: "Assume-Breach & Financial Blast Radius Assessment for Fintech Ecosystems" and
  "AI-Powered Financial Exposure Validation: From compromised identity to verified financial impact"
  (A1.4). A3.3 narrowed them to "Counterfactual Financial Exposure Validation".
- REJECTED (in sources): "Autonomous AI Red-Teaming Platform đa năng" (A1.4; A10.3 §10; R1 §2 "không quay
  lại generic Autonomous AI Red-Teaming"). **Conflicts with the PO's setup brief**, which calls RedRadius
  "an autonomous AI red-teaming product" (C-01, OQ-01).

## 2. Target customers and users

| ID | Item | Status | Sources |
|---|---|---|---|
| CU-01 | Customers: fintech / e-wallet / super-app / digital-banking operators with interconnected services, mini-apps, merchants, AI assistants with payment tools (MoMo-class) | PROPOSED | A1.4; RP Deliverable 2 |
| CU-02 | Primary user (operator): Security / Payment Platform Engineer | PROPOSED | R1 §9.3 |
| CU-03 | Report consumers: CISO / Head of Risk (prioritise remediation budget); Engineering team (which control first); Risk Management (financial impact backed by execution evidence) | PROPOSED | R1 §9.3; A10.3 §2 |
| CU-04 | Wider user list from the first answer: AppSec, Red Team, Security Architecture, Risk Team | SUPERSEDED by CU-02/03 (narrower) | A1.4 |
| CU-05 | End users benefit only indirectly (assets protected). The product does not serve wallet users directly | PROPOSED | A10.3 §2 |

## 3. Customer problems

| ID | Problem | Status | Sources |
|---|---|---|---|
| PB-01 | Security reports give vulnerability counts and severities; teams still have to work out which findings matter financially and what to fix first | PROPOSED | A10.3 §2; A5.1 |
| PB-02 | After one identity/component is compromised, nobody can say how far it spreads across trust boundaries and how much money is exposed | PROPOSED | A1.4; A5.1; A10.3 §4 |
| PB-03 | Remediation options are not compared by verified financial containment; fixing everything is costly | PROPOSED | A3.3; A14.4 §2 |
| PB-04 | A control that blocks the attack may also break legitimate payments | PROPOSED | A14.4 §6; R1 §8.2 |
| PB-05 (risk to the product) | Onboarding a new ecosystem (trust model, invariants, sandbox, control toggles) is expensive manual work | OPEN (OQ-09) | A10.3 §2; R1 §9.3 |

## 4. Differentiation

| ID | Statement | Status | Sources |
|---|---|---|---|
| DF-01 | The individual capabilities are **not** new: cross-system attack paths, blast radius, fintech focus, financial quantification, what-if and prioritized remediation all exist elsewhere (XM Cyber, SafeOps, Axio/FAIR, NodeZero, Kovrr, BAS/CTEM) | PROPOSED | A1.4; A10.3 §5; A14.4 §7; R1 §9.1 |
| DF-02 | Differentiation **hypothesis**: the combination of AI-assisted assessment + executable financial invariants + counterfactual financial-state verification of controls, on a fintech ecosystem | PROPOSED (hypothesis, not a proven USP) | A10.3 §5; A14.4 §7 |
| DF-03 | Required wording for claims: "Trong phạm vi tài liệu công khai đã khảo sát, chưa xác lập được một giải pháp có cùng workflow… Đây là differentiation hypothesis cần kiểm chứng, không phải tuyên bố độc quyền hoặc first-to-market." Never "competitors only measure paths, not money" | PROPOSED | R1 §9.1 |
| DF-04 | Relationship to existing tools: Strix / Codex Security / Cloudflare / NodeZero / Pentera for discovery; Promptfoo / PyRIT for AI security testing. RedRadius reuses their findings and does not rebuild them. External tools are optional inputs, never hard dependencies | PROPOSED | A3.3; A6.1 §7; A7.1; R1 §9.1 |
| DF-05 | Do not duplicate Xanima / XoRa Evaluation / XoRa Resolve. Use them only as context; no proprietary code or data | PROPOSED | U1; A1.4; S1 (critical requirements); R1 §9.1, §13 |
| DF-06 | Competitors to answer in the pitch: Strix, XM Cyber, SafeOps, FAIR (and NodeZero, Kovrr) | PROPOSED | A10.3 §7–8; A14.4 §7 |

## 5. Business objectives

| ID | Objective | Status | Sources |
|---|---|---|---|
| BO-01 | Reach the Top 5 of MoMo Tech Day 2026 (theme "Human Centered. AI Powered.") | PROPOSED (implicit in every PO question) | U10; A10.3 |
| BO-02 | Judging criteria (as paraphrased by ChatGPT from the contest rules, Điều 18): creativity; quality & completeness; impact potential. AI must be a core value-creating component, not an add-on | PROPOSED; **source not in repo** (OQ-12) | A10.3 §1, §3; A14.4 §3 |
| BO-03 | Three kinds of value must coexist: product value (findings → remediation decisions by financial exposure), AI value (less effort or better quality in understanding context and forming hypotheses, with evidence), security value (verified financial state changes, observed vs conditional exposure kept apart, controls validated without breaking legitimate operations) | PROPOSED | R1 §2 |
| BO-04 | Strategy: stop brainstorming, no further pivot, no scope expansion. "Một demo nhỏ nhưng có giá trị thật, chạy được và trung thực" | PROPOSED | A10.3 §9–10; A14.4 §10; A16.3 §9; R1 §14 |
| BO-05 | Show ROI for the security team (assessment time, manual effort, remediation effectiveness, onboarding effort, decision quality) | PROPOSED; not measured | A10.3 §2 |

Open questions: OQ-01, OQ-02, OQ-03, OQ-05, OQ-12 in [README.md](README.md#open-questions).
