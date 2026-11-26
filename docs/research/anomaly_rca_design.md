# Anomaly Detection + RCA for MiniRed — research-grounded design & metrics

Goal: make MiniRed's **Abnormal Detection** and **Root Cause Analysis** two *measurable,
benchmarked* subsystems with proper comparison numbers (effectiveness + consistency), on
the standards used by RCAEval / BARO / OpenRCA (the microservice AD+RCA community).

## Why our setup is ideal (from the literature)
- Luan Pham's thesis + survey (Barata 2026, 117 studies): most work treats **AD and RCA
  separately and assumes AD is correct**; inaccurate AD badly hurts RCA (BARO integrates
  them). **Event data (API calls, config changes) is underexplored.** -> MiniRed is
  event-based (HTTP mutations) AND has a *perfect invariant oracle as ground truth*, so we
  can rigorously score detectors/RCA that do NOT see the oracle.
- "Does Graph Structure Earn Its Place in RCA?" (RCAEval, 2026): GNNs do **not** reliably
  beat flat/statistical models in-distribution -> prefer strong simple baselines
  (change-point, recency, correlation) before anything heavy. (Ponytail.)
- PulseX (2026): ensemble AD + GenAI RCA -> 88.7% F1 (AD), 95.2% precision (RCA) — template
  for "ensemble detectors + LLM RCA".
- NSF Chameleon AD goals: model selection without labels, localization, NL explanations,
  **calibrated decisions**. CAPER-9B RCA: 84.53% acc / 90.60% MRR (target-class numbers).

## Ground truth (we own it)
- **AD ground truth:** the invariant oracle. For a run, the "anomaly onset" = first event
  after which any invariant is violated on the snapshot; the "which" = that invariant id.
- **RCA ground truth:** each playbook declares its true root cause = (endpoint/action,
  invariant, entity). E.g. P6 -> `POST /checkout/order` trusts client amount -> INV-AMOUNT-SERVERSIDE.
  Store a `root_cause` block per playbook in registry.yaml (additive) so the harness has labels.

## Subsystem A — Abnormal Detection (detectors under test, NONE may read the oracle)
Operate on the event stream + derived metrics (ledger sum, per-wallet balance/held, refund
count, settled-vs-price gap, promo budget, tool-call intent rate, cross-tenant read count,
request rate). Detectors:
1. `oracle` — invariant oracle (UPPER BOUND / reference; perfect by construction).
2. `zscore` — rolling z-score / EWMA residual per metric; flag |resid|>k*sigma. (predictive: forecast next, threshold residual.)
3. `cusum` / `bocpd` — CUSUM or Bayesian online change-point on the metric vector (BARO-style). The "detect onset" method.
4. `ensemble` — majority/any-vote over 2+3 (PulseX-style).
5. (optional) `llm` — feed recent events window -> provider-agnostic LLM -> anomalous? (uses minired/llm).
Metrics (per case + macro-avg): **Precision, Recall, F1** (point-adjusted variant too),
**Detection latency** (events from true onset to first correct flag), **FPR** on a benign-only
run. **Consistency** = mean +/- std of F1 and latency across N>=10 seeded runs (the user's
"tinh nhat quan"). Report a table: detector x {F1, P, R, latency, FPR, F1-std}.

## Subsystem B — Root Cause Analysis (rank candidate root causes)
Input: the detected anomaly (invariant + evidence + event log + state-before/after diff +
attack trace). Output: ranked list of candidate root causes (endpoint/action/entity).
Methods (to COMPARE):
1. `recency` — last mutating endpoint(s) before onset, ranked by recency. (Strong baseline / spectrum.)
2. `correlation` — rank endpoints by correlation of their calls with the breached metric's change-point (BARO-style attribution).
3. `invariant_map` — map broken invariant -> endpoints that write the state it reads (static dependency from the surface). Deterministic baseline.
4. `llm_rca` — provider-agnostic LLM reasons over event log + state diff + invariant -> root cause + propagation path + remediation (PulseX/RCAgentBench/OpsCortex style). The "deep" RCA.
Metrics (RCAEval/BARO standard): **AC@1, AC@3, AC@5, Avg@5** (= mean AC@k, k=1..5), **MRR**,
**MAP@5**; plus RCA latency. Per case + macro-avg. Table: method x {AC@1, AC@3, Avg@5, MRR, MAP@5, latency}.

## Eval harness (produces the comparison numbers)
`minired/eval/` — `python -m minired.eval` runs: for each of the 9 cases x N seeds:
boot target + benign traffic, inject the attack, record event log + oracle ground truth,
run every AD detector + every RCA method, score vs ground truth. Emit
`artifacts/eval/ad_report.{json,md}` and `rca_report.{json,md}` (comparison tables + mean+/-std),
and a `leaderboard.md`. Deterministic seeds; benign-only control run for FPR. Keep it fast
(in-process ASGI). Tests assert the harness runs and the oracle reference scores F1~1.0 /
AC@1~1.0 (sanity), and that a weak baseline scores strictly lower (separation exists).

## Key references (SciSpace)
- RCAEval (Pham, Zhang, Ha 2024, 55 cit) — benchmark, 735 cases, 15 baselines, AC@k/Avg@k.
- BARO (Pham et al. 2024) — integrated AD+RCA, Multivariate Bayesian Online Change Point + nonparametric test; Avg@5.
- Smarter-BARO (2025) — outlier filtering + ranking -> Avg@5 0.77->0.92.
- Barata et al. 2026 — survey (117 studies) of microservice AD+RCA.
- RootScan (2025), MicroInspect (2026), PulseX (2026), RCAgentBench (2026), PetShop/AnoMod datasets.
