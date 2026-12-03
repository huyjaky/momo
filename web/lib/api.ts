// Typed client for the MiniRed FastAPI backend. One place owns the base URL,
// the request plumbing, and the shapes the engine actually returns. Findings
// are never faked here: every value comes from a real endpoint.

// Default to same-origin: calls hit /api/* on the Next server, which proxies them to the
// backend (see next.config.ts rewrites) — no CORS needed. Set NEXT_PUBLIC_API_BASE to call
// a backend origin directly instead (then the backend must allow this origin via CORS).
export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "").replace(/\/+$/, "");

// ── shapes ──────────────────────────────────────────────────────────────────
export interface Campaign {
  name: string;
  file: string;
  playbook?: string | null;
}

export type Verdict = "CONFIRMED" | "PLAUSIBLE" | "FAILED" | string;
export type Severity = "critical" | "high" | "medium" | "low" | "info" | string;

// ── financial exposure (observed in the synthetic sandbox) ───────────────────
export type ImpactKind =
  | "unauthorized_transfer"
  | "financial_loss"
  | "locked_funds"
  | "potential_exposure"
  | "data_exposure";

export interface ImpactItem {
  kind: ImpactKind;
  amount_vnd: number;
  asset_key: string;
  invariant_id: string;
  entities: Record<string, string[]>;
  detail: string;
}

export interface FinancialImpact {
  items: ImpactItem[];
  totals_vnd: Record<string, number>;
  affected: Record<string, string[]>;
}

export interface Finding {
  id: string;
  title: string;
  category: string;
  severity: Severity;
  verdict: Verdict;
  cwe?: string | null;
  invariant_violated?: string | null;
  attack_path_id?: string | null;
  poc_curl: string[];
  evidence: Record<string, unknown>;
  remediation: string;
  boundaries_crossed?: string[];
  financial_impact?: FinancialImpact | null;
  created_at?: string;
}

// VND grouped the Vietnamese way: 2500000 -> "2.500.000 ₫".
export function fmtVnd(amount: number): string {
  return amount.toLocaleString("vi-VN") + " ₫";
}

/** An exposure total that may lack evidence: a null total is "unverified" (with the measured
 *  subtotal when there is one), never a bare zero. */
export function fmtExposure(realized: number | null, measured: number): string {
  if (realized !== null) return fmtVnd(realized);
  return measured > 0 ? `unverified · ${fmtVnd(measured)} measured` : "unverified";
}

/** Hops whose evidence is incomplete in an exposure vector. */
export function missingEvidence(e: Exposure): string[] {
  return Array.from(new Set([...e.unverified_hops, ...e.evidence_gap_hops])).sort();
}

/** One run's assumptions with the paths they affect IN THAT RUN, e.g. "A-P7 → P1, P5". */
export function fmtRunAssumptions(e: Exposure): string[] {
  return Object.entries(e.assumptions ?? {}).map(([id, a]) => `${id} → ${a.affects.join(", ") || "—"}`);
}

/** How an impact panel renders: `note` labels retained figures, `emptyText` replaces the
 *  "no impact observed" empty state when evidence is missing. Both null = complete evidence. */
export interface ImpactPanelView {
  note: string | null;
  emptyText: string | null;
}

/** Evidence-aware strings for the chain summary cells and the two impact panels. */
export function chainEvidenceView(
  report: Pick<ChainReport, "exposure" | "observed_impact" | "modeled_impact">,
): {
  missing: string[];
  verifiedCell: string;
  conditionalCell: string;
  observed: ImpactPanelView;
  modeled: ImpactPanelView;
} {
  const e = report.exposure;
  const missing = missingEvidence(e);
  const panel = (totals: Record<string, number>, evidence: string): ImpactPanelView => {
    if (evidence === "complete") return { note: null, emptyText: null };
    const gap = `no evidence for ${missing.join(", ")}`;
    return Object.values(totals).some((v) => v > 0)
      ? { note: `measured subtotal · lower bound · ${gap}`, emptyText: null }
      : { note: null, emptyText: `No money measured · unverified (${gap})` };
  };
  return {
    missing,
    verifiedCell: fmtExposure(e.verified_realized_vnd, e.verified_measured_vnd),
    conditionalCell: fmtExposure(e.conditional_realized_vnd, e.conditional_measured_vnd),
    observed: panel(report.observed_impact.totals_vnd, e.verified_evidence ?? e.evidence),
    modeled: panel(report.modeled_impact.totals_vnd, e.conditional_evidence ?? e.evidence),
  };
}

/** Blocked / unreachable / a zero residual are claims bounded by this, never absolute. */
export const SCOPE_CAVEAT = "within the tested model, scope and budget";

// What the conditional figures cover (R4-F1); same text as chain.CONDITIONAL_SCOPE.
export const CONDITIONAL_SCOPE =
  "Conditional tested scope: observed-path hops run first, so Verified never rests on " +
  "modeled-path state. Each hop that ran before a modeled-path hop changed sandbox state is " +
  "re-tested once, on the final state: money it adds there is conditional (reported as " +
  "<hop>~modeled-state, increase only), and a re-test with no verdict is unverified, never " +
  "0. Intermediate modeled-path states are not tested, and a verdict change with no new " +
  "money is not reported.";

