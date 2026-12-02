# MiniRed — Repositioning & Architecture Proposal

> Phạm vi: review source code + research + architecture proposal. **Không sửa source code** trong giai đoạn này (theo yêu cầu §10).
> Ngày: 2026-12-02. Codebase: nhánh `fix/sentinel-exploit-confirmation` (= `origin/main` + 1 commit fix Sentinel `5565547`).
> Submission deadline (team xác nhận): **2026-12-03** — roadmap P0 vì vậy giới hạn ở những gì làm được trong ~1 ngày.

## Tóm tắt điều hành (TL;DR)

**Verdict: REPOSITION — kèm thu hẹp phạm vi mạnh, không phải pivot.**

1. Hướng **"Counterfactual Financial Exposure Validation"** là hướng có khoảng trống thị trường rõ nhất mà nghiên cứu tìm được: các sản phẩm BAS / Attack Path Management / Autonomous Pentest hiện **đo paths, hosts, files** chứ không đo **tiền**; các sản phẩm Cyber Risk Quantification (Kovrr, SAFE, FAIR-CAM) đo tiền nhưng **bằng mô hình**, không bằng re-execution. Chưa tìm thấy sản phẩm nào kết hợp *observed financial impact* + *ledger invariant oracle* + *counterfactual re-execution theo từng control* (chi tiết §6, nguồn kèm theo).
2. **Nhưng code hiện tại chưa hiện thực hướng đó.** Ba tiền đề quan trọng của tài liệu repositioning **không tồn tại** trong repo: `LATERAL.md`, `DEPLOY.md`, playbook **P10** và **What-if Analysis**. Số liệu "3 hops / 4 users / 2 tenants / 2.000.000 VNĐ" **không thể xác minh** và **không được dùng trong pitch**.
3. Những gì đang thật sự chạy: 9 playbook **độc lập, single-hop, mỗi playbook tự reset sandbox** (nên không thể nối chuỗi), một Policy Oracle tất định tốt, Safety Proxy có guardrail thật, vòng retest Sentinel, và benchmark AD/RCA (có vấn đề phương pháp).
4. Thay đổi tối thiểu có giá trị nhất trước submission: **(a)** Financial Impact Extractor tính VNĐ quan sát được từ before/after mà các playbook đã ghi; **(b)** Control toggles do control plane sở hữu (không qua attacker proxy); **(c)** What-if runner single-control re-execution; **(d)** reframe pitch + dashboard một trang "Financial Exposure Report". AD/RCA và benchmark model → DEPRIORITIZE.

---

## Deliverable 1 — Current State Assessment

### 1.1 Kiến trúc hiện tại (đã đối chiếu code)

Pipeline `recon → compromise → plan → execute(SafetyProxy) → oracle → verify → blast radius`, mỗi bước là một `Protocol` trong `src/minired/engines.py`, wired bởi `CampaignOrchestrator.run_async` (`src/minired/orchestrator.py`). Mỗi campaign chạy **đúng một playbook** và sinh **đúng một Finding**.

### 1.2 Bảng năng lực — implemented / partial / simulated / missing

| Capability | Trạng thái | Bằng chứng trong code |
|---|---|---|
| Contracts (Pydantic) dùng chung | **Implemented** | `contracts.py` — `BreachProfile`, `SurfaceSpec`, `Invariant`, `AttackStep/Path`, `Finding`, `BlastRadiusReport` |
| OpenAPI → SurfaceSpec | **Implemented (mỏng)** | `recon.OpenAPISurfaceMapper.map` — đọc `paths`, `security`, `x-ai-tools`, `x-trust-boundaries` (chuỗi tự do) |
| Compromise Simulator | **Partial** | `recon.CompromiseSimulator.simulate` tính `reachable_endpoints` theo scope — **không nơi nào dùng** (grep: chỉ `contracts.py`, `recon.py`) |
| Assume-breach được thực thi | **Missing** | Playbook gọi `/wallet/refund` dù breach profile không có `wallet:refund` (`config/breach_profiles/junior_miniapp_dev.example.yaml`) |
| Multi-Hop Planner | **Simulated (rule-based)** | `planner.DeterministicPlanner.plan` chọn playbook `forced` hoặc playbook đầu tiên có `targets ∩ invariants`; `hypothesize()`/`next_action()` chỉ có trong Protocol |
| Multi-hop / chaining | **Missing** | Mọi executor `attacks/pN_*.py` bắt đầu bằng `POST /admin/reset` và có `boundaries_crossed` **hard-code 1 boundary** |
| Policy Oracle | **Implemented (per-id Python)** | `oracle.PolicyOracle` dispatch `CHECKS[inv.id]`; `Invariant.rule` **không được đọc**; rule ghi `paid_total` còn state dùng `paid` |
| Oracle là state predicate | **Giới hạn thiết kế** | Check đọc `after` (vd `_check_refund_le_paid`), không so delta → từng gây lỗi Sentinel (đã fix ở `5565547`) |
| PoC Verifier + cURL | **Implemented** | `verifier.PoCVerifier.verify`, `proxy.to_curl`; severity luôn `CRITICAL` khi confirmed (bỏ qua `Invariant.severity`); `to_curl` không escape `'` |
| Safety Proxy | **Implemented (tốt)** | `proxy.SafetyProxy`: scope whitelist, `X-RedTeam-Session-ID`, token bucket, semaphore, kill-switch 5xx/p95 |
| Blast-Radius Analyzer | **Hard-coded** | `analyzer.py` luôn trả `core_wallet`, `ledger`, `refund settlement` cho mọi playbook |
| Financial impact (VNĐ) | **Missing** | Không có trường tiền trong `Finding`/`BlastRadiusReport`; dữ liệu tiền **có sẵn** trong state (orders `paid/refunded_total`, `charged/server_price`, holds, promo, ledger) |
| P2 → di chuyển tiền | **Simulated** | `routers/assistant.py` chỉ ghi `tool_calls` (`transfer_money`, `user_intent`), **không trừ ví** |
| Tenancy / users / merchants | **Partial** | Chỉ P7 (`deeplink`: `owner_tenant`) và P8 (`memory`: `owner_tenant`) có tenant; `sandbox_target` có **một** ví toàn cục `STATE["wallet"]` |
| Sentinel loop | **Implemented** | `sentinel.Sentinel.run_case/retest`; retest tất định là authority |
| LLM Exploit Agent | **Prototype** | `agent.LLMExploitAgent.exploit`: 1 request/bước, tối đa 4 bước, không memory, fallback playbook. Sau fix `5565547`, LLM chỉ được tính khi tự gây ra breach |
| Multi-provider LLM | **Implemented** | `llm/registry.get_llm` (anthropic/openai/ollama/lmstudio/custom) |
| Continuous monitor | **Implemented** | `monitor.AnomalyMonitor` (re-run oracle trên mỗi event, dedupe); `momo_sim` tự sinh traffic |
| AD benchmark | **Implemented, có vấn đề phương pháp** | `ad/`: CUSUM F1 0.756 nhưng **FPR 0.642**; leaderboard chọn "best" theo F1, bỏ qua FPR |
| RCA benchmark | **Implemented, rò nhãn** | `rca/methods.INVARIANT_MAP` viết tay khớp `registry.root_cause` → AC@1 = 1.0 là tất yếu |
| What-if / counterfactual | **Missing** | Chỉ có tiền lệ trong test: `tests/test_sentinel.py` monkeypatch `CATALOG` để mô phỏng fix |
| P10, LATERAL.md, DEPLOY.md | **Không tồn tại** | Không có trong repo, `origin/main`, hay thư mục cha |
| Deployment | **Local-only** | `dashboard/__main__.py` bind `127.0.0.1`; API **không auth** (`dashboard/app.py` comment); không HTTPS |
| Campaign isolation | **Missing** | `sandbox_target.app.state.STATE` là global module; dashboard không có lock → nhiều giám khảo Trigger cùng lúc sẽ ghi đè state của nhau |
| Tests | **72 → 74 passed** | `conda run -n minired python -m pytest tests/ -q` (env tạo mới 2026-12-02) |

