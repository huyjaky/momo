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
export type HopStatus = "verified" | "blocked" | "unreachable" | string;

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
  start_capabilities: string[];
  hops: HopResult[];
  observed_impact: FinancialImpact;
  modeled_impact: FinancialImpact;
  boundaries_crossed: string[];
  affected: Record<string, string[]>;
  planner: string;
  notes: string[];
  sequence_mermaid?: string;
  topology_mermaid?: string;
}

export interface ChainExposure {
  verified_hops: number;
  fully_verified_hops: number;
  observed_vnd: Record<string, number>;
  modeled_vnd: Record<string, number>;
  observed_realized_vnd: number;
  conditional_realized_vnd: number;
}

export interface ControlStep {
  control: string;
  effort: number;
  basis: "observed" | "conditional";
  removed_vnd: number;
  observed_removed_vnd: number;
  conditional_removed_vnd: number;
  hops_blocked: string[];
  residual: ChainExposure;
  regression_passed: boolean;
  regression_detail: string;
  recommendation: "recommend" | "conditional" | string;
}

export interface ChainWhatIf {
  breach_id: string;
  baseline: ChainExposure;
  observed: ControlStep[];
  conditional: ControlStep[];
  rejected: { control: string; reason: string }[];
  combined_regression_passed: boolean;
  residual_all: ChainExposure;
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
