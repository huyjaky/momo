// Typed client for the MiniRed FastAPI backend. One place owns the base URL,
// the request plumbing, and the shapes the engine actually returns. Findings
// are never faked here: every value comes from a real endpoint.

export const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8050"
).replace(/\/+$/, "");

// ── shapes ──────────────────────────────────────────────────────────────────
export interface Campaign {
  name: string;
  file: string;
  playbook?: string | null;
}

export type Verdict = "CONFIRMED" | "PLAUSIBLE" | "FAILED" | string;
export type Severity = "critical" | "high" | "medium" | "low" | "info" | string;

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
  created_at?: string;
}

export interface CampaignState {
  campaign: string;
  status: string;
  steps: number;
  findings: Finding[];
  started_at?: string;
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