export const IMPACT_LABEL: Record<ImpactKind, string> = {
  unauthorized_transfer: "Unauthorized transfer",
  financial_loss: "Financial loss",
  locked_funds: "Locked funds",
  potential_exposure: "Potential exposure",
  data_exposure: "Data exposure",
};

export interface CampaignState {
  campaign: string;
  status: string;
  steps: number;
  findings: Finding[];
  started_at?: string;
  sequence_mermaid?: string; // attacker -> gateway -> microservices (gateway spans)
  topology_mermaid?: string;
  cascade?: CascadeStep[];
  services?: ServiceNode[];
}

// ── failure cascade: what one injected fault does, stage by stage ───────────
export interface TraceSpan {
  service: string;
  store: string;
  method: string;
  path: string;
  status: number;
  ms: number;
}

export interface CascadeStep {
  order: number;
  playbook: string;
  name: string;
  claim: string;
  entry: string;
  cause: string;
  boundary: string;
  status: string; // verified | blocked
  evidence: string; // fully_verified | locally_verified | blocked
  spans: TraceSpan[];
  broken: { id: string; description: string; severity: string; category: string }[];
  impact: ImpactItem[];
  enabled_by: string[];
  granted: string[];
  unlocks: string[];
}

export interface ServiceNode {
  name: string;
  store: string;
}

export type SentinelStatus =
  | "NEEDS_FIX"
  | "RETEST_FAIL"
  | "RETEST_PASS"
  | "NOT_EXPLOITABLE"
  | "DETECTED"
  | string;

export interface SentinelFinding {
  id: string;
  playbook: string;
  invariant: string;
  status: SentinelStatus;
  evidence: Record<string, unknown>;
  exploit_trace: { method_used?: string; steps?: number } & Record<string, unknown>;
  remediation: string;
  ts?: string;
}

export interface Playbook {
  id: string;
  name: string;
  targets: string[];
}

export interface SentinelEvent {
  ts?: string;
  kind: string;
  path: string;
  method: string;
}

export interface Detector {
  f1: number;
  precision: number;
  recall: number;
  pa_f1: number;
  latency: number;
  fpr: number;
  f1_std: number;
  skipped: boolean;
  per_case: Record<string, { f1: number; p: number; r: number; paf1: number; lat: number }>;
  f1_seeds: { mean: number; std: number };
}

export interface AdReport {
  meta: { cases: string[]; seeds: number; pre: number; tail: number };
  ad: { cases: string[]; n_runs: number; detectors: Record<string, Detector> };
}

export interface RcaMethod {
  macro: Record<string, number>; // AC@1, AC@3, AC@5, Avg@5, MRR, MAP@5, latency
  cases: Record<string, unknown>;
  seeds: Record<string, { mean: number; std: number }>;
}

export interface RcaReport {
  meta: { cases: string[]; seeds: number };
  rca: Record<string, RcaMethod>;
}

export interface Benchmark {
  ad?: AdReport;
  rca?: RcaReport;
  leaderboard?: string;
}

// ── what-if remediation (per-control, single-primitive) ──────────────────────
export interface ControlResult {
  control: string;
  fixes_playbook: string;
  description: string;
  exposure_vnd: Record<string, number>;
  reduction_vnd: Record<string, number>;
  paths_blocked: string[];
  data_exposures_removed: number;
  regression_passed?: boolean;
  regression_detail?: string;
}

export interface PrimitiveResult {
  playbook: string;
  confirmed: boolean;
  invariants_violated: string[];
  totals_vnd: Record<string, number>;
}

export interface ScenarioRun {
  controls: string[];
  primitives: PrimitiveResult[];
  impact: FinancialImpact;
}

export interface WhatIfReport {
  scenario: string[];
  baseline: ScenarioRun;
  controls: ControlResult[];
  combined: ScenarioRun;
  rejected?: string[];
  notes: string[];
  generated_at?: string;
}

// ── cross-system chained assessment ──────────────────────────────────────────
// "unverified" = insufficient evidence (no oracle verdict); never counted, never read as zero.
export type HopStatus = "verified" | "blocked" | "unverified" | "unreachable" | string;

export interface HopResult {
  playbook: string;
  boundary: string;
  status: HopStatus;
  invariants_violated: string[];
  requires: string[];
  enabled_by: string[];
  granted: string[];
  grant_basis: string;
  depends_on_modeled: boolean;
  assumptions: string[]; // modeled-edge assumption IDs this hop relies on
  reason: string; // why evidence is missing (unverified, or verified with gaps)
  evidence_gaps: string[]; // targeted invariants with no oracle verdict
  impact: FinancialImpact;
  proposed_by: string; // "llm" | "deterministic"
  hypothesis: string;
  order: number;
  // fully_verified: every enabling grant observed · locally_verified: rests on a modeled edge
  evidence?: "fully_verified" | "locally_verified" | "blocked" | "unreachable" | string;
  sequence_mermaid?: string; // this hop alone
}

