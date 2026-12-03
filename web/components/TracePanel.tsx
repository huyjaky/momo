"use client";

import { useEffect, useId, useState } from "react";
import { Graph, ArrowsLeftRight, WarningCircle } from "@phosphor-icons/react";
import { CopyButton } from "@/components/ui";

// Every arrow in these diagrams is a request the sandbox API gateway actually forwarded
// (backend: minired/diagram.py over sandbox_target/app/services.py spans). Nothing is drawn
// that did not happen; the panel only renders what the engine returns.

type MermaidApi = typeof import("mermaid").default;
let mermaidReady: Promise<MermaidApi> | null = null;

// Load once, on demand: mermaid is heavy and only needed after a run.
function loadMermaid(): Promise<MermaidApi> {
  mermaidReady ??= import("mermaid").then(({ default: m }) => {
    m.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      fontFamily: "var(--font-geist-sans), ui-sans-serif, system-ui, sans-serif",
      themeVariables: {
        darkMode: true,
        background: "#130f1e",
        fontSize: "13px",
        primaryColor: "#211a33",
        primaryBorderColor: "#382e52",
        primaryTextColor: "#ece9f6",
        lineColor: "#7c7496",
        textColor: "#a8a1be",
        edgeLabelBackground: "#191327",
        actorBkg: "#211a33",
        actorBorder: "#6f55d8",
        actorTextColor: "#ece9f6",
        actorLineColor: "#382e52",
        signalColor: "#a8a1be",
        signalTextColor: "#ece9f6",
        noteBkgColor: "#2b2342",
        noteBorderColor: "#563fb4",
        noteTextColor: "#cabdfb",
        labelBoxBkgColor: "#211a33",
        labelBoxBorderColor: "#382e52",
        labelTextColor: "#ece9f6",
        sequenceNumberColor: "#0d0a15",
      },
      sequence: { useMaxWidth: false, mirrorActors: false, actorMargin: 26, boxMargin: 8, messageFontSize: 12, noteFontSize: 12 },
      flowchart: { useMaxWidth: true, curve: "basis", padding: 12 },
    });
    return m;
  });
  return mermaidReady;
}

let renderSeq = 0;

function Mermaid({ code, label }: { code: string; label: string }) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [svg, setSvg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    loadMermaid()
      .then((m) => m.render(`mmd-${uid}-${++renderSeq}`, code))
      .then(({ svg }) => live && setSvg(svg))
      .catch((e) => live && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [code, uid]);

  if (error) {
    return (
      <div className="flex flex-col gap-3 p-4">
        <div className="flex items-start gap-2 text-sm text-sig-amber">
          <WarningCircle size={16} className="mt-0.5 shrink-0" />
          <span>The diagram could not be drawn ({error}). The Mermaid source below is still exact.</span>
        </div>
        <pre className="max-h-72 overflow-auto rounded-lg border border-line bg-ink-950/70 p-3 font-mono text-[12px] text-fg-muted">
          {code}
        </pre>
      </div>
    );
  }
  if (!svg) {
    return (
      <div className="flex h-56 items-center justify-center text-[13px] text-fg-dim">
        <span className="livedot">Drawing {label.toLowerCase()}…</span>
      </div>
    );
  }
  return (
    <div
      role="img"
      aria-label={label}
      className="feedin min-w-fit px-4 py-5 [&_svg]:mx-auto"
      // Rendered by mermaid with securityLevel "strict" from engine-generated source.
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}

export interface TraceHop {
  id: string;
  status: string;
  sequence: string;
}

type View = "map" | "sequence";

const DOT: Record<string, string> = {
  verified: "bg-sig-red",
  blocked: "bg-sig-green",
};

export function TracePanel({
  topology,
  sequence,
  hops = [],
  initialHop = null,
}: {
  topology: string;
  sequence: string;
  hops?: TraceHop[];
  initialHop?: string | null;
}) {
  const [view, setView] = useState<View>("map");
  const [focus, setFocus] = useState<string | null>(initialHop);
  const focused = hops.find((h) => h.id === focus);
  const code = view === "map" ? topology : (focused?.sequence ?? sequence);
  const label =
    view === "map"
      ? "Service map: which microservices the attack reached"
      : `Request sequence${focused ? ` for ${focused.id}` : " for every hop"}`;

  if (!topology && !sequence) return null;

  return (
    <section className="panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">Request trace</h2>
          <span className="text-[11px] text-fg-dim">attacker → API gateway → microservice → datastore</span>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-lg border border-line-2 p-0.5" role="tablist" aria-label="Trace view">
            {(
              [
                ["map", "Service map", Graph],
                ["sequence", "Sequence", ArrowsLeftRight],
              ] as const
            ).map(([v, name, Icon]) => (
              <button
                key={v}
                role="tab"
                aria-selected={view === v}
                onClick={() => setView(v)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors ${
                  view === v ? "bg-iris-500/15 text-iris-300" : "text-fg-dim hover:text-fg-muted"
                }`}
              >
                <Icon size={13} weight={view === v ? "fill" : "regular"} />
                {name}
              </button>
            ))}
          </div>
          <CopyButton text={code} label="Copy Mermaid" />
        </div>
      </div>

      {view === "sequence" && hops.length > 1 ? (
        <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-4 py-2.5">
          <span className="mr-1 text-[11px] uppercase tracking-wide text-fg-dim">Hop</span>
          {[{ id: null as string | null, status: "" }, ...hops].map((h) => {
            const on = focus === h.id;
            return (
              <button
                key={h.id ?? "all"}
                aria-pressed={on}
                onClick={() => setFocus(h.id)}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono text-[12px] transition-colors ${
                  on
                    ? "border-iris-500/50 bg-iris-500/12 text-iris-300"
                    : "border-line-2 text-fg-muted hover:border-iris-500/40 hover:text-fg"
                }`}
              >
                {h.id ? <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${DOT[h.status] ?? "bg-fg-dim"}`} /> : null}
                {h.id ?? "All hops"}
                {h.id ? <span className="sr-only">{h.status}</span> : null}
              </button>
            );
          })}
        </div>
      ) : null}

      <div className={`overflow-auto bg-ink-950/40 ${view === "sequence" ? "max-h-[640px]" : ""}`}>
        <Mermaid key={`${view}-${focus ?? "all"}`} code={code} label={label} />
      </div>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 border-t border-line px-4 py-2.5 text-[11.5px] text-fg-dim">
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-2.5 rounded-sm border-2 border-sig-red bg-sig-red/25" />
          breach verified by the oracle
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-2.5 rounded-sm border-2 border-sig-green bg-sig-green/25" />
          held: a control blocked it
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-2.5 rounded-sm border border-dashed border-line-2" />
          not reached
        </span>
        <span className="ml-auto">
          {view === "sequence"
            ? "crossed arrowhead = request rejected (4xx)"
            : "edge label = playbooks that reached the service"}
        </span>
      </div>
    </section>
  );
}
