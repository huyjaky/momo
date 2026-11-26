"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, ArrowClockwise, Lightning, X } from "@phosphor-icons/react";
import {
  getPlaybooks,
  getSentinelFindings,
  sentinelRun,
  sentinelRetest,
  type Playbook,
  type SentinelFinding,
} from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui";
import { StatusBadge } from "@/components/StatusBadge";
import { AsyncState } from "@/components/AsyncState";
import { CodeBlock } from "@/components/CodeBlock";
import { LiveFeed } from "@/components/LiveFeed";

function latestByPlaybook(fs: SentinelFinding[]): Record<string, SentinelFinding> {
  const out: Record<string, SentinelFinding> = {};
  for (const f of fs) {
    const cur = out[f.playbook];
    if (!cur || String(f.ts ?? "") > String(cur.ts ?? "")) out[f.playbook] = f;
  }
  return out;
}

function Banner({ msg, tone, onClose }: { msg: string; tone: "ok" | "err"; onClose: () => void }) {
  const cls =
    tone === "ok"
      ? "border-iris-500/40 bg-iris-500/10 text-iris-200"
      : "border-sig-red/40 bg-sig-red/10 text-sig-red";
  return (
    <div className={`mb-5 flex items-center justify-between gap-3 rounded-lg border px-4 py-2.5 text-sm ${cls}`}>
      <span className="min-w-0 break-words">{msg}</span>
      <button onClick={onClose} aria-label="Dismiss" className="shrink-0 opacity-70 hover:opacity-100">
        <X size={15} weight="bold" />
      </button>
    </div>
  );
}

function FindingCard({
  f,
  busy,
  onRetest,
}: {
  f: SentinelFinding;
  busy: boolean;
  onRetest: (id: string) => void;
}) {
  const method = f.exploit_trace?.method_used;
  const steps = f.exploit_trace?.steps;
  const hasEvidence = f.evidence && Object.keys(f.evidence).length > 0;
  return (
    <div className="border-t border-line px-4 py-4 first:border-t-0">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge status={f.status} />
        <code className="font-mono text-[12.5px] text-fg">{f.id}</code>
        <div className="ml-auto">
          <Button variant="subtle" busy={busy} onClick={() => onRetest(f.id)}>
            <ArrowClockwise size={14} weight={busy ? "bold" : "regular"} /> {busy ? "Retesting…" : "Retest"}
          </Button>
        </div>
      </div>

      <dl className="mt-3 grid gap-x-6 gap-y-1.5 text-[13px] sm:grid-cols-[auto_1fr]">
        <dt className="text-fg-dim">playbook</dt>
        <dd className="font-medium">{f.playbook}</dd>
        <dt className="text-fg-dim">invariant</dt>
        <dd className="font-mono text-iris-300">{f.invariant}</dd>
        <dt className="text-fg-dim">exploit</dt>
        <dd className="font-mono text-fg-muted">
          {method ?? "—"}
          {steps != null ? ` · ${steps} LLM step${steps === 1 ? "" : "s"}` : ""}
        </dd>
        {f.remediation ? (
          <>
            <dt className="text-fg-dim">remediation</dt>
            <dd className="text-fg-muted">{f.remediation}</dd>
          </>
        ) : null}
      </dl>

      {hasEvidence ? (
        <details className="mt-3">
          <summary className="cursor-pointer text-[12px] text-fg-dim hover:text-fg-muted">evidence</summary>
          <div className="mt-2">
            <CodeBlock text={JSON.stringify(f.evidence, null, 2)} />
          </div>
        </details>
      ) : null}
    </div>
  );
}