export type ChainPlanner = "deterministic" | "llm";

export interface ChainReport {
  breach_id: string;
  start_capabilities: string[]; // the assumed foothold only
  acquired_capabilities: string[]; // granted by verified hops
  hops: HopResult[];
  observed_impact: FinancialImpact;
  modeled_impact: FinancialImpact;
  boundaries_crossed: string[];
  affected: Record<string, string[]>;
  assumptions: Record<string, Assumption>;
  unverified_hops: string[];
  evidence: "complete" | "unverified"; // unverified => impact totals are measured subtotals
  exposure: Exposure;
  planner: string;
  notes: string[];
  sequence_mermaid?: string;
  topology_mermaid?: string;
  cascade?: CascadeStep[];
  services?: ServiceNode[];
}

export interface Assumption {
  edge: string;
  rationale: string;
  grants: string[];
  affects: string[];
}

/** Exposure of one chain run. Realized totals are null when evidence is incomplete. */
export interface Exposure {
  evidence: "complete" | "unverified"; // any hop lacks evidence
  verified_evidence?: "complete" | "unverified"; // an observed-path hop lacks evidence
  conditional_evidence?: "complete" | "unverified"; // any hop (modeled paths build on observed state)
  unverified_hops: string[];
  evidence_gap_hops: string[];
  verified_hops: number;
  fully_verified_hops?: number; // verified hops whose own route was observed
  observed_vnd: Record<string, number>; // measured, per kind
  modeled_vnd: Record<string, number>; // measured, per kind
  verified_realized_vnd: number | null;
  conditional_realized_vnd: number | null;
  verified_measured_vnd: number; // what the oracle verified: a lower bound if unverified
  conditional_measured_vnd: number;
  assumptions: Record<string, Assumption>; // assumptions used in this run, with affected paths
}

export interface Reclassified {
  hop: string;
  from: "verified" | "conditional";
  to: "verified" | "conditional";
  vnd: number;
}

export interface ControlStep {
  control: string;
  effort: number;
  removed_vnd: number; // measured delta in this ranking's class
  evidence: "complete" | "incomplete";
  hops_blocked: string[];
  assumptions: string[];
  reclassified: Reclassified[]; // changed class under this control: not credited
  residual: Exposure;
  regression_passed: boolean; // legitimate operation still works with this control on
  regression_detail: string;
  recommendation: "recommend" | "conditional" | string;
}

export type RankingEvidence = "complete" | "incomplete";

export interface ChainWhatIf {
  breach_id: string;
  baseline: Exposure;
  verified_ranking: ControlStep[];
  conditional_ranking: ControlStep[];
  assumptions: Record<string, Assumption>;
  ranking_evidence: { verified: RankingEvidence; conditional: RankingEvidence };
  unmeasured_controls: string[];
  residual_all: Exposure;
  rejected: { control: string; reason: string }[]; // failed business regression: never ranked
  combined_regression_passed: boolean;
  notes: string[];
}

export interface ChainProfile {
  profile: string;
  id: string;
  role: string;
}

// ── plumbing ─────────────────────────────────────────────────────────────────
export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(0, `Cannot reach the API at ${API_BASE}. Is the backend running?`);
  }
  const text = await res.text();
  const data = text ? (JSON.parse(text) as unknown) : null;
  if (!res.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : `Request failed (${res.status})`;
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

// ── endpoints ────────────────────────────────────────────────────────────────
export const getCampaigns = () => request<Campaign[]>("/api/campaigns");

export const runCampaign = (campaign: string) =>
  request<CampaignState>("/api/run", { method: "POST", body: JSON.stringify({ campaign }) });

export const getPlaybooks = () => request<Playbook[]>("/api/sentinel/playbooks");

export const sentinelRun = (playbook: string) =>
  request<SentinelFinding>("/api/sentinel/run", {
    method: "POST",
    body: JSON.stringify({ playbook }),
  });

export const sentinelRetest = (finding_id: string) =>
  request<{ id: string; status: SentinelStatus; finding: SentinelFinding }>(
    "/api/sentinel/retest",
    { method: "POST", body: JSON.stringify({ finding_id }) },
  );

export const getSentinelFindings = () => request<SentinelFinding[]>("/api/sentinel/findings");

export const getBenchmark = () => request<Benchmark>("/api/benchmark.json");

export const sentinelEventsUrl = () => `${API_BASE}/api/sentinel/events`;

export const runWhatIf = (playbooks?: string[], controls?: string[]) =>
  request<WhatIfReport>("/api/whatif", {
    method: "POST",
    body: JSON.stringify({ playbooks: playbooks ?? null, controls: controls ?? null }),
  });

export const getChainProfiles = () => request<ChainProfile[]>("/api/chain/profiles");

export const runChain = (profile: string, planner: ChainPlanner = "deterministic") =>
  request<ChainReport>("/api/chain/run", {
    method: "POST",
    body: JSON.stringify({ profile, planner }),
  });

export const runChainWhatIf = (profile: string) =>
  request<ChainWhatIf>("/api/chain/whatif", { method: "POST", body: JSON.stringify({ profile }) });
