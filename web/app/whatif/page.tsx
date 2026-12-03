"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, Lightning } from "@phosphor-icons/react";
import {
  runWhatIf,
  fmtVnd,
  IMPACT_LABEL,
  type WhatIfReport,
  type ControlResult,
  type ImpactKind,
} from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui";
import { AsyncState } from "@/components/AsyncState";
import { ImpactTotals } from "@/components/Impact";

function SummaryCell({ value, label, sub, tone = "text-fg" }: { value: string; label: string; sub?: string; tone?: string }) {
  return (
    <div className="px-5 py-5 first:pl-0">
      <div className={`tnum text-[40px] font-semibold leading-none tracking-tight ${tone}`}>{value}</div>
      <div className="mt-2 text-[13px] font-medium text-fg-muted">{label}</div>
      {sub ? <div className="mt-0.5 text-[12px] text-fg-dim">{sub}</div> : null}
    </div>
  );
}

const REALIZED: ImpactKind[] = ["unauthorized_transfer", "financial_loss"];

function reductionLabel(c: ControlResult): { text: string; tone: string } {
  const removed = Object.entries(c.reduction_vnd).filter(([, v]) => v > 0);
  if (removed.length === 0) {
    return c.data_exposures_removed > 0
      ? { text: `${c.data_exposures_removed} data leak${c.data_exposures_removed === 1 ? "" : "s"}`, tone: "text-sig-slate" }
      : { text: "—", tone: "text-fg-dim" };
  }
  const [kind, vnd] = removed[0] as [ImpactKind, number];
  const tone = REALIZED.includes(kind) ? "text-sig-green" : "text-iris-300";
  return { text: `${fmtVnd(vnd)} · ${IMPACT_LABEL[kind] ?? kind}`, tone };
}

export default function WhatIfPage() {
  const [report, setReport] = useState<WhatIfReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // setState lives only in the async callbacks, never synchronously in the effect body.
  const load = useCallback(() => {
    runWhatIf()
      .then((r) => {
        setReport(r);
        setError(null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  const rerun = () => {
    setLoading(true);
    load();
  };

  const baseConfirmed = report?.baseline.primitives.filter((p) => p.confirmed).length ?? 0;
  const residual = report?.combined.primitives.filter((p) => p.confirmed).length ?? 0;

  return (
    <>
      <PageHeader
        title="What-if remediation"
        description="Each security control is enabled alone through the admin-only control plane and the scenario is re-executed. The exposure a control removes is measured, never estimated, and the attacker side cannot toggle controls."
        action={
          <Button variant="subtle" busy={loading} onClick={rerun}>
            {loading ? <Lightning size={14} weight="fill" /> : <Play size={14} weight="fill" />}
            {loading ? "Re-executing…" : "Re-run"}
          </Button>
        }
      />

      <AsyncState loading={loading} error={error} onRetry={load} skeletonRows={5}>
        {report ? (
          <div className="flex flex-col gap-6 feedin">
            <section className="panel flex flex-col divide-y divide-line sm:flex-row sm:divide-x sm:divide-y-0 sm:px-5">
              <SummaryCell
                value={`${baseConfirmed}/${report.scenario.length}`}
                label="primitives confirmed"
                sub="baseline, all controls off"
                tone="text-iris-300"
              />
              <SummaryCell value={`${report.controls.length}`} label="controls evaluated" sub="one re-run each" />
              <SummaryCell
                value={`${residual}`}
                label="confirmed, all controls on"
                sub="residual exposure"
                tone={residual === 0 ? "text-sig-green" : "text-sig-amber"}
              />
            </section>

            <section className="panel p-5">
              <h2 className="mb-3 text-sm font-semibold">Baseline exposure (all controls off)</h2>
              <ImpactTotals totals={report.baseline.impact.totals_vnd} compact />
            </section>

            <section className="panel overflow-hidden">
              <div className="border-b border-line px-4 py-3">
                <h2 className="text-sm font-semibold">Control ranking</h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px]">
                  <thead>
                    <tr className="border-b border-line text-[11px] uppercase tracking-wide text-fg-dim">
                      <th className="px-4 py-2 font-medium">#</th>
                      <th className="px-4 py-2 font-medium">Control</th>
                      <th className="px-4 py-2 font-medium">Fixes</th>
                      <th className="px-4 py-2 font-medium">Removes</th>
                      <th className="px-4 py-2 font-medium">Paths blocked</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.controls.map((c, i) => {
                      const r = reductionLabel(c);
                      return (
                        <tr key={c.control} className="border-b border-line/60 align-top">
                          <td className="px-4 py-3 tnum text-fg-dim">{i + 1}</td>
                          <td className="px-4 py-3">
                            <div className="font-mono text-[12.5px] text-fg">{c.control}</div>
                            <div className="mt-0.5 max-w-sm text-[12px] text-fg-dim">{c.description}</div>
                            {c.regression_passed === false ? (
                              <div className="mt-1 text-[12px] text-sig-red" title={c.regression_detail}>
                                Not recommended: breaks a legitimate operation
                              </div>
                            ) : null}
                          </td>
                          <td className="px-4 py-3 font-mono text-[12px] text-iris-300">{c.fixes_playbook}</td>
                          <td className={`px-4 py-3 tnum font-medium ${r.tone}`}>{r.text}</td>
                          <td className="px-4 py-3">
                            <div className="flex flex-wrap gap-1">
                              {c.paths_blocked.map((p) => (
                                <span key={p} className="rounded border border-line-2 px-1.5 py-0.5 font-mono text-[11px] text-fg-muted">
                                  {p}
                                </span>
                              ))}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>

            <ul className="flex flex-col gap-1 text-[12px] leading-relaxed text-fg-dim">
              {report.notes.map((n, i) => (
                <li key={i}>· {n}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </AsyncState>
    </>
  );
}
