"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, CaretRight } from "@phosphor-icons/react";
import {
  getBenchmark,
  getPlaybooks,
  getSentinelFindings,
  type Benchmark,
  type Playbook,
  type SentinelFinding,
} from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import { Button, Metric } from "@/components/ui";
import { StatusBadge } from "@/components/StatusBadge";
import { AsyncState } from "@/components/AsyncState";

const fmt = (n?: number) => (n == null ? "—" : n.toFixed(3));

function bestDetector(bm: Benchmark): { name: string; f1: number } | null {
  const d = bm.ad?.ad?.detectors;
  if (!d) return null;
  let best: { name: string; f1: number } | null = null;
  for (const [name, m] of Object.entries(d)) {
    if (name === "oracle" || m.skipped) continue;
    if (!best || m.f1 > best.f1) best = { name, f1: m.f1 };
  }
  return best;
}

function bestRca(bm: Benchmark): { name: string; avg: number } | null {
  const r = bm.rca?.rca;
  if (!r) return null;
  let best: { name: string; avg: number } | null = null;
  for (const [name, m] of Object.entries(r)) {
    const avg = m.macro?.["Avg@5"];
    if (avg == null) continue;
    if (!best || avg > best.avg) best = { name, avg };
  }
  return best;
}

function latestByPlaybook(fs: SentinelFinding[]): Record<string, SentinelFinding> {
  const out: Record<string, SentinelFinding> = {};
  for (const f of fs) {
    const cur = out[f.playbook];
    if (!cur || String(f.ts ?? "") > String(cur.ts ?? "")) out[f.playbook] = f;
  }
  return out;
}

export default function OverviewPage() {
  const [bm, setBm] = useState<Benchmark | null>(null);
  const [pbs, setPbs] = useState<Playbook[]>([]);
  const [finds, setFinds] = useState<SentinelFinding[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // setState lives in the async callbacks, never synchronously in the effect body
  const load = useCallback(() => {
    Promise.all([getBenchmark(), getPlaybooks(), getSentinelFindings()])
      .then(([b, p, f]) => {
        setBm(b);
        setPbs(p);
        setFinds(f);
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

  const latest = latestByPlaybook(finds);
  const det = bm ? bestDetector(bm) : null;
  const rca = bm ? bestRca(bm) : null;
  const oracleF1 = bm?.ad?.ad?.detectors?.oracle?.f1;
  const cases = bm?.ad?.ad?.cases?.length ?? (pbs.length || undefined);
  const seeds = bm?.ad?.meta?.seeds;
  const hasEval = oracleF1 != null;

  const roster = [...pbs].sort((a, b) => a.id.localeCompare(b.id, undefined, { numeric: true }));

  return (
    <>
      <PageHeader
        title="Overview"
        description="The closed purple-team loop: trigger a playbook, detect the broken invariant, prove the exploit, certify the fix. Every number below is a real eval run, never an estimate."
        action={
          <Link href="/loop">
            <Button>
              Open loop console <ArrowRight size={16} weight="bold" />
            </Button>
          </Link>
        }
      />

      <AsyncState loading={loading} error={error} onRetry={retry} skeletonRows={7}>
        <div className="panel overflow-hidden">
          {/* headline metrics strip */}
          <div className="grid gap-5 p-5 sm:grid-cols-3">
            <Metric value={fmt(oracleF1)} label="AD oracle F1" sub="reference detector" tone="iris" />
            <div className="sm:border-l sm:border-line sm:pl-5">
              <Metric
                value={det ? fmt(det.f1) : "—"}
                label={det ? `best detector · ${det.name}` : "best detector"}
                sub="under test"
                tone="green"
              />
            </div>
            <div className="sm:border-l sm:border-line sm:pl-5">
              <Metric
                value={rca ? fmt(rca.avg) : "—"}
                label={rca ? `RCA best Avg@5 · ${rca.name}` : "RCA best Avg@5"}
                sub="root-cause ranking"
                tone="amber"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-y border-line bg-ink-950/40 px-5 py-2.5 text-[12px] text-fg-dim">
            <span>
              {hasEval
                ? `${cases ?? 9} playbooks · ${seeds ?? 10} seeds each · + benign controls`
                : "No eval yet. Run python -m minired.eval to populate the benchmark."}
            </span>
            <Link href="/benchmark" className="text-iris-400 hover:text-iris-300">
              Full benchmark →
            </Link>
          </div>

          {/* the nine-playbook roster, read as a departures board */}
          <div className="flex items-center justify-between px-5 pb-2 pt-4">
            <h2 className="text-sm font-semibold">Playbook roster</h2>
            <span className="tnum text-[12px] text-fg-dim">{roster.length} services</span>
          </div>
          {roster.length === 0 ? (
            <p className="px-5 pb-6 text-sm text-fg-dim">No playbooks registered.</p>
          ) : (
            <ul className="pb-1">
              {roster.map((pb) => {
                const f = latest[pb.id];
                return (
                  <li key={pb.id} className="border-t border-line/70">
                    <Link
                      href="/loop"
                      className="flex items-center gap-4 px-5 py-3 transition-colors hover:bg-ink-850/60"
                    >
                      <span className="w-9 shrink-0 font-mono text-sm font-semibold text-iris-300">{pb.id}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[14px] font-medium text-fg">{pb.name}</span>
                        <span className="block truncate font-mono text-[12px] text-fg-dim">
                          {pb.targets.join(" · ") || "—"}
                        </span>
                      </span>
                      <span className="shrink-0">
                        {f ? (
                          <StatusBadge status={f.status} size="sm" />
                        ) : (
                          <span className="rounded-full border border-line-2 px-2 py-0.5 text-[11px] text-fg-dim">
                            not run
                          </span>
                        )}
                      </span>
                      <CaretRight size={15} className="shrink-0 text-fg-dim" />
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </AsyncState>
    </>
  );
}
