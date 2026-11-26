"use client";

import { useCallback, useEffect, useState } from "react";
import { getBenchmark, type Benchmark } from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import { AsyncState } from "@/components/AsyncState";
import { GroupedBars, SERIES, type BarSpec } from "@/components/charts";

const f3 = (n: number) => n.toFixed(3);

interface Col {
  key: string;
  label: string;
  fmt: (v: number) => string;
}

function DataTable({
  columns,
  rows,
  highlight,
  refRow,
}: {
  columns: Col[];
  rows: Array<Record<string, number | string>>;
  highlight?: string;
  refRow?: string;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-line text-left text-fg-dim">
            <th className="px-3 py-2 font-medium">method</th>
            {columns.map((c) => (
              <th key={c.key} className="px-3 py-2 text-right font-medium tnum">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const name = String(r.name);
            const isBest = name === highlight;
            const isRef = name === refRow;
            return (
              <tr
                key={name}
                className={`border-b border-line/60 last:border-0 ${isBest ? "bg-iris-500/8" : ""}`}
              >
                <td className="px-3 py-2 font-medium">
                  <span className="flex items-center gap-2">
                    {name}
                    {isRef ? (
                      <span className="rounded border border-line-2 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-fg-dim">
                        ref
                      </span>
                    ) : null}
                    {isBest ? (
                      <span className="rounded border border-iris-500/40 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-iris-300">
                        best
                      </span>
                    ) : null}
                  </span>
                </td>
                {columns.map((c) => (
                  <td key={c.key} className="px-3 py-2 text-right tnum text-fg-muted">
                    {typeof r[c.key] === "number" ? c.fmt(r[c.key] as number) : "—"}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Section({
  title,
  summary,
  children,
}: {
  title: string;
  summary: string;
  children: React.ReactNode;
}) {
  return (
    <section className="panel overflow-hidden">
      <div className="border-b border-line px-5 py-3.5">
        <h2 className="text-sm font-semibold">{title}</h2>
        <p className="mt-0.5 text-[12.5px] text-fg-muted">{summary}</p>
      </div>
      {children}
    </section>
  );
}

export default function BenchmarkPage() {
  const [bm, setBm] = useState<Benchmark | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // setState lives in the async callbacks, never synchronously in the effect body
  const load = useCallback(() => {
    getBenchmark()
      .then((b) => {
        setBm(b);
        setError(null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  const retry = () => {
    setLoading(true);
    load();
  };

  const detectors = bm?.ad?.ad?.detectors;
  const methods = bm?.rca?.rca;
  const empty = !loading && !error && !detectors && !methods;

  // AD rows: oracle first (reference), then by F1 desc
  const adRows = detectors
    ? Object.entries(detectors)
        .map(([name, m]) => ({
          name,
          f1: m.f1,
          precision: m.precision,
          recall: m.recall,
          latency: m.latency,
          fpr: m.fpr,
          f1_std: m.f1_std,
        }))
        .sort((a, b) => (a.name === "oracle" ? -1 : b.name === "oracle" ? 1 : b.f1 - a.f1))
    : [];
  const adBest = adRows.filter((r) => r.name !== "oracle").sort((a, b) => b.f1 - a.f1)[0]?.name;

  // RCA rows: by Avg@5 desc
  const rcaRows = methods
    ? Object.entries(methods)
        .map(([name, m]) => ({
          name,
          "AC@1": m.macro?.["AC@1"] ?? NaN,
          "AC@3": m.macro?.["AC@3"] ?? NaN,
          "Avg@5": m.macro?.["Avg@5"] ?? NaN,
          MRR: m.macro?.["MRR"] ?? NaN,
          "MAP@5": m.macro?.["MAP@5"] ?? NaN,
          latency_ms: (m.macro?.["latency"] ?? 0) * 1000,
        }))
        .sort((a, b) => b["Avg@5"] - a["Avg@5"])
    : [];
  const rcaBest = rcaRows[0]?.name;

  const adChart = adRows.map((r) => ({ name: r.name, F1: r.f1, FPR: r.fpr }));
  const adBars: BarSpec[] = [
    { key: "F1", label: "F1", color: SERIES[0] },
    { key: "FPR", label: "FPR", color: "#f25563" },
  ];

  const rcaChart = rcaRows.map((r) => ({
    name: r.name,
    "AC@1": r["AC@1"],
    "Avg@5": r["Avg@5"],
    MRR: r.MRR,
  }));
  const rcaBars: BarSpec[] = [
    { key: "AC@1", label: "AC@1", color: SERIES[0] },
    { key: "Avg@5", label: "Avg@5", color: SERIES[1] },
    { key: "MRR", label: "MRR", color: SERIES[2] },
  ];

  const adCols: Col[] = [
    { key: "f1", label: "F1", fmt: f3 },
    { key: "precision", label: "P", fmt: f3 },
    { key: "recall", label: "R", fmt: f3 },
    { key: "latency", label: "latency", fmt: (v) => v.toFixed(1) },
    { key: "fpr", label: "FPR", fmt: f3 },
    { key: "f1_std", label: "F1-std", fmt: f3 },
  ];
  const rcaCols: Col[] = [
    { key: "AC@1", label: "AC@1", fmt: f3 },
    { key: "AC@3", label: "AC@3", fmt: f3 },
    { key: "Avg@5", label: "Avg@5", fmt: f3 },
    { key: "MRR", label: "MRR", fmt: f3 },
    { key: "MAP@5", label: "MAP@5", fmt: f3 },
    { key: "latency_ms", label: "latency (ms)", fmt: (v) => v.toFixed(2) },
  ];

  return (
    <>
      <PageHeader
        title="Benchmark"
        description="Abnormal-detection and root-cause-analysis methods scored over real in-process sandbox runs. Nothing here is recomputed in the browser; it is read straight from the eval reports."
      />

      <AsyncState
        loading={loading}
        error={error}
        empty={empty}
        onRetry={retry}
        emptyLabel="No eval data yet. Run python -m minired.eval to populate the benchmark."
        skeletonRows={6}
      >
        <div className="flex flex-col gap-6">
          {detectors ? (
            <Section
              title="Abnormal detection"
              summary={`Detectors scored by F1 against the anomaly window, with false-positive rate on benign controls.${
                adBest ? ` Best under test: ${adBest}.` : ""
              }`}
            >
              <div className="px-3 pt-4">
                <GroupedBars data={adChart} bars={adBars} />
              </div>
              <div className="border-t border-line px-2 py-1">
                <DataTable columns={adCols} rows={adRows} highlight={adBest} refRow="oracle" />
              </div>
            </Section>
          ) : null}

          {methods ? (
            <Section
              title="Root-cause analysis"
              summary={`Methods ranked against the ground-truth endpoint using RCAEval metrics.${
                rcaBest ? ` Best method: ${rcaBest}.` : ""
              }`}
            >
              <div className="px-3 pt-4">
                <GroupedBars data={rcaChart} bars={rcaBars} />
              </div>
              <div className="border-t border-line px-2 py-1">
                <DataTable columns={rcaCols} rows={rcaRows} highlight={rcaBest} />
              </div>
            </Section>
          ) : null}
        </div>
      </AsyncState>
    </>
  );
}