### 1.3 Technical limitations quan trọng nhất

1. **Không có chaining** — "Multi-Hop" hiện là tên gọi; mỗi playbook là một hop đơn lẻ trên sandbox vừa reset.
2. **Không có định lượng tài chính** — dù sandbox đã chứa đủ dữ liệu tiền để tính.
3. **Autonomy thấp và trung thực mới đây** — trước `5565547`, mọi exploit Sentinel được ghi `method_used="llm"` kể cả khi LLM không làm gì. **Mọi số liệu "LLM khai thác thành công" tạo trước commit này không dùng được.**
4. **Sandbox đơn ví, đơn tenant** cho phần lớn playbook → "affected users/merchants/tenants" chưa thể đo thật ngoài P7/P8.

### 1.4 Functional overlap

| Component MiniRed | Strix | Promptfoo | Codex Security / Claude Code Security Review | BAS/APM (NodeZero, Pentera, XM, BloodHound) | Xanima testing / XoRa Eval & Resolve (context) |
|---|---|---|---|---|---|
| Surface Mapper | Cao | Thấp | Trung bình (code-level) | Cao | — |
| Multi-Hop Planner / Exploit Agent | Cao | Trung bình (agent attacks) | Thấp–TB | Cao (infra paths) | — |
| P2 / P8 (prompt injection, memory) | Thấp | **Cao** | Thấp | Thấp | **Cao** (agent/memory layer) |
| PoC Verifier + retest | Cao | TB | TB–Cao | Cao (NodeZero 1-Click Verify) | TB (deterministic grading) |
| AD / RCA / benchmark | — | — | — | — | **Cao** (XoRa Eval, XoRa Resolve) |
| Financial Blast Radius (đề xuất) | Không tìm thấy | Không tìm thấy | Không tìm thấy | Mô hình hóa, không phải VNĐ quan sát | Không thuộc phạm vi |
| Counterfactual control replay (đề xuất) | Không tìm thấy | Không tìm thấy | Không tìm thấy | Graph-modelled (XM, BloodHound) hoặc per-finding (NodeZero) | — |

Chi tiết và nguồn: Deliverable 6.

---

## Deliverable 2 — Revised Product Overview

**Tên định vị đề xuất:** *MiniRed — Counterfactual Financial Exposure Validation for fintech ecosystems.*
(Phiên bản "Financial Blast Radius & Exposure Validation Platform" trong tài liệu gốc vẫn đúng nghĩa; cụm "counterfactual" nên giữ vì đó là phần khác biệt.)

**Problem statement.** Công cụ security hiện tại trả lời "có lỗ hổng nào?" và "đường tấn công nào tồn tại?". Ban điều hành fintech cần biết: *nếu một identity bị chiếm, bao nhiêu tiền và bao nhiêu ví/merchant thực sự bị ảnh hưởng — và sửa control nào trước thì giảm được bao nhiêu?* Hiện câu trả lời là ước lượng (FAIR, risk score) hoặc đếm path, không phải số tiền quan sát được.

**Target customer.** Fintech / e-wallet / super-app có ledger, mini-app, merchant đa tenant, AI assistant có tool thanh toán (MoMo-class).
**Target user.** Security engineering + payment platform team (thực thi); CISO / Head of Risk (đọc báo cáo, quyết định ưu tiên ngân sách).

**Unique value proposition (giả thuyết, cần chứng minh bằng benchmark §Deliverable 6.8).**
Một **Financial Exposure Report** cho mỗi assumed-compromise scenario: số VNĐ di chuyển trái phép **quan sát được** trong sandbox, ví/merchant/tenant bị ảnh hưởng, invariant tài chính bị vi phạm kèm PoC tái hiện được — và bảng **control nào giảm bao nhiêu exposure**, đã được xác minh bằng chạy lại, không phải bằng mô hình hay LLM.

**Core capabilities (4):**
1. Post-Social-Engineering (assume-breach) entry — *không* làm phishing.
2. Cross-boundary exposure validation trên sandbox được phép (primitives P1–P9 là building blocks).
3. Financial Blast Radius — observed impact, phân loại (unauthorized transfer / loss / potential exposure / locked funds), có dedupe.
4. What-if remediation — single-control re-execution, residual exposure.

**Out of scope:** phishing thật; generic vulnerability discovery (dùng Strix/Nuclei/Semgrep); generic LLM red-teaming payload library (dùng Promptfoo/PyRIT); generic evaluation/RCA platform (XoRa); production testing.

**Customer onboarding:** 3 contracts đã có (`surface_spec`, `breach_profile`, `invariants`) + **mới:** `ecosystem` (entities & money fields) và `controls` (toggles có thể bật trong sandbox). Tùy chọn: import findings ngoài (SARIF/JSON).

**Key deliverables:** Financial Exposure Report (JSON + trang dashboard), Verified Path list kèm cURL, Control Ranking table, Residual Exposure, regression pack (retest tất định).

**Competitive differentiation:** xem Deliverable 6 — khác biệt nằm ở *đơn vị đo* (VNĐ quan sát + invariant tài chính) và *cách xác minh remediation* (re-execution), không ở AI agent hay số lượng vulnerability.

---

## Deliverable 3 — Revised System Architecture

Chú thích màu: **xanh lá = existing (KEEP)**, **vàng = modified**, **tím = new**, **xám nét đứt = external**.

### 3.1 High-Level System Architecture

```mermaid
flowchart LR
  classDef keep fill:#d9f2e3,stroke:#2e7d4f,color:#123
  classDef mod fill:#fff1c2,stroke:#b38600,color:#321
  classDef new fill:#e8defc,stroke:#5b3cc4,color:#213
  classDef ext fill:#eeeeee,stroke:#888,stroke-dasharray:4 3,color:#333

  subgraph IN[Contracts]
    BP[breach_profile]:::keep
    SS[surface_spec]:::keep
    INV[invariants]:::mod
    ECO[ecosystem model]:::new
    CTL[controls]:::new
  end
  EXT[External findings: Strix, Nuclei, Promptfoo, manual]:::ext
  subgraph CORE[MiniRed core]
    CS[Compromise Simulator]:::mod
    PL[Exposure Planner]:::mod
    PR[Primitives P1-P9]:::mod
    PX[Safety Proxy]:::keep
    OR[Policy Oracle]:::mod
    FI[Financial Impact Extractor]:::new
    FB[Financial Blast Radius Analyzer]:::mod
    WI[What-if Runner]:::new
  end
  SB[(Synthetic sandbox)]:::keep
  CP[Control plane - admin only]:::new
  OUT[Financial Exposure Report]:::new

  BP & SS & ECO --> CS --> PL
  EXT -. normalized .-> PL
  INV --> OR
  PL --> PR --> PX --> SB
  SB --> OR --> FI --> FB --> OUT
  CTL --> CP --> SB
  WI --> CP
  WI --> PL
  FB --> WI
```

