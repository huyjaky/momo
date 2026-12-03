"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, ArrowBendDownRight, Prohibit, Lightning, Key, Sparkle } from "@phosphor-icons/react";
import {
  getChainProfiles,
  runChain,
  runChainWhatIf,
  fmtVnd,
  fmtExposure,
  chainEvidenceView,
  fmtRunAssumptions,
  CONDITIONAL_SCOPE,
  SCOPE_CAVEAT,
  type ChainPlanner,
  type ChainProfile,
  type ChainReport,
  type ChainWhatIf,
  type ControlStep,
  type HopResult,
  type HopStatus,
} from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui";
import { AsyncState } from "@/components/AsyncState";
import { ImpactTotals, AffectedEntities } from "@/components/Impact";
import { TracePanel } from "@/components/TracePanel";
import { FailureCascade } from "@/components/FailureCascade";

const HOP: Record<HopStatus, { node: string; code: string; label: string; chip: string }> = {
  verified: {
    node: "border-sig-red bg-sig-red",
    code: "text-fg",
    label: "text-sig-red",
    chip: "border-sig-red/40 bg-sig-red/12 text-sig-red",
  },
  blocked: {
    node: "border-sig-green bg-sig-green",
    code: "text-fg-muted",
    label: "text-sig-green",
    chip: "border-sig-green/40 bg-sig-green/12 text-sig-green",
  },
  unverified: {
    node: "border-sig-amber bg-ink-850 border-dashed",
    code: "text-fg-muted",
    label: "text-sig-amber",
    chip: "border-dashed border-sig-amber/50 bg-sig-amber/8 text-sig-amber",
  },
  unreachable: {
    node: "border-line-2 bg-ink-850",
    code: "text-fg-dim",
    label: "text-fg-dim",
    chip: "border-line-2 bg-ink-850 text-fg-dim",
  },
};

// A hop that opens the gate: reachable from the start (no enabler) yet grants scopes
// the rest of the chain needs. The whole lateral story pivots on it.
function pivotOf(report: ChainReport): string | null {
  const open = report.hops
    .filter((h) => h.status === "verified" && h.granted.length > 0 && h.enabled_by.length === 0)
    .sort((a, b) => b.granted.length - a.granted.length);
  return open[0]?.playbook ?? null;
}

