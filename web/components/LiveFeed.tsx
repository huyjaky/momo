"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Broadcast } from "@phosphor-icons/react";
import { sentinelEventsUrl, type SentinelEvent } from "@/lib/api";

type Row = SentinelEvent & { _id: number };

const METHOD_TONE: Record<string, string> = {
  POST: "text-sig-amber",
  PUT: "text-sig-amber",
  PATCH: "text-sig-amber",
  DELETE: "text-sig-red",
  GET: "text-fg-dim",
};

function hash(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return Math.abs(h);
}

function clock(ts?: string): string {
  const d = ts ? new Date(ts) : new Date();
  return isNaN(d.getTime()) ? "--:--:--" : d.toLocaleTimeString(undefined, { hour12: false });
}

// pulsar-style activity strip: one hairline per recent event, newest at the
// right, height keyed to the surface, opacity to recency. Redraws from live data.
function Pulse({ rows }: { rows: Row[] }) {
  const ticks = useMemo(() => rows.slice(0, 56), [rows]);
  return (
    <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="h-12 w-full" aria-hidden>
      <line x1="0" y1="39.5" x2="100" y2="39.5" stroke="var(--color-line-2)" strokeWidth="0.3" />
      {ticks.map((e, i) => {
        const x = 99 - i * (99 / 56);
        const h = 7 + (hash(e.kind) % 24);
        const op = Math.max(0.12, 1 - i / 56);
        const stroke = e.method === "DELETE" ? "var(--color-sig-red)" : "var(--color-iris-500)";
        return (
          <line
            key={e._id}
            x1={x}
            y1={39.5}
            x2={x}
            y2={39.5 - h}
            stroke={stroke}
            strokeWidth="0.9"
            strokeOpacity={op}
          />
        );
      })}
    </svg>
  );
}

export function LiveFeed() {
  const [rows, setRows] = useState<Row[]>([]);
  const [state, setState] = useState<"connecting" | "live" | "reconnecting">("connecting");
  const idRef = useRef(0);

  useEffect(() => {
    const es = new EventSource(sentinelEventsUrl());
    es.onopen = () => setState("live");
    es.onerror = () => setState("reconnecting");
    es.onmessage = (m) => {
      try {
        const e = JSON.parse(m.data) as SentinelEvent;
        setRows((prev) => [{ ...e, _id: idRef.current++ }, ...prev].slice(0, 60));
      } catch {
        /* ignore malformed frame */
      }
    };
    return () => es.close();
  }, []);

  const live = state === "live";
  const stateTone = live ? "text-sig-green" : state === "reconnecting" ? "text-sig-amber" : "text-fg-dim";

  return (
    <div className="panel flex h-full flex-col">
      <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
        <div className="flex items-center gap-2">
          <Broadcast size={16} className={stateTone} weight="bold" />
          <h2 className="text-sm font-semibold">Live anomaly feed</h2>
        </div>
        <div className="flex items-center gap-1.5 text-[12px]">
          <span
            className={`h-2 w-2 rounded-full ${live ? "bg-sig-green livedot" : state === "reconnecting" ? "bg-sig-amber" : "bg-sig-slate"}`}
            aria-hidden
          />
          <span className={stateTone}>{state}</span>
        </div>
      </div>

      <div className="px-4 pt-3">
        <Pulse rows={rows} />
      </div>

      <div className="min-h-0 flex-1 overflow-auto px-2 pb-2">
        {rows.length === 0 ? (
          <p className="px-2 py-6 text-center text-[13px] text-fg-dim">
            {live ? "Idle. Trigger a playbook to drive the target." : "Waiting for the event stream…"}
          </p>
        ) : (
          <ul className="flex flex-col">
            {rows.map((e) => (
              <li
                key={e._id}
                className="feedin flex items-center gap-2.5 border-b border-line/60 px-2 py-1.5 font-mono text-[12px] last:border-0"
              >
                <span className="shrink-0 text-fg-dim tnum">{clock(e.ts)}</span>
                <span className={`w-14 shrink-0 font-semibold ${METHOD_TONE[e.method] ?? "text-fg-muted"}`}>
                  {e.method}
                </span>
                <span className="min-w-0 flex-1 truncate text-fg">{e.path}</span>
                <span className="shrink-0 rounded border border-line-2 px-1.5 py-0.5 text-[10.5px] text-fg-dim">
                  {e.kind}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