export default function LoopPage() {
  const [pbs, setPbs] = useState<Playbook[]>([]);
  const [finds, setFinds] = useState<SentinelFinding[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [runningPb, setRunningPb] = useState<string | null>(null);
  const [retesting, setRetesting] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ msg: string; tone: "ok" | "err" } | null>(null);

  // setState lives in the async callbacks, never synchronously in the effect body
  const load = useCallback(() => {
    Promise.all([getPlaybooks(), getSentinelFindings()])
      .then(([p, f]) => {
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

  const trigger = async (pb: string) => {
    setRunningPb(pb);
    setBanner(null);
    try {
      const f = await sentinelRun(pb);
      const fresh = await getSentinelFindings();
      setFinds(fresh);
      setBanner({ msg: `${pb} raised ${f.id} · status ${f.status}.`, tone: "ok" });
    } catch (e) {
      setBanner({ msg: `Trigger ${pb} failed: ${e instanceof Error ? e.message : String(e)}`, tone: "err" });
    } finally {
      setRunningPb(null);
    }
  };

  const retest = async (id: string) => {
    setRetesting(id);
    setBanner(null);
    try {
      const r = await sentinelRetest(id);
      setFinds((prev) => prev.map((x) => (x.id === id ? r.finding : x)));
      setBanner({ msg: `${id} retested · status ${r.status}.`, tone: "ok" });
    } catch (e) {
      setBanner({ msg: `Retest ${id} failed: ${e instanceof Error ? e.message : String(e)}`, tone: "err" });
    } finally {
      setRetesting(null);
    }
  };

  const latest = latestByPlaybook(finds);
  const roster = [...pbs].sort((a, b) => a.id.localeCompare(b.id, undefined, { numeric: true }));
  const ordered = [...finds].sort((a, b) => String(b.ts ?? "").localeCompare(String(a.ts ?? "")));

  return (
    <>
      <PageHeader
        title="Loop console"
        description="Trigger a playbook, watch the target's live feed, and read the raised finding. The retest verdict is the deterministic playbook plus oracle on the current code, never the LLM."
      />
      {banner ? <Banner msg={banner.msg} tone={banner.tone} onClose={() => setBanner(null)} /> : null}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex min-w-0 flex-col gap-6">
          {/* playbook trigger cards */}
          <section className="panel overflow-hidden">
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <h2 className="text-sm font-semibold">Playbooks</h2>
              <span className="tnum text-[12px] text-fg-dim">{roster.length}</span>
            </div>
            <AsyncState loading={loading} error={error} onRetry={retry} skeletonRows={5}>
              <div className="grid gap-px bg-line sm:grid-cols-2">
                {roster.map((pb) => {
                  const f = latest[pb.id];
                  const busy = runningPb === pb.id;
                  return (
                    <div key={pb.id} className="flex flex-col gap-3 bg-ink-900 p-4">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-sm font-semibold text-iris-300">{pb.id}</span>
                            <span className="truncate text-[14px] font-medium">{pb.name}</span>
                          </div>
                          <div className="mt-0.5 truncate font-mono text-[12px] text-fg-dim">
                            {pb.targets.join(" · ") || "—"}
                          </div>
                        </div>
                        {f ? <StatusBadge status={f.status} size="sm" /> : null}
                      </div>
                      <Button variant="primary" busy={busy} onClick={() => trigger(pb.id)} className="w-full">
                        {busy ? <Lightning size={15} weight="fill" /> : <Play size={15} weight="fill" />}
                        {busy ? "Running…" : "Trigger"}
                      </Button>
                    </div>
                  );
                })}
              </div>
            </AsyncState>
          </section>

          {/* findings */}
          <section className="panel overflow-hidden">
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <h2 className="text-sm font-semibold">Findings</h2>
              <span className="tnum text-[12px] text-fg-dim">{ordered.length}</span>
            </div>
            <AsyncState
              loading={loading}
              error={error}
              empty={!loading && ordered.length === 0}
              onRetry={retry}
              emptyLabel="No findings yet. Trigger a playbook above."
              skeletonRows={3}
            >
              <div>
                {ordered.map((f) => (
                  <FindingCard key={f.id} f={f} busy={retesting === f.id} onRetest={retest} />
                ))}
              </div>
            </AsyncState>
          </section>
        </div>

        <div className="xl:sticky xl:top-6 xl:h-[calc(100vh-3rem)]">
          <LiveFeed />
        </div>
      </div>
    </>
  );
}