function HopRow({ h, pivot, last }: { h: HopResult; pivot: string | null; last: boolean }) {
  const t = HOP[h.status] ?? HOP.unreachable;
  const isPivot = h.playbook === pivot;
  return (
    <li className="relative flex gap-4 pl-5">
      {/* spine + node */}
      <span
        aria-hidden
        className={`absolute left-[9px] top-6 bottom-0 w-px ${last ? "hidden" : ""} ${
          h.status === "unreachable" ? "bg-line" : "bg-line-2"
        }`}
      />
      <span
        aria-hidden
        className={`relative z-10 mt-5 h-[11px] w-[11px] shrink-0 rounded-full border-2 ${t.node} ${
          isPivot ? "ring-4 ring-iris-500/25" : ""
        }`}
      />
      <div className="min-w-0 flex-1 border-t border-line/70 py-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <span className={`tnum font-mono text-[26px] font-semibold leading-none tracking-tight ${t.code}`}>
            {h.playbook}
          </span>
          <span
            key={h.status}
            className={`flap inline-flex items-center rounded-full border px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wide ${t.chip}`}
            title={
              h.status === "blocked" || h.status === "unreachable"
                ? `${h.status} ${SCOPE_CAVEAT} only`
                : h.status === "unverified"
                  ? "insufficient evidence: no oracle verdict, not counted, not zero"
                  : undefined
            }
          >
            {h.status}
          </span>
          {isPivot ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-iris-500/40 bg-iris-500/12 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wide text-iris-300">
              <Key size={11} weight="fill" /> pivot
            </span>
          ) : null}
          {h.proposed_by === "llm" ? (
            <span
              className="inline-flex items-center gap-1 rounded-full border border-iris-400/40 bg-iris-500/10 px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-wide text-iris-300"
              title="An LLM planner chose this hop; the oracle still verified it."
            >
              <Sparkle size={11} weight="fill" /> AI pick
            </span>
          ) : null}
          {h.evidence === "locally_verified" ? (
            <span
              className="rounded-full border border-sig-amber/40 bg-sig-amber/10 px-2 py-0.5 text-[10.5px] font-medium text-sig-amber"
              title="The oracle verified this hop, but reaching it rests on a modeled propagation edge."
            >
              locally verified · modeled edge
            </span>
          ) : h.evidence === "fully_verified" ? (
            <span
              className="rounded-full border border-line-2 px-2 py-0.5 text-[10.5px] font-medium text-fg-muted"
              title="Verified, and every grant that made it reachable was observed."
            >
              fully verified
            </span>
          ) : null}
          <span className="truncate text-[13px] text-fg-muted">{h.boundary}</span>
        </div>
        {(h.enabled_by.length > 0 || h.granted.length > 0) && (
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[12px]">
            {h.enabled_by.length > 0 ? (
              <span className="inline-flex items-center gap-1.5 text-fg-dim">
                <ArrowBendDownRight size={13} className="text-fg-dim" />
                unlocked by
                <span className="font-mono font-medium text-iris-300">{h.enabled_by.join(" · ")}</span>
              </span>
            ) : null}
            {h.granted.length > 0 ? (
              <span className="inline-flex flex-wrap items-center gap-1.5">
                <span className="text-fg-dim">grants</span>
                {h.granted.map((g) => (
                  <span
                    key={g}
                    className="rounded border border-sig-green/30 bg-sig-green/8 px-1.5 py-0.5 font-mono text-[11px] text-sig-green"
                  >
                    {g}
                  </span>
                ))}
              </span>
            ) : null}
          </div>
        )}
        {h.status === "unverified" && h.reason ? (
          <p className="mt-2 text-[12px] text-sig-amber/90">insufficient evidence · {h.reason}</p>
        ) : null}
        {h.status === "verified" && h.evidence_gaps.length > 0 ? (
          <p className="mt-2 text-[12px] text-sig-amber/90">evidence gap · {h.reason}</p>
        ) : null}
        {h.proposed_by === "llm" && h.hypothesis ? (
          <p className="mt-2 flex items-start gap-1.5 text-[12px] italic text-iris-300/90">
            <Sparkle size={12} weight="fill" className="mt-0.5 shrink-0" />
            <span>{h.hypothesis}</span>
          </p>
        ) : null}
      </div>
    </li>
  );
}

function SummaryCell({
  value,
  label,
  sub,
  tone = "text-fg",
}: {
  value: string;
  label: string;
  sub?: string;
  tone?: string;
}) {
  return (
    <div className="px-5 py-5 first:pl-0">
      <div className={`tnum text-[40px] font-semibold leading-none tracking-tight ${tone}`}>{value}</div>
      <div className="mt-2 text-[13px] font-medium text-fg-muted">{label}</div>
      {sub ? <div className="mt-0.5 text-[12px] text-fg-dim">{sub}</div> : null}
    </div>
  );
}