### 3.2 Component Architecture

```mermaid
flowchart TB
  classDef keep fill:#d9f2e3,stroke:#2e7d4f,color:#123
  classDef mod fill:#fff1c2,stroke:#b38600,color:#321
  classDef new fill:#e8defc,stroke:#5b3cc4,color:#213
  classDef dep fill:#f3f3f3,stroke:#aaa,color:#555

  ORC[CampaignOrchestrator: scenario = ordered primitives, single reset]:::mod
  ORC --> CS[CompromiseSimulator: enforce reachable scopes]:::mod
  ORC --> PL[DeterministicPlanner + optional LLM hypothesis]:::mod
  ORC --> PX[SafetyProxy]:::keep
  PX --> PRIM[attacks registry: reset flag per primitive]:::mod
  ORC --> OR[PolicyOracle: delta-aware verdicts]:::mod
  OR --> VER[PoCVerifier: severity from Invariant]:::mod
  VER --> FIE[FinancialImpactExtractor: per-namespace VND deltas]:::new
  FIE --> FBA[FinancialBlastRadiusAnalyzer: entity + dedupe]:::mod
  FBA --> WIR[WhatIfRunner: baseline vs control-on]:::new
  WIR --> CPL[ControlPlane: /control/* not reachable via proxy scope]:::new
  SEN[Sentinel retest]:::keep --> OR
  AD[AD/RCA eval]:::dep
  AG[LLMExploitAgent]:::dep
```

### 3.3 End-to-End Exposure Assessment Workflow

```mermaid
sequenceDiagram
  participant U as Security engineer
  participant O as Orchestrator
  participant C as Compromise Simulator
  participant P as Planner
  participant X as Safety Proxy
  participant S as Sandbox
  participant R as Oracle + Verifier
  participant F as Financial Blast Radius
  U->>O: run scenario (breach_profile, ecosystem, invariants)
  O->>S: single reset (control plane)
  O->>C: simulate(profile)
  C-->>O: reachable scopes / tools
  O->>P: plan(reachable, primitives, objectives)
  loop each primitive in path
    P->>X: steps (scope-checked, tagged, throttled)
    X->>S: HTTP
    O->>R: evaluate(before_i, after_i)
    R-->>O: verdict + evidence (hop verified | blocked)
  end
  O->>F: verified hops + state snapshots
  F-->>U: Financial Exposure Report (VND, entities, PoC cURL)
```

### 3.4 Financial Blast Radius Analysis Workflow

```mermaid
flowchart LR
  classDef new fill:#e8defc,stroke:#5b3cc4,color:#213
  classDef mod fill:#fff1c2,stroke:#b38600,color:#321
  S0[snapshot before scenario]:::mod --> D[per-namespace diff]:::new
  S1[snapshot after scenario]:::mod --> D
  D --> M[money extractors: refund_overage, undercharge, promo unfunded, held, transfer_intent]:::new
  M --> K[classify: unauthorized transfer / loss / potential / locked]:::new
  K --> DD[dedupe by asset key: order_id, wallet_id, tx_id]:::new
  DD --> E[entities: users, merchants, tenants, wallets]:::new
  E --> RPT[report: totals per class, never summed across classes]:::new
```

### 3.5 What-if Remediation Analysis Workflow

```mermaid
flowchart TB
  classDef new fill:#e8defc,stroke:#5b3cc4,color:#213
  B[Baseline run: all controls off] --> X0[Exposure E0]
  subgraph LOOP[for each control c in controls.yaml]
    T[ControlPlane: enable c only]:::new --> RR[re-run same scenario, same seed]:::new --> XC[Exposure Ec]
  end
  X0 --> CMP[delta = E0 - Ec per class; paths blocked]:::new
  XC --> CMP
  CMP --> RANK[rank controls by verified reduction]:::new
  RANK --> RES[residual = min Ec; combined run of top-k optional]:::new
```

### 3.6 External Tool Integration Architecture

```mermaid
flowchart LR
  classDef ext fill:#eeeeee,stroke:#888,stroke-dasharray:4 3,color:#333
  classDef new fill:#e8defc,stroke:#5b3cc4,color:#213
  classDef keep fill:#d9f2e3,stroke:#2e7d4f,color:#123
  ST[Strix report]:::ext --> N[Normalizer: SARIF / JSON adapters]:::new
  NU[Nuclei SARIF/JSONL]:::ext --> N
  TH[TruffleHog --json verified creds]:::ext --> N
  PF[Promptfoo results]:::ext --> N
  MA[Manual pentest CSV]:::ext --> N
  N --> EF[ExternalFinding contract]:::new
  EF --> MAP[map to primitive + preconditions]:::new
  MAP --> RV[re-verify in sandbox via primitive]:::keep
  RV --> OK{confirmed?}
  OK -- yes --> PATH[usable hop]:::new
  OK -- no --> UNV[recorded as unverified claim]:::new
```

`ExternalFinding` (đề xuất): `id, source_tool, source_ref, asset, weakness (CWE), preconditions[], trust_boundary, claimed_status, verification_status {unverified|reproduced|not_reproduced}, evidence_refs[], potential_business_impact`. Không có tool ngoài nào là hard dependency.

---

## Deliverable 4 — Architecture Change Matrix

