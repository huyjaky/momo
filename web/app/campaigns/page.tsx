"use client";

import { useCallback, useEffect, useState } from "react";
import { Play, Lightning } from "@phosphor-icons/react";
import {
  getCampaigns,
  runCampaign,
  type Campaign,
  type CampaignState,
  type Finding,
} from "@/lib/api";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui";
import { VerdictBadge, SeverityTag } from "@/components/StatusBadge";
import { AsyncState } from "@/components/AsyncState";
import { CodeBlock } from "@/components/CodeBlock";
import { ImpactTotals, AffectedEntities, hasMoney } from "@/components/Impact";
import { TracePanel } from "@/components/TracePanel";
import { FailureCascade } from "@/components/FailureCascade";

function FindingView({ f }: { f: Finding }) {
  const poc = (f.poc_curl ?? []).join("\n");
  const hasEvidence = f.evidence && Object.keys(f.evidence).length > 0;
  return (
    <div className="border-t border-line px-4 py-4 first:border-t-0">
      <div className="flex flex-wrap items-center gap-2.5">
        <VerdictBadge verdict={f.verdict} />
        <SeverityTag severity={f.severity} />
        {f.cwe ? (
          <span className="rounded-full border border-line-2 px-2 py-0.5 font-mono text-[11px] text-fg-dim">
            {f.cwe}
          </span>
        ) : null}
      </div>
      <h3 className="mt-2.5 text-[15px] font-medium">{f.title}</h3>
      {f.invariant_violated ? (
        <div className="mt-1 text-[13px] text-fg-muted">
          invariant <span className="font-mono text-iris-300">{f.invariant_violated}</span>
        </div>
      ) : null}

      {f.financial_impact &&
      (hasMoney(f.financial_impact.totals_vnd) || f.financial_impact.items.length > 0) ? (
        <div className="mt-3.5 rounded-lg border border-line bg-ink-900/40 p-3.5">
          <div className="mb-2.5 text-[12px] uppercase tracking-wide text-fg-dim">
            Observed financial impact
          </div>
          <ImpactTotals
            totals={f.financial_impact.totals_vnd}
            dataExposures={f.financial_impact.items.filter((i) => i.kind === "data_exposure").length}
            compact
          />
          <div className="mt-3">
            <AffectedEntities affected={f.financial_impact.affected} />
          </div>
        </div>
      ) : null}

      {poc ? (
        <div className="mt-3">
          <CodeBlock text={poc} title="PoC · cURL" />
        </div>
      ) : null}

      {f.remediation ? (
        <p className="mt-3 text-[13px] text-fg-muted">
          <span className="text-fg-dim">remediation: </span>
          {f.remediation}
        </p>
      ) : null}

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

export default function CampaignsPage() {
  const [camps, setCamps] = useState<Campaign[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [runningFile, setRunningFile] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [result, setResult] = useState<CampaignState | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

  // setState lives in the async callbacks, never synchronously in the effect body
  const load = useCallback(() => {
    getCampaigns()
      .then((c) => {
        setCamps(c);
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

  const run = async (file: string) => {
    setRunningFile(file);
    setSelected(file);
    setResult(null);
    setRunError(null);
    try {
      const state = await runCampaign(file);
      setResult(state);
    } catch (e) {
      setRunError(e instanceof Error ? e.message : String(e));
    } finally {
      setRunningFile(null);
    }
  };

  return (
    <>
      <PageHeader
        title="Campaigns"
        description="Run a red-team campaign through the real engine. Each result is a deterministic proof-of-concept against a named invariant, never an LLM guess."
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,400px)_minmax(0,1fr)]">
        {/* campaign roster */}
        <section className="panel h-fit overflow-hidden">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <h2 className="text-sm font-semibold">Campaigns</h2>
            <span className="tnum text-[12px] text-fg-dim">{camps.length}</span>
          </div>
          <AsyncState
            loading={loading}
            error={error}
            empty={!loading && camps.length === 0}
            onRetry={retry}
            emptyLabel="No campaigns found."
            skeletonRows={4}
          >
            <ul>
              {camps.map((c) => {
                const busy = runningFile === c.file;
                const active = selected === c.file;
                return (
                  <li
                    key={c.file}
                    className={`flex items-center gap-3 border-t border-line/70 px-4 py-3 first:border-t-0 ${
                      active ? "bg-iris-500/8" : ""
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-[14px] font-medium">{c.name}</span>
                        {c.playbook ? (
                          <span className="shrink-0 rounded-full border border-iris-500/35 px-1.5 py-0.5 font-mono text-[10.5px] text-iris-300">
                            {c.playbook}
                          </span>
                        ) : null}
                      </div>
                      <div className="truncate font-mono text-[11.5px] text-fg-dim">{c.file}</div>
                    </div>
                    <Button variant={active ? "primary" : "subtle"} busy={busy} onClick={() => run(c.file)}>
                      {busy ? <Lightning size={14} weight="fill" /> : <Play size={14} weight="fill" />}
                      {busy ? "Running…" : "Run"}
                    </Button>
                  </li>
                );
              })}
            </ul>
          </AsyncState>
        </section>

        {/* result */}
        <section className="panel overflow-hidden">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <h2 className="text-sm font-semibold">Result</h2>
            {result ? (
              <span className="tnum text-[12px] text-fg-dim">
                {result.status} · {result.steps} hops · {result.findings.length} finding
                {result.findings.length === 1 ? "" : "s"}
              </span>
            ) : null}
          </div>

          {runError ? (
            <div className="m-4 rounded-lg border border-sig-red/35 bg-sig-red/8 px-4 py-3 text-sm text-sig-red">
              {runError}
            </div>
          ) : runningFile ? (
            <div className="flex items-center gap-3 px-4 py-10 text-sm text-fg-muted">
              <Lightning size={18} weight="fill" className="text-iris-400 livedot" />
              Running {runningFile} through the engine…
            </div>
          ) : !result ? (
            <p className="px-4 py-10 text-center text-sm text-fg-dim">
              Pick a campaign and press Run to produce its confirmed finding.
            </p>
          ) : result.findings.length === 0 ? (
            <p className="px-4 py-10 text-center text-sm text-fg-dim">
              Campaign completed with status {result.status} and no findings.
            </p>
          ) : (
            <div>
              {result.findings.map((f) => (
                <FindingView key={f.id} f={f} />
              ))}
            </div>
          )}
        </section>
      </div>

      {result && !runningFile && result.cascade?.length ? (
        <div className="mt-6 feedin">
          <FailureCascade key={selected ?? "cascade"} steps={result.cascade} services={result.services ?? []} />
        </div>
      ) : null}

      {result && !runningFile && (result.topology_mermaid || result.sequence_mermaid) ? (
        <div className="mt-6 feedin">
          <TracePanel
            key={selected ?? "trace"}
            topology={result.topology_mermaid ?? ""}
            sequence={result.sequence_mermaid ?? ""}
          />
        </div>
      ) : null}
    </>
  );
}