function CascadeTable({
  steps,
  conditional,
  incomplete,
}: {
  steps: ControlStep[];
  conditional: boolean;
  incomplete: boolean;
}) {
  if (steps.length === 0) {
    return incomplete ? (
      <p className="px-4 py-3 text-[12.5px] text-sig-amber">
        Incomplete: no control reduced the measured exposure, but evidence is missing, so this is not a complete
        result.
      </p>
    ) : (
      <p className="px-4 py-3 text-[12.5px] text-fg-dim">No control reduces this exposure.</p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[13px]">
        <thead>
          <tr className="border-b border-line text-[11px] uppercase tracking-wide text-fg-dim">
            <th className="px-3 py-2 font-medium">Step</th>
            <th className="px-3 py-2 font-medium">Control</th>
            <th className="px-3 py-2 text-right font-medium">Effort</th>
            <th className="px-3 py-2 text-right font-medium">Removed</th>
            <th className="px-3 py-2 font-medium">Business regression</th>
            <th className="px-3 py-2 font-medium">Hops knocked out</th>
            {conditional ? <th className="px-3 py-2 font-medium">Assumes</th> : null}
          </tr>
        </thead>
        <tbody>
          {steps.map((s, i) => {
            const cum = steps.slice(0, i + 1).reduce((a, c) => a + c.effort, 0);
            return (
              <tr key={s.control} className="border-b border-line/60 align-top">
                <td className="px-3 py-3 tnum text-fg-dim">{i + 1}</td>
                <td className="px-3 py-3 font-mono text-[12.5px] text-fg">
                  {s.control}
                  {fmtRunAssumptions(s.residual).map((line) => (
                    <div key={line} className="font-sans text-[11px] text-fg-dim">
                      this run: {line}
                    </div>
                  ))}
                </td>
                <td className="px-3 py-3 text-right tnum text-fg-muted">
                  {s.effort} <span className="text-fg-dim">(Σ{cum})</span>
                </td>
                <td className={`whitespace-nowrap px-3 py-3 text-right tnum font-semibold ${conditional ? "text-sig-amber" : "text-sig-green"}`}>
                  {fmtVnd(s.removed_vnd)}
                  {s.evidence !== "complete" ? (
                    <div className="text-[11px] font-normal text-sig-amber">measured delta · incomplete evidence</div>
                  ) : null}
                  {s.reclassified.map((m) => (
                    <div key={m.hop} className="text-[11px] font-normal text-fg-dim">
                      {m.hop} reclassified {m.from} → {m.to} ({fmtVnd(m.vnd)}, not credited)
                    </div>
                  ))}
                </td>
                <td className="px-3 py-3 text-[12px]" title={s.regression_detail}>
                  <span className={s.regression_passed ? "text-sig-green" : "text-sig-red"}>
                    {s.regression_passed ? "pass" : "fail"}
                  </span>
                  <span className="ml-1.5 text-fg-dim">{s.regression_detail.split(":")[0]}</span>
                </td>
                <td className="px-3 py-3">
                  <div className="flex flex-wrap gap-1">
                    {s.hops_blocked.length === 0 ? (
                      <span className="text-fg-dim">—</span>
                    ) : (
                      s.hops_blocked.map((p) => (
                        <span key={p} className="rounded border border-line-2 px-1.5 py-0.5 font-mono text-[11px] text-fg-muted">
                          {p}
                        </span>
                      ))
                    )}
                  </div>
                </td>
                {conditional ? (
                  <td className="px-3 py-3 font-mono text-[11.5px] text-fg-muted">{s.assumptions.join(", ") || "—"}</td>
                ) : null}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function ChainPage() {
  const [profiles, setProfiles] = useState<ChainProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState<"chain" | "whatif" | null>(null);
  const [planner, setPlanner] = useState<ChainPlanner>("deterministic");
  const [report, setReport] = useState<ChainReport | null>(null);
  const [whatif, setWhatIf] = useState<ChainWhatIf | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  const load = useCallback(() => {
    getChainProfiles()
      .then((p) => {
        setProfiles(p);
        setError(null);
        setSelected((cur) => cur ?? p[0]?.profile ?? null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const runAll = async (profile: string) => {
    setSelected(profile);
    setRunError(null);
    setWhatIf(null);
    setBusy("chain");
    try {
      setReport(await runChain(profile, planner));
    } catch (e) {
      setReport(null);
      setRunError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const runWhatif = async () => {
    if (!selected) return;
    setBusy("whatif");
    setRunError(null);
    try {
      setWhatIf(await runChainWhatIf(selected));
    } catch (e) {
      setRunError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const verified = report?.hops.filter((h) => h.status === "verified") ?? [];
  const fully = report?.hops.filter((h) => h.evidence === "fully_verified").length ?? 0;
  const pivot = report ? pivotOf(report) : null;
  const view = report ? chainEvidenceView(report) : null;
  const missing = view?.missing ?? [];
  // Legend: what each assumption means. Affected paths differ per run and are shown with each run.
  const legend: Record<string, string> = {};
  if (whatif) {
    for (const e of [
      whatif.baseline,
      whatif.residual_all,
      ...[...whatif.verified_ranking, ...whatif.conditional_ranking].map((s) => s.residual),
    ]) {
      for (const [id, a] of Object.entries(e.assumptions)) legend[id] ??= a.rationale;
    }
  }

  return (
    <>
      <PageHeader
        title="Cross-system chain"
        description="Propagate one assumed compromise across trust boundaries. A hop is reachable only once an earlier verified hop grants its scopes — reachability is proven by execution, not narrated. Modeled-path hops rely on an assumed propagation edge and are reported apart from observed ones."
      />

      <div className="mb-5 flex flex-wrap gap-2">
        {profiles.map((p) => {
          const active = selected === p.profile;
          return (
            <Button
              key={p.profile}
              variant={active ? "primary" : "subtle"}
              busy={busy === "chain" && active}
              onClick={() => runAll(p.profile)}
            >
              {busy === "chain" && active ? <Lightning size={14} weight="fill" /> : <Play size={14} weight="fill" />}
              {p.id}
              <span className="opacity-70">· {p.role}</span>
            </Button>
          );
        })}
      </div>

      {/* planner: who chooses the hop order. AI generates, the oracle still verifies. */}
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <span className="text-[12px] uppercase tracking-wide text-fg-dim">Planner</span>
        <div className="inline-flex rounded-lg border border-line-2 p-0.5">
          {(["deterministic", "llm"] as ChainPlanner[]).map((p) => (
            <button
              key={p}
              onClick={() => setPlanner(p)}
              aria-pressed={planner === p}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors ${
                planner === p ? "bg-iris-500/15 text-iris-300" : "text-fg-dim hover:text-fg-muted"
              }`}
            >
              {p === "llm" ? <Sparkle size={13} weight={planner === p ? "fill" : "regular"} /> : null}
              {p === "llm" ? "AI planner" : "Deterministic"}
            </button>
          ))}
        </div>
        <span className="text-[12px] text-fg-dim">
          {planner === "llm"
            ? "An LLM proposes the hop order; the oracle still verifies every hop. Falls back to deterministic if no model is configured."
            : "Lowest-id reachable hop first — stable, no model needed."}
        </span>
      </div>

      <AsyncState loading={loading} error={error} onRetry={load} skeletonRows={3}>
        {runError ? (
          <div className="mb-6 rounded-lg border border-sig-red/35 bg-sig-red/8 px-4 py-3 text-sm text-sig-red">
            {runError}
          </div>
        ) : null}

        {!report ? (
          <p className="rounded-lg border border-dashed border-line-2 px-4 py-10 text-center text-sm text-fg-dim">
            Pick a breach profile above to run the chained assessment.
          </p>
        ) : (
          <div className="flex flex-col gap-6 feedin">
            {/* story strip — one board line, not three cards */}
            <section className="panel flex flex-col divide-y divide-line sm:flex-row sm:divide-x sm:divide-y-0 sm:px-5">
              <SummaryCell
                value={`${verified.length}/${report.hops.length}`}
                label="hops verified"
                sub={`${fully} fully · ${verified.length - fully} locally (modeled edge)`}
                tone="text-iris-300"
              />
              <SummaryCell
                value={pivot ?? "—"}
                label="pivot hop"
                sub={pivot ? "grants the credentials the chain needs" : "no single pivot"}
                tone="text-fg"
              />
              <SummaryCell
                value={view?.verifiedCell ?? ""}
                label="verified money reachable"
                sub={missing.length ? `observed paths only · no evidence for ${missing.join(", ")}` : "observed paths only"}
                tone="text-sig-amber"
              />
              <SummaryCell
                value={view?.conditionalCell ?? ""}
                label="conditional money reachable"
                sub={`modeled paths · ${Object.keys(report.assumptions ?? {}).length} assumption(s) · not added to verified`}
                tone="text-fg-muted"
              />
            </section>

            <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,400px)]">
              <section className="panel overflow-hidden">
                <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
                  <h2 className="text-sm font-semibold">Propagation path</h2>
                  <span className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-fg-dim">
                    {report.hops.some((h) => h.proposed_by === "llm") ? (
                      <span className="inline-flex items-center gap-1 text-iris-300">
                        <Sparkle size={11} weight="fill" /> AI-ordered
                      </span>
                    ) : null}
                    {report.breach_id}
                  </span>
                </div>
                <ol className="px-4 pb-4 pt-1">
                  {report.hops.map((h, i) => (
                    <HopRow key={h.playbook} h={h} pivot={pivot} last={i === report.hops.length - 1} />
                  ))}
                </ol>
                <p className="border-t border-line px-4 py-3 text-[12px] leading-relaxed text-fg-dim">
                  Blocked / unreachable hold {SCOPE_CAVEAT} only. Unverified means insufficient evidence: the hop is
                  not counted, and is not read as zero exposure. {CONDITIONAL_SCOPE}
                </p>
              </section>

              <div className="flex flex-col gap-6">
                <section className="panel p-5">
                  <h2 className="mb-3 text-sm font-semibold">
                    Observed-path impact
                    <span className="ml-2 text-[11px] font-normal text-fg-dim">money actually moved</span>
                  </h2>
                  {view?.observed.note ? (
                    <p className="mb-2 text-[11.5px] text-sig-amber">{view.observed.note}</p>
                  ) : null}
                  <ImpactTotals
                    totals={report.observed_impact.totals_vnd}
                    compact
                    emptyText={view?.observed.emptyText ?? undefined}
                  />
                  <div className="mt-5 flex items-center gap-2">
                    <h2 className="text-sm font-semibold text-fg-muted">Modeled-path impact</h2>
                    <span className="text-[11px] text-fg-dim">assumed propagation</span>
                  </div>
                  <div className="mt-3">
                    {view?.modeled.note ? (
                      <p className="mb-2 text-[11.5px] text-sig-amber">{view.modeled.note}</p>
                    ) : null}
                    <ImpactTotals
                      totals={report.modeled_impact.totals_vnd}
                      compact
                      emptyText={view?.modeled.emptyText ?? undefined}
                    />
                  </div>
                </section>

                <section className="panel p-5">
                  <h2 className="mb-3 text-sm font-semibold">Affected entities</h2>
                  <AffectedEntities affected={report.affected} />
                </section>
              </div>
            </div>

            {report.cascade?.length ? (
              <FailureCascade
                key={`cascade-${report.breach_id}-${report.planner}`}
                steps={report.cascade}
                services={report.services ?? []}
              />
            ) : null}

            <TracePanel
              key={`${report.breach_id}-${report.planner}`}
              topology={report.topology_mermaid ?? ""}
              sequence={report.sequence_mermaid ?? ""}
              initialHop={pivot}
              hops={[...report.hops]
                .filter((h) => h.sequence_mermaid)
                .sort((a, b) => a.order - b.order)
                .map((h) => ({ id: h.playbook, status: h.status, sequence: h.sequence_mermaid ?? "" }))}
            />

            <section className="panel overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
                <div className="flex items-center gap-2">
                  <Prohibit size={16} className="text-sig-green" />
                  <h2 className="text-sm font-semibold">What-if remediation</h2>
                  <span className="text-[11px] text-fg-dim">cascade- and effort-aware</span>
                </div>
                <Button variant="subtle" busy={busy === "whatif"} onClick={runWhatif}>
                  {busy === "whatif" ? <Lightning size={14} weight="fill" /> : <Play size={14} weight="fill" />}
                  {busy === "whatif" ? "Re-executing…" : "Run what-if"}
                </Button>
              </div>
              {whatif ? (
                <div className="feedin">
                  <div className="flex flex-wrap items-stretch divide-y divide-line border-b border-line sm:divide-x sm:divide-y-0">
                    <div className="px-5 py-4">
                      <div className="tnum text-2xl font-semibold text-sig-amber">
                        {fmtExposure(whatif.baseline.verified_realized_vnd, whatif.baseline.verified_measured_vnd)}
                      </div>
                      <div className="mt-1 text-[12px] text-fg-dim">baseline verified exposure (observed paths)</div>
                    </div>
                    <div className="px-5 py-4">
                      <div className="tnum text-2xl font-semibold text-fg-muted">
                        {fmtExposure(whatif.baseline.conditional_realized_vnd, whatif.baseline.conditional_measured_vnd)}
                      </div>
                      <div className="mt-1 text-[12px] text-fg-dim">baseline conditional exposure (modeled paths)</div>
                      {fmtRunAssumptions(whatif.baseline).map((line) => (
                        <div key={line} className="text-[11px] text-fg-dim">
                          baseline: {line}
                        </div>
                      ))}
                    </div>
                    <div className="px-5 py-4">
                      <div className="tnum text-2xl font-semibold text-sig-green">
                        {fmtExposure(whatif.residual_all.verified_realized_vnd, whatif.residual_all.verified_measured_vnd)} /{" "}
                        {fmtExposure(whatif.residual_all.conditional_realized_vnd, whatif.residual_all.conditional_measured_vnd)}
                      </div>
                      <div className="mt-1 text-[12px] text-fg-dim">
                        residual verified / conditional, all controls · {SCOPE_CAVEAT}
                      </div>
                      <div className="mt-1 text-[11px] text-fg-dim">{CONDITIONAL_SCOPE}</div>
                      {fmtRunAssumptions(whatif.residual_all).map((line) => (
                        <div key={line} className="text-[11px] text-fg-dim">
                          all controls: {line}
                        </div>
                      ))}
                    </div>
                    <div className="px-5 py-4">
                      <div
                        className={`text-2xl font-semibold ${
                          whatif.combined_regression_passed ? "text-sig-green" : "text-sig-red"
                        }`}
                      >
                        {whatif.combined_regression_passed ? "pass" : "fail"}
                      </div>
                      <div className="mt-1 text-[12px] text-fg-dim">business regression, recommended set together</div>
                    </div>
                  </div>
                  <h3 className="px-4 pt-3 text-[12px] font-semibold uppercase tracking-wide text-fg-dim">
                    Verified Exposure Ranking (default)
                    {whatif.ranking_evidence.verified === "incomplete" ? (
                      <span className="ml-2 text-sig-amber">· incomplete: evidence missing</span>
                    ) : null}
                  </h3>
                  <CascadeTable
                    steps={whatif.verified_ranking}
                    conditional={false}
                    incomplete={whatif.ranking_evidence.verified === "incomplete"}
                  />
                  <h3 className="px-4 pt-3 text-[12px] font-semibold uppercase tracking-wide text-fg-dim">
                    Conditional Exposure Ranking · holds only if the listed assumptions hold
                    {whatif.ranking_evidence.conditional === "incomplete" ? (
                      <span className="ml-2 text-sig-amber">· incomplete: evidence missing</span>
                    ) : null}
                  </h3>
                  <CascadeTable
                    steps={whatif.conditional_ranking}
                    conditional
                    incomplete={whatif.ranking_evidence.conditional === "incomplete"}
                  />
                  {whatif.unmeasured_controls.length > 0 ? (
                    <p className="px-4 pt-2 text-[12px] text-sig-amber">
                      Not measurable (re-run lacked evidence): {whatif.unmeasured_controls.join(", ")}
                    </p>
                  ) : null}
                  {Object.keys(legend).length > 0 ? (
                    <ul className="px-4 pt-2 text-[12px] leading-relaxed text-fg-dim">
                      {Object.entries(legend).map(([id, why]) => (
                        <li key={id}>
                          <span className="font-mono text-fg-muted">{id}</span> {why}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  {whatif.rejected.length > 0 ? (
                    <div className="border-b border-line px-4 py-3 text-[12.5px]">
                      <span className="font-semibold text-sig-red">Not recommended</span>
                      <span className="ml-2 text-fg-dim">breaks a legitimate operation</span>
                      <ul className="mt-1.5 flex flex-col gap-1">
                        {whatif.rejected.map((r) => (
                          <li key={r.control}>
                            <span className="font-mono text-fg">{r.control}</span>
                            <span className="ml-2 text-fg-dim">{r.reason}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  <p className="px-4 py-3 text-[12px] leading-relaxed text-fg-dim">
                    Greedy order per ranking: at each step the control removing the most VND of that kind per effort
                    point, measured by re-executing the whole chain — so a control that blocks an early hop is credited
                    for the downstream hops that then become unreachable. Observed and modeled figures are never summed. A control is ranked only if
                    its legitimate-operation check still passes with it on.
                  </p>
                </div>
              ) : (
                <p className="px-4 py-8 text-center text-sm text-fg-dim">
                  Run what-if to rank the controls by verified exposure removed per effort point.
                </p>
              )}
            </section>

            <p className="text-[12px] leading-relaxed text-fg-dim">
              Synthetic sandbox with seeded vulnerabilities; amounts are observed in the sandbox, not production losses.
              Primitives are composed by capability (proven reachability), not a hand-crafted multi-stage exploit.
            </p>
          </div>
        )}
      </AsyncState>
    </>
  );
}