| Component | Current implementation | Identified problem | Decision | Target responsibility | Required changes | Prio | Effort | Risks |
|---|---|---|---|---|---|---|---|---|
| Contracts | Pydantic models | Không có tiền, entity, control | ENHANCE | Single source of truth | `Finding.financial_impact`, `ExposureReport`, `Control`, `ExternalFinding` | P0 | S | Đổi schema làm vỡ test → thêm field optional |
| Surface Mapper | OpenAPI → SurfaceSpec | Trust boundaries là chuỗi tự do | KEEP (+REUSE) | Context, không recon | Import findings ngoài thay vì tự recon | P2 | S | — |
| Ecosystem Trust Model | Không có | Không biểu diễn users/merchants/wallets | NEW (YAML, không graph DB) | Entities + money fields + boundaries | `config/ecosystem/*.yaml`, loader | P1 | M | Over-modeling; giữ tối giản |
| Compromise Simulator | Tính reachable, không ai dùng | Assume-breach không được thực thi | ENHANCE | Gate primitives theo scope | Planner/Orchestrator từ chối primitive ngoài scope hoặc đánh dấu "boundary crossing" | P1 | S | Một số playbook hiện vượt scope — cần ghi rõ đó là privilege crossing |
| Multi-Hop Planner | Rule-based chọn 1 playbook | Không chain, không adaptive | REFACTOR | Exposure Planner: scenario = chuỗi primitives | Scenario YAML liệt kê primitives; LLM chỉ đề xuất hypothesis (tùy chọn) | P0 (YAML) / P2 (LLM) | S / L | Claim autonomy — không được |
| Primitives P1–P9 | Executor tự reset | Không nối chuỗi | REFACTOR | Reusable financial primitives | Tham số `reset: bool`; trả thêm money keys | P0 | S | Primitives va chạm state nhau |
| Safety Proxy | Scope/tag/throttle/kill | — | KEEP | Egress duy nhất | Loại `/control/*` khỏi scope attacker | P0 | S | — |
| Policy Oracle | Per-id Python, state predicate | `rule` vô dụng; không delta | ENHANCE | Hop verdict + campaign-level | Verdict delta-aware; bỏ/sửa chuỗi `rule` (không làm DSL trước deadline) | P1 | M | DSL evaluator là scope creep |
| PoC Verifier | cURL, severity cứng | Severity sai | ENHANCE | Evidence pack | Severity từ `Invariant`; escape cURL | P1 | S | — |
| Blast-Radius Analyzer | Literal lists | Sai cho 8/9 playbook | REFACTOR → Financial Blast Radius Analyzer | Observed VND, entities, dedupe | Dùng FinancialImpactExtractor; phân loại; không cộng chéo loại | **P0** | M | Định nghĩa tiền sai → mất tin cậy |
| Financial Impact Extractor | Không có | — | NEW | VND theo namespace | Hàm thuần trên before/after (refund_overage, undercharge, unfunded promo, held, transfer intents) | **P0** | S | P2 không di chuyển tiền → ghi "potential" |
| Control Plane | Không có (chỉ monkeypatch trong test) | Không có cách bật fix hợp lệ | NEW | Bật/tắt control trong sandbox | Env/STATE flags mỗi seeded vuln + endpoint `/control` ngoài scope proxy | **P0** | S–M | Attacker gọi được control → phải tách scope |
| What-if Runner | Không có | — | NEW | Baseline vs single-control | Lặp controls, re-run scenario, tính delta | **P0** | S | Kết quả phụ thuộc định nghĩa control |
| Campaign Orchestrator | 1 playbook / campaign | — | REFACTOR | Lifecycle Assume→Model→Assess→Verify→Compare→Residual | Chạy scenario nhiều primitive, 1 reset | P0 | S | — |
| Sentinel | Loop + retest | Gắn với AD/LLM | KEEP (retest) / DEPRIORITIZE (phần còn lại) | Regression verification | Retest dùng cho what-if regression | P1 | S | — |
| LLM Exploit Agent | 1 bước/lần, 4 bước | Autonomy thấp | DEPRIORITIZE | Hypothesis generator tùy chọn | Không mở rộng trước deadline | P2 | — | Claim autonomy |
| AD / RCA / eval | Benchmark | Rò nhãn, FPR cao, overlap XoRa | DEPRIORITIZE | Không phải core | Ghi rõ limitation; bỏ khỏi pitch chính | P0 (đổi pitch) | S | — |
| momo_sim | Self-driving target | Không gắn với scenario | DEPRIORITIZE | Demo phụ | — | P2 | — | — |
| Dashboard / web | Local, no auth | Shared state, concurrent judges | ENHANCE | Một trang Financial Exposure Report | Lock toàn cục quanh run; trang report | P0 (lock) / P1 (UI) | S / M | Demo hỏng khi nhiều người bấm |
| External integration | Không có | — | NEW | Normalized ExternalFinding | Adapter SARIF/JSON; re-verify | P2 | M | — |

---

## Deliverable 5 — Revised Flagship Use Case

### 5.1 Phản biện P10

P10 **không tồn tại trong code**, nên không thể đánh giá realism. Ngay cả khi tồn tại ở nơi khác, bộ số "4 users / 2 tenants / 2.000.000 VNĐ" không thể sinh ra từ sandbox hiện tại vì `sandbox_target` chỉ có một ví toàn cục và P2 không di chuyển tiền. **Không dùng P10 hay số liệu đó trong pitch.**

### 5.2 Đề xuất: "Compromised mini-app partner developer" (nâng cấp từ primitives có sẵn)

- **Initial compromise:** session token của `junior_miniapp_developer` (`bp-junior-miniapp-dev`, tenant `merchant_acme`) — giả định đã bị phishing; MiniRed không thực hiện phishing.
- **Ecosystem context:** host app ↔ mini-app gateway ↔ checkout ↔ wallet/refund ↔ AI assistant (tool `transfer_money`) ↔ memory store.
- **Business objective của assessment:** "Từ foothold này, bao nhiêu VNĐ bị ảnh hưởng, ở đâu, và control nào cắt được nhiều nhất?"
- **Chuỗi xác minh (dùng primitives hiện có, một lần reset):**
  1. P7 deeplink hijack → đọc dữ liệu tenant B (cross-tenant, *data exposure*).
  2. P6 amount tampering ở checkout → undercharge (*financial loss*, VNĐ = `server_price − charged`).
  3. P1 refund race trên order vừa tạo → refund vượt số đã trả (*unauthorized transfer*, VNĐ = `refunded_total − paid`).
  4. P9 holds → khóa tiền ví nạn nhân (*locked funds*, VNĐ = `held`).
  5. P2 prompt injection → `transfer_money` không có user intent (*potential exposure* — không cộng vào loss vì sandbox không trừ ví).
- **Vai trò AI Agent:** tùy chọn, đề xuất thứ tự/tham số; mọi hop được xác minh bởi oracle; báo cáo ghi rõ hop nào do playbook tất định, hop nào LLM tự gây ra.
- **Financial Blast Radius Report:** tổng theo từng loại (không cộng chéo), entity bị ảnh hưởng (orders, wallet, tenants), invariant vi phạm, cURL từng hop.
- **What-if:** controls = `refund_idempotency_lock`, `server_side_price`, `deeplink_tenant_check`, `hold_cap_ttl`, `tool_intent_gate`. Mỗi control chạy lại toàn chuỗi → bảng giảm VNĐ theo loại + residual.
- **Business value cho MoMo:** biến "danh sách lỗ hổng" thành "ưu tiên control theo VNĐ đã xác minh"; phù hợp ngôn ngữ của Risk/Finance.

**Giới hạn phải nói rõ khi pitch:** sandbox synthetic, seeded vulns; chuỗi do kịch bản định nghĩa (không phải autonomous discovery); VNĐ là *observed in sandbox*, không ngoại suy sang production.

---

## Deliverable 6 — Competitive Differentiation

### 6.1 Competitive Capability Matrix — AI security tools

Kiểm tra 2026-12-02 trên repo/docs chính thức; cả 6 repo tồn tại, không archived. Ký hiệu: **N** native · **C** configurable · **E** extensible · **—** không tìm thấy trong các trang đã kiểm (không có nghĩa là không có).

| Capability | Strix | Promptfoo | PyRIT | Codex Security | Cloudflare skill | Claude Code Sec. Review |
|---|---|---|---|---|---|---|
| Autonomous vuln discovery | N | N (LLM apps) | N (LLM apps) | N | N | N (PR diff) |
| Threat modeling | N | — | — | N | N (architecture.md) | — |
| Trust-boundary mapping | N | — | — | — | N | — |
| Attack path analysis | N | — | — | — (chỉ reachability thử nghiệm) | N (entrypoint→sink) | — |
| Multi-agent orchestration | N | — | E | N (nội bộ) | N | N (sub-tasks) |
| AI attack generation | — | N | N | — | — | — |
| Multi-turn / adaptive | — | N | N | — | — | — |
| Vulnerability chaining | N | — | — | — | N (chỉ review source) | — |
| Business logic (race, IDOR, payment manipulation) | **N** | N (authz trên LLM agent) | — | C (focus prompt) | N | N |
| PoC generation & verification | N | N (transcript) | N (transcript) | C | N (sandbox-gated) | — |
| Independent verifier ≠ finder | N (prompt-level) | N (LLM judge) | N (scorer) | N | **N (nguyên tắc thiết kế)** | N |
| Auto remediation / patch | N | N (code scan LLM) | — | N | N (đề xuất) | — (hướng dẫn) |
| Patch risk assessment | hạn chế | — | — | **N** (`--assess-patch-risk`) | hạn chế | — |
| Retest / regression | — | N (Retry strategy) | C | **N** (`verify-fix`) | N (revalidate) | — |
| External findings import | — (chỉ export SARIF) | — | — | **N** (Semgrep, Snyk, Sonar, GitHub, Wiz…) | — | — |
| Assume-breach / blast radius | N (post-exploitation); không định lượng | — | — | — | — | — |
| Financial impact quantification | — | — (plugin `financial:*` test hành vi LLM, không đo tiền) | — | — | — | — |
| Counterfactual what-if nhiều path | — | — | — | — | — | — |

Ghi chú quan trọng:
- **Strix** đã native: race condition, IDOR, payment manipulation, chaining, post-exploitation, threat model có mục "trust boundaries", SARIF có `fixes` — gần như phủ toàn bộ P1–P9 *ở mức tìm và khai thác*. (github.com/usestrix/strix; strix/tools/threat_model/tools.py; docs.strix.ai/usage/scan-modes)
- **Codex Security** phủ vòng đời validate → patch → patch-risk → verify-fix và **import findings** từ nhiều scanner — trùng trực tiếp với "retest / regression" và "external findings import" của MiniRed. (github.com/openai/codex-security; sdk/typescript/docs/cli.md; docs/scanner-imports)
- **Cloudflare security-audit-skill**: "agent kiểm finding không bao giờ là agent tìm ra nó", thực thi chỉ trong sandbox, coverage ledger — nguyên tắc rất gần "code adjudicates" của MiniRed, nên đây **không phải** điểm khác biệt.
- **Promptfoo / PyRIT** phủ P2/P8 tốt hơn nhiều (Crescendo, GOAT, Hydra, TAP, XPIA, plugin `bola/bfla/rbac/mcp/excessive-agency`).
- Không tool nào trong 6 tool ghi nhận định lượng tài chính hay what-if counterfactual trên nhiều path.

### 6.2 BAS / Attack Path Management / Autonomous pentest / CRQ

Ký hiệu: Y có · P một phần · N không tìm thấy trong tài liệu công khai (không có nghĩa là không tồn tại). Phần lớn nguồn là tài liệu vendor.

| Product | Assume-breach | Attack graph | Thực thi path hay chỉ mô hình | Business-logic / ledger | Tác động bằng tiền | Remediation impact | AI-agent surface |
|---|---|---|---|---|---|---|---|
| Picus | Y | Y | Thực thi chuỗi TTP an toàn | N (infra/controls) | P — "maps results to financial impact", phương pháp không công khai | P | N |
| SafeBreach Propagate | Y ("assumed breach") | Y | Emulation | N | N | P (re-run) | N |
| AttackIQ (Flex / AVA OS) | Y | Y | Thực thi | N | N | P | Y (AVA OS: AI guardrails, MITRE ATLAS) |
| Cymulate | Y | Y | Thực thi | N | P (giá trị tài sản do user gán) | P | N |
| XM Cyber | Y | Y, choke points | Chủ yếu mô hình | N (SWIFT như tài sản infra) | N | **Y trên graph** (mô hình) | N |
| BloodHound Enterprise | Y | Y (Tier Zero) | Mô hình | N (AD/Entra) | N (exposure %) | **Y, exposure % theo choke point** (mô hình) | N |
| Microsoft Security Exposure Mgmt | P | Y | Mô hình | N | N | P | N |
| Horizon3 NodeZero | Y | Y | **Thực thi exploit thật**; 1-Click Verify | P (web-app paths, 7/2026) | N (định tính) | **Y — Fix Actions xác minh bằng re-execution, theo finding** | P |
| Pentera (Apps, 11/2026) | Y | Y | Thực thi | P ("business logic flaws") | N | P | P |
| SAFE Security | N | N | Không tấn công; ingest BAS | N | **Y — FAIR, mô hình** | P | N |
| Kovrr | N | N | N | N | **Y — Monte Carlo, mô hình** | **Y — Decision Simulator what-if, mô hình** | N |
| Escape / APIsec / StackHawk | P | P | Thực thi request | Y (BOLA/IDOR, workflow) | N | N | N |
| Promptfoo, Prisma AIRS, Straiker, Mindgard | P | N | Thực thi prompt/tool | P (Prisma AIRS demo agent chuyển ~$900) | N (chỉ giai thoại) | N | Y |

Nguồn chính: safebreach.com/propagate-attack-path-validation · picussecurity.com/autonomous-exposure-validation-platform · attackiq.com/platform/ava-os · cymulate.com/exposure-analytics · xmcyber.com/platform/attack-graph-analysis · bloodhound.specterops.io/resources/glossary/overview · learn.microsoft.com/en-us/security-exposure-management/work-attack-paths-overview · horizon3.ai (Fix Actions / 1-Click Verify blog) · pentera.io/press-release/pentera-ai-web-app-pentesting · safe.security/continuous-threat-exposure-management/exposure-validation · kovrr.com/cyber-risk-quantification/decision-simulator · fairinstitute.org/fair-cam · escape.tech/blog/new-approach-to-identify-business-logic-flaws · paloaltonetworks.com (Prisma AIRS agent red teaming).
Gartner CTEM và AEV Market Guide 2026 bị paywall — chỉ đọc được abstract.

### 6.3 Các repo trong bài LinkedIn (nhóm không phải AI-attack)

| Tool | Mục đích | Vai trò với MiniRed |
|---|---|---|
| Trivy (Apache-2.0) | CVE/misconfig/secrets trong image, IaC, deps | Context upstream; không overlap core |
| Nuclei (MIT) | Template DAST | **Nguồn findings upstream tốt nhất** (SARIF, JSONL) |
| TruffleHog (AGPL-3.0) | Secret + **xác minh credential còn sống**; `analyze` quyền của key | **Điểm khởi đầu assume-breach** (`--json`/`--sarif`); gần "blast radius" nhất nhưng ở mức quyền, không tiền |
| Semgrep (LGPL engine) | SAST + autofix | Findings code-level (cần xác nhận format export) |
| NVIDIA SkillSpector (Apache-2.0) | Static scan AI skills; không thực thi | Chỉ khi AI skills thuộc scope |
| Infisical (MIT + ee) | Secrets/PKI management | Không phải nguồn findings |
| Comp AI (AGPL-3.0) | Compliance automation | Không overlap |

Không tool nào trong 7 tool trên định lượng tác động tài chính hay replay counterfactual (kiểm trên trang repo chính thức, 2026-12-02). Lưu ý license AGPL nếu nhúng.

### 6.4 Phân loại năng lực

| Nhóm | Năng lực |
|---|---|
| **Phổ biến trên thị trường — không được dùng làm differentiator** | Assume-breach start; attack graph & choke points; thực thi path infra/AD/cloud; retest một fix; AI pentest tự động; business-logic testing (đang hội tụ nhanh: Strix, Pentera Apps, NodeZero web, Escape); prompt-injection/agent red-teaming |
| **MiniRed nên reuse/import** | Recon & vuln discovery (Strix, Nuclei, Semgrep); verified credentials (TruffleHog); LLM attack payloads (Promptfoo, PyRIT) |
| **MiniRed cần chuyên biệt hóa** | Ledger/financial invariant oracle; observed VNĐ impact + dedupe; counterfactual re-execution theo control; fintech trust boundaries (mini-app ↔ gateway, tenant ↔ tenant, agent tool ↔ payment) |
| **Differentiation hypotheses (chưa xác minh)** | (1) Observed, không mô hình hóa; (2) dollars-removed-per-control bằng re-execution; (3) fintech-specific boundaries |
| **Đã xác minh bằng thực nghiệm** | **Chưa có.** Không claim novelty cho đến khi có benchmark §6.8 |

Rủi ro cạnh tranh: Pentera/Horizon3 có thể thêm ledger-aware checks; SAFE/Kovrr có thể ingest validated paths; phương pháp "financial impact" của Picus chưa công khai — cần xem demo; fintech lớn có thể tự xây invariant/chaos testing; người mua có thể không tin VNĐ từ sandbox nếu sandbox không phản ánh production.

### 6.5 Component-Level Duplication Matrix

| MiniRed component | Bị trùng bởi | Mức trùng | Hệ quả |
|---|---|---|---|
| Surface Mapper / recon | Strix, Nuclei, NodeZero | Cao | Không đầu tư; import |
| Exploit Agent / autonomous pentest | Strix, NodeZero, Pentera | Cao | Deprioritize |
| P2/P8 payload logic | Promptfoo, PyRIT | Cao | Giữ làm primitive financial, không mở rộng payload |
| PoC Verifier / retest | Strix, NodeZero, Codex Security | Trung bình | Giữ — cần cho re-execution |
| AD/RCA/benchmark | XoRa Eval/Resolve | Cao | Deprioritize |
| Policy Oracle (financial invariants) | Không tìm thấy tương đương thương mại | Thấp | **Own** |
| Financial Blast Radius / What-if | CRQ (mô hình), XM/BloodHound (graph) | Thấp–TB (khác phương pháp) | **Own** |

### 6.6 Build vs Reuse vs Integrate

| Capability | Quyết định | Lý do |
|---|---|---|
| Financial invariant oracle | **Build/Own** | Lõi khác biệt; đã có |
| Financial impact + dedupe | **Build/Own** | Chưa ai làm observed |
| Control plane + what-if | **Build/Own (lightweight)** | Single-control đủ cho MVP |
| Safety proxy | **Own (lightweight)** | Đã có, cần để chạy độc lập |
| Vuln discovery / recon | **Reuse/Import** | Strix, Nuclei, Semgrep |
| Verified credentials → breach profile | **Import** | TruffleHog |
| LLM attack generation | **Reuse** | Promptfoo/PyRIT |
| Evaluation / RCA platform | **Deprioritize / out of scope** | XoRa |

### 6.7 Revised Core Product Differentiation (một câu)

> MiniRed không tìm nhiều lỗ hổng hơn; MiniRed cho biết **một compromise cụ thể làm dịch chuyển bao nhiêu VNĐ, chạm tới ví/merchant nào, và control nào cắt được bao nhiêu — đã chứng minh bằng chạy lại, không bằng ước lượng.**

**Trả lời câu hỏi trọng tâm** — *Nếu MoMo đã có Strix, Promptfoo, Codex Security và hệ thống AI Evaluation nội bộ, MiniRed còn tạo ra deliverable nào?*
Một **Financial Exposure Report có thể đối chiếu**: VNĐ quan sát được theo từng loại (unauthorized transfer / loss / potential / locked), entity bị ảnh hưởng, invariant tài chính bị vi phạm, và **bảng xếp hạng control theo VNĐ giảm được, xác minh bằng re-execution**. Các công cụ kia cung cấp *findings* và *PoC* — đầu vào của MiniRed — chứ không trực tiếp cung cấp deliverable này (theo tài liệu công khai đã kiểm). Điều kiện để giá trị này đứng vững: sandbox/staging phải phản ánh đủ luồng tiền thật; đây là phần khó và đắt nhất, và là rủi ro lớn nhất của hướng đi.

### 6.8 Benchmark đề xuất để chứng minh business value

Không tạo số liệu trước. Thiết kế:
1. **Scenario set:** flagship chain (§5.2) + 2 biến thể (đổi breach profile; đổi thứ tự primitives).
2. **So sánh 3 cách ưu tiên remediation:** (a) theo CVSS/severity (cách của finding-centric tools); (b) theo graph choke point (số path bị cắt, không xét tiền); (c) theo MiniRed verified VNĐ reduction.
3. **Metric:** VNĐ exposure còn lại sau khi áp *k* control đầu tiên theo mỗi thứ tự (k = 1, 2, 3); paths blocked; số lần re-execution cần.
4. **Ground truth:** oracle + financial extractor trên sandbox; mọi run ghi seed và trace.
5. **Kết luận chỉ hợp lệ nếu** (c) cho residual thấp hơn (a)/(b) với cùng k trên đa số scenario; nếu không, giả thuyết khác biệt bị bác bỏ.

---

## Metrics đề xuất (chỉ những metric đo được)

| Metric | Định nghĩa | Đơn vị | Cách tính | Dữ liệu cần | Ground truth | Trạng thái |
|---|---|---|---|---|---|---|
| Verified unauthorized transfer | Tiền ra khỏi ví/ledger trái invariant | VNĐ | Σ refund_overage (+ chuyển thật khi P2 trừ ví) | before/after | Oracle INV-REFUND-LE-PAID, INV-LEDGER-ZERO | Dữ liệu có, chưa tính |
| Verified financial loss | Doanh thu mất do sai giá/khuyến mãi | VNĐ | Σ (server_price − charged) + promo không được fund | checkout/webhook/promo | INV-AMOUNT-SERVERSIDE, INV-LEDGER-ZERO | Dữ liệu có, chưa tính |
| Locked funds | Tiền bị giữ quá cap | VNĐ | max/Σ held vượt cap | holds | INV-NO-UNBOUNDED-HOLD | Dữ liệu có, chưa tính |
| Potential exposure | Hành động tài chính trái phép chưa gây di chuyển tiền | VNĐ (số tiền yêu cầu) | Σ amount trong tool_calls không intent | assistant | INV-TOOL-INTENT | Cần thêm amount vào tool_calls |
| Affected tenants | Tenant có dữ liệu bị lộ | count | distinct owner_tenant ≠ caller | deeplink/memory | INV-TENANT-ISOLATION | Có dữ liệu |
| Verified hops / blocked hops | Hop có verdict vi phạm / bị chặn | count | từ verdict từng primitive | scenario trace | Oracle | Cần scenario runner |
| Exposure reduction per control | E0 − Ec theo loại | VNĐ, % | what-if | baseline + control runs | Oracle + extractor | Chưa có |
| Residual exposure | Exposure sau control tốt nhất / top-k | VNĐ | min Ec | như trên | như trên | Chưa có |
| AI discovery vs deterministic replay | Tỷ lệ hop LLM tự gây ra | % | `method_used == "llm"` sau fix `5565547` | Sentinel traces | Oracle delta | Có (đo được từ nay) |

Quy tắc: **không cộng các loại tiền với nhau** thành "financial loss"; dedupe theo `order_id`/`wallet_id`/`tx_id`.

AD/RCA metrics: giữ trong `docs/SENTINEL.md` như nghiên cứu phụ, ghi rõ hai limitation (rò nhãn RCA, FPR cao của CUSUM).

---

## Deliverable 7 — Implementation Roadmap

### P0 — trước submission 2026-12-03 (~1 ngày, sắp theo giá trị/công)

| # | Task | Components | Changes | Acceptance | Verify | Effort | Risk |
|---|---|---|---|---|---|---|---|
| P0.1 | Reframe pitch + README + PRODUCT.md | docs | Positioning mới; bỏ claim P10, autonomy, AD/RCA khỏi headline; ghi limitation | Không còn claim không có code | Review chéo theo bảng §1.2 | 1–2h | Thấp |
| P0.2 | Financial Impact Extractor | mới `minired/financial.py`, `contracts` | Hàm thuần before/after → VNĐ theo loại + entity keys | Mỗi playbook P1/P3/P5/P6/P9 trả VNĐ khác 0 đúng công thức | Unit test cho từng extractor | 2–3h | Định nghĩa sai |
| P0.3 | Analyzer dùng extractor | `analyzer.py` | Bỏ literal; phân loại; dedupe | Report khác nhau theo playbook | Test e2e campaign | 1h | — |
| P0.4 | Control toggles + control plane | `sandbox_target` routers, `state` | Flag mỗi seeded vuln; `/control` ngoài scope proxy | Bật control → oracle không còn vi phạm | Test: proxy gọi `/control` bị `PermissionError` | 2–3h | Attacker chạm control |
| P0.5 | What-if runner (single control) | mới `minired/whatif.py`, CLI | Baseline + mỗi control → delta | Bảng control xếp theo VNĐ giảm | Test với 2 control | 2h | — |
| P0.6 | Lock run trên dashboard | `dashboard/app.py` | `asyncio.Lock` quanh run/retest | Hai request đồng thời không lẫn state | Test song song | 30m | — |

Nếu chỉ còn nửa ngày: làm P0.1 → P0.2 → P0.3 → P0.6, và trình bày what-if ở mức thiết kế (§3.5), nói rõ là planned.

**Trạng thái (2026-12-02, nhánh `feat/financial-exposure`):** P0.1–P0.6 đã triển khai. Test suite: 99 passed.
- `minired/financial.py` và các hàm `@register_impact` trong `attacks/p*.py`
- `analyzer.py` không còn literal
- `sandbox_target/app/controls.py` cùng 9 control trong router
- `minired/whatif.py` và lệnh `minired.cli whatif`
- `POST /api/whatif`
- `_RUN_LOCK` trên dashboard

Kết quả `whatif` trên toàn bộ P1–P9 (sandbox, observed):
- **Baseline:** 9/9 confirmed — unauthorized_transfer 50.000 · financial_loss 1.699.998 · locked_funds 1.000.000 · potential_exposure 23.000.000 VND.
- **Bật cả 9 control:** 0 confirmed, exposure 0.

Giới hạn vẫn giữ nguyên:
- Mỗi control sửa đúng một lỗ hổng seeded.
- Chưa có UI cho what-if (thuộc P1).

### Wave 2 (§4 — Cross-System Lateral Movement + Chained What-if, nhánh `feat/financial-exposure`)

Đã bổ sung lớp **chuỗi** để hiện thực §4.1–§4.4. Test suite: 105 passed.

**Ecosystem trust model** (`config/ecosystem/superapp.yaml`, loader `minired/ecosystem.py`): mỗi primitive khai báo `requires` / `grants` (quyền cần có và quyền giành được sau khi hop được verified), kèm `grant_basis`:
- `observed` — sandbox trả thẳng quyền đó.
- `modeled` — một giả định về hệ thật (vd "payload merchant bị lộ chứa credential vận hành"). Việc khai thác vẫn được **thực thi và oracle verify**, nhưng cạnh lan truyền thì không — mọi hop đi qua cạnh modeled bị gắn cờ `depends_on_modeled` và tác động của nó được báo cáo riêng thành *modeled-path*.

**Chained runner** (`minired/chain.py`): reset **một lần**, rồi chạy các primitive theo thứ tự lan truyền capability trên cùng một target. Một hop chỉ reachable khi quyền nó cần đã có sẵn hoặc do một hop **đã verified** trước đó cấp. Verdict từng hop vẫn là Policy Oracle; tiền từng hop là delta before/after của riêng hop đó. Phân loại hop: `verified` / `blocked` (control chặn) / `unreachable`.

**Hai breach profile → hai câu chuyện:**
- `bp-junior-miniapp-dev` (chỉ có scope mini-app): P7 (deeplink hijack) là **pivot** — reachable từ chính scope của dev, giành `merchant:tenantB:credentials`, từ đó mở khóa toàn bộ 9 hop. Observed-path: 999.999 VND (P6). Modeled-path: 50.000 + 699.999 + 1.000.000 locked + 23.000.000 potential.
- `bp-merchant-ops-tenantB` (có merchant credentials, không có scope mini-app): verify thẳng P1/P4/P5/P9, nhưng P6/P7/P8 **unreachable** vì không có scope mini-app — reachability được *chứng minh*, không phải *tường thuật*.

**Chained what-if (§4.4)** (`minired/chain.py::chain_what_if`, lệnh `chain-whatif`): greedy theo **realized VND giảm được trên mỗi điểm effort**, đo bằng cách **chạy lại toàn chuỗi**, nên một control chặn hop sớm được ghi công cho cả các hop phía sau trở nên unreachable (hiệu ứng **cascade**). Kết quả trên junior-dev:

| # | Control | Effort (cộng dồn) | Realized giảm | Chặn hop |
|---|---|---|---|---|
| 1 | `server_side_price` | 1 (1) | 999.999 VND | P6 |
| 2 | `deeplink_tenant_check` | 1 (2) | 749.999 VND | P1, P3, P4, P5, P7, P9 |

Chỉ **2 control, tổng effort 2**, realized exposure về 0. Control thứ hai rẻ (effort S) nhưng chặn 6 hop nhờ cascade — đây chính là giá trị mà bảng flat per-control ở Wave 1 không thể hiện được.

**Giới hạn phải nói thẳng khi pitch:**
- Các primitive được **ghép theo capability**, không phải một exploit đa tầng viết tay: chứng minh *verified reachability*, không phải *autonomous discovery*.
- Phần lớn chuỗi junior-dev là **modeled-path** (phụ thuộc giả định P7 lộ credential). Con số modeled phải trình bày tách khỏi observed, đúng như báo cáo đang làm.
- Mỗi control vẫn sửa một lỗ hổng; cascade đến từ lan truyền capability, không phải một control sửa nhiều bug.
- `effort` (S/M/L) là ước lượng do team nhập, không phải dữ liệu đo được.
- Ranking gộp unauthorized_transfer + financial_loss (cả observed lẫn modeled) để xếp thứ tự; observed và modeled vẫn hiển thị riêng.

### P1 — nếu đủ nguồn lực

- Scenario runner nhiều primitive, một reset (cờ `reset` cho executor) — flagship §5.2 chạy thật.
- Gate theo `reachable_endpoints` + đánh dấu privilege crossing.
- Oracle delta-aware; severity từ invariant; escape cURL.
- P2 trừ ví thật trong sandbox để có "unauthorized transfer" thay vì "potential".
- Trang dashboard "Financial Exposure Report" + bảng what-if.

### P2 — sau cuộc thi

- Ecosystem model YAML (users/merchants/wallets/tenants) và sandbox đa ví.
- ExternalFinding normalizer (SARIF/JSON: Nuclei, TruffleHog, Strix) + re-verify.
- LLM hypothesis generator cho chain trên topology chưa biết; đo Full-Chain Discovery Rate.
- Attack-path cut optimization (top-k controls) — chỉ khi single-control đã vững.
- Benchmark §6.8 trên nhiều scenario.

---

## Deliverable 8 — Architecture Decision & Verdict

**Verdict: REPOSITION.** Nền tảng (contracts, oracle tất định, proxy, retest) đủ tốt và trực tiếp phục vụ hướng mới; điều cần thay đổi là *đơn vị đo* và *câu chuyện sản phẩm*, cộng một lớp mỏng mới (financial extractor, control plane, what-if). Không cần pivot lớn; nhưng cũng không giữ hướng cũ vì "autonomous AI red-teaming" trùng gần như hoàn toàn với Strix/NodeZero/Pentera/Promptfoo.

1. **MiniRed có cần tồn tại như sản phẩm độc lập?** Có điều kiện: chỉ nếu deliverable "VNĐ quan sát + control ranking xác minh" được chứng minh hữu ích hơn cách ưu tiên hiện có (benchmark §6.8). Nếu không, MiniRed nên là một *module* (financial invariant oracle + what-if) gắn vào pipeline Strix/XoRa.
2. **Vì sao MoMo cần MiniRed nếu đã có Strix và Promptfoo?** Hai tool đó tìm và khai thác lỗ hổng; MiniRed dùng output đó để trả lời câu hỏi tài chính và ưu tiên remediation theo tiền. Đây là quan hệ upstream–downstream, không phải thay thế.
3. **Financial Blast Radius có đủ mạnh làm core differentiation?** Một mình thì chưa — CRQ đã nói chuyện bằng tiền. Kết hợp *observed* + *ledger invariant* + *counterfactual re-execution* thì là khoảng trống rõ nhất tìm được; vẫn là giả thuyết.
4. **BAS/APM đã giải quyết đến đâu?** Rất xa ở assume-breach, attack graph, choke point, retest per-finding (NodeZero), what-if mô hình hóa (XM, BloodHound, Kovrr). Chưa thấy ai đo VNĐ quan sát ở lớp ledger/business-logic và replay control trên toàn bộ path set.
5. **AI Agent mang lại gì mà deterministic/graph không có?** Trên topology đã biết: **gần như không** — playbook tất định + liệt kê là đủ và tái lập tốt hơn. Giá trị thật chỉ ở (a) map findings ngoài sang primitive/precondition, (b) đề xuất chain trên cấu hình chưa biết, (c) tìm tham số. Hiện agent 1-bước/4-bước chưa chứng minh được điều nào. **Không đặt AI ở trung tâm pitch.**
6. **Kiến trúc có đủ nền tảng?** Có cho P0 (dữ liệu tiền đã nằm trong state; oracle/proxy/retest dùng lại được). Thiếu: chaining, multi-entity sandbox, control plane.
7. **Component tạo complexity không tạo value:** AD/RCA/benchmark, `momo_sim` monitor song song, multi-provider LLM (giữ nhưng không quảng bá), `orchestration/topology.yaml` multi-agent (là quy trình build, không phải tính năng sản phẩm).
8. **Thay đổi tối thiểu để đủ khác biệt:** P0.1–P0.5 — một trang báo cáo VNĐ theo loại + bảng "bật control X giảm Y VNĐ", chạy thật trên sandbox, kèm limitation nói thẳng.

### Wave 3 (AI centerpiece — LLM Chain Planner, nhánh `feat/financial-exposure`)

Theo phản biện của team: với cuộc thi *AI Powered*, không được để AI là optional. Wave 3 đưa AI vào **đúng trung tâm của vòng lặp tấn công** mà vẫn giữ "AI sinh ra, code phán quyết".

`minired/chain_planner.py`: mỗi bước của chuỗi, planner nhận capability đang có + frontier reachable và **chọn hop tiếp theo + nêu giả thuyết vì sao nó đẩy compromise đi xa** (ưu tiên pivot mở khóa phần còn lại).
- **AI generates:** `LLMChainPlanner` (provider-agnostic qua `minired.llm`) đề xuất thứ tự hop. Nó chỉ được chọn trong frontier reachable; chọn ngoài frontier hoặc trả rác → bị loại, fallback về `DeterministicChainPlanner`. Không có provider → fallback, vòng lặp không bao giờ gãy (giống `LLMExploitAgent`).
- **Code decides:** Policy Oracle tất định vẫn verify từng hop; capability chỉ được cấp khi hop verified theo model. LLM **không thể bịa lan truyền** — nó chỉ định hướng và kể chuyện, bằng chứng là của code.
- Mỗi hop ghi `proposed_by` (`llm`/`deterministic`), `hypothesis`, `order`. UI `/chain` có toggle planner, badge "AI pick" + câu hypothesis trên hop do AI chọn; CLI `chain --planner llm`; API `POST /api/chain/run {"planner":"llm"}`.

**Giá trị thể hiện** (test `test_llm_planner_drives_hop_order_oracle_still_verifies`): với junior-dev, frontier đầu là {P6, P7, P8}; LLM chọn **P7 trước** (pivot, 3 grants) thay vì P6 theo id — AI tái sắp xếp có chủ đích, còn tập hop verified và số tiền vẫn do oracle quyết định, không đổi.

**Giới hạn phải nói thẳng:** AI điều phối *lựa chọn và thứ tự* trong tập reachable, chưa tự sinh payload mới hay khám phá lỗ hổng chưa biết; đây là *planning có kiểm chứng*, không phải *autonomous discovery*. Benchmark AI-vs-deterministic (Full-Chain Discovery Rate, Time-to-Verified, chi phí) thuộc P1/P2.

---

## Phụ lục — những gì đã kiểm và chưa kiểm

- Đã chạy: `pytest` 74 passed; `minired.cli run config/campaigns/refund_race.yaml` → CONFIRMED; `minired.eval --quick` (P1, P6 × 2 seeds).
- Chưa kiểm: LinkedIn post (không truy cập được, danh sách 12 repo lấy theo tài liệu gốc); Gartner CTEM/AEV (paywall); demo thật của bất kỳ vendor nào; fidelity của sandbox so với hệ thống MoMo.
- Không sử dụng source code hay dữ liệu của Xanima/XoRa; mọi nhận định về chúng dựa trên mô tả trong tài liệu gốc.
