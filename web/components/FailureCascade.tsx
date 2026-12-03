"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  ArrowCounterClockwise,
  CurrencyCircleDollar,
  Database,
  Lightning,
  Pause,
  Play,
  ShareNetwork,
  ShieldCheck,
  ShieldWarning,
  SkipBack,
  SkipForward,
} from "@phosphor-icons/react";
import { fmtVnd, IMPACT_LABEL, type CascadeStep, type ImpactKind, type ServiceNode, type TraceSpan } from "@/lib/api";

// Plays back what ONE injected fault did, stage by stage: where it entered, which services
// and datastores the gateway actually forwarded it to, which business rule the oracle saw
// break, the damage, and what it handed over to open the next service. All data comes from
// the run (backend: minired/cascade.py). "Compromised" = a business invariant broke through
// that service; the processes kept running, so this is an integrity collapse, not an outage.

const PHASES = 5; // inject · hit · break · damage · spread
const TICK_MS = 720;

// Board layout: one row per business domain, so the spread reads as crossing domains.
const ORDER = [
  "miniapp-registry-svc", "memory-svc", "assistant-svc",
  "checkout-svc", "wallet-svc", "settlement-svc",
  "kyc-svc", "promo-svc", "holds-svc",
];
const ROW_LABEL = ["mini-app + AI", "money movement", "identity · growth · holds"];
const COL_X = [250, 418, 586];
const ROW_GAP = 132;
const TOP = 40;
const NW = 150;
const NH = 48;
const GW_X = 112;

const REALIZED: ImpactKind[] = ["unauthorized_transfer", "financial_loss"];
// What happened to the service's datastore, by the rule that broke (default: tampered).
const STORE_EFFECT: Record<string, string> = {
  "INV-TENANT-ISOLATION": "leaked",
  "INV-NO-UNBOUNDED-HOLD": "funds frozen",
  "INV-KYC-LIMIT": "limits raised",
  "INV-TOOL-INTENT": "rogue call",
};

interface NodeView {
  svc: ServiceNode;
  x: number;
  y: number;
  state: "idle" | "held" | "compromised";
  active: boolean;
  rules: string[];
  effect: string;
}

const servicesOf = (s: CascadeStep) => [...new Set(s.spans.map((p) => p.service))];

function collapseSpans(spans: TraceSpan[]) {
  const out: { span: TraceSpan; n: number }[] = [];
  for (const s of spans) {
    const last = out[out.length - 1];
    if (last && last.span.method === s.method && last.span.path === s.path && last.span.status === s.status) last.n++;
    else out.push({ span: s, n: 1 });
  }
  return out;
}

export function FailureCascade({ steps, services }: { steps: CascadeStep[]; services: ServiceNode[] }) {
  const n = steps.length;
  const end = n * PHASES;
  // Mounted only after a run (client-side), so reading matchMedia here is safe.
  // Reduced motion: no autoplay, open on the final state.
  const [still] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const [pos, setPos] = useState(still ? end : 1); // phases revealed so far
  const [wantPlay, setPlaying] = useState(!still);
  const [focus, setFocus] = useState<number | null>(null);
  const finished = pos >= end;
  const playing = wantPlay && !finished;

  useEffect(() => {
    if (!playing) return;
    const t = setTimeout(() => setPos((p) => p + 1), TICK_MS);
    return () => clearTimeout(t);
  }, [playing, pos]);
  const idx = Math.min(n - 1, Math.max(0, Math.floor((pos - 1) / PHASES)));
  const cur = focus ?? idx;

  const ordered = useMemo(() => {
    const rank = (s: ServiceNode) => ORDER.indexOf(s.name) + 1 || 99;
    return [...services].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
  }, [services]);
  const rows = Math.max(1, Math.ceil(ordered.length / 3));
  const height = TOP + (rows - 1) * ROW_GAP + NH + 52;
  const midY = height / 2 - 12;

  const view = useMemo(() => {
    const shown = (k: number) => Math.min(PHASES - 1, Math.max(-1, pos - k * PHASES - 1)); // -1 = not started
    const nodes = new Map<string, NodeView>();
    ordered.forEach((svc, i) => {
      nodes.set(svc.name, {
        svc, x: COL_X[i % 3], y: TOP + Math.floor(i / 3) * ROW_GAP,
        state: "idle", active: false, rules: [], effect: "",
      });
    });
    const damage = { observed: 0, conditional: 0, locked: 0, potential: 0 };
    steps.forEach((s, k) => {
      const p = shown(k);
      for (const name of servicesOf(s)) {
        const node = nodes.get(name);
        if (!node) continue;
        if (k === idx && !finished && p >= 1) node.active = true;
        if (p < 2) continue;
        if (s.status === "verified") {
          node.state = "compromised";
          node.rules.push(...s.broken.map((b) => b.id));
          if (p >= 3) node.effect = STORE_EFFECT[s.broken[0]?.id ?? ""] ?? "tampered";
        } else if (node.state === "idle") node.state = "held";
      }
      if (p < 3) return;
      for (const it of s.impact) {
        if (REALIZED.includes(it.kind)) damage[s.evidence === "locally_verified" ? "conditional" : "observed"] += it.amount_vnd;
        else if (it.kind === "locked_funds") damage.locked += it.amount_vnd;
        else if (it.kind === "potential_exposure") damage.potential += it.amount_vnd;
      }
    });
    const all = [...nodes.values()];
    return {
      shown, nodes, damage,
      compromised: all.filter((v) => v.state === "compromised").length,
      rules: new Set(all.flatMap((v) => v.rules)).size,
    };
  }, [ordered, steps, pos, idx, finished]);

  const jump = (k: number) => {
    setPlaying(false);
    setFocus(k);
    setPos((k + 1) * PHASES);
  };
  const toggle = () => {
    setFocus(null);
    if (finished) {
      setPos(1);
      setPlaying(true);
    } else setPlaying((p) => !p);
  };

  if (n === 0) return null;
  const { shown, nodes, damage, compromised, rules } = view;
  const detail = focus ?? (finished ? null : idx);
  const center = (name?: string) => {
    const v = name ? nodes.get(name) : undefined;
    return v ? { x: v.x + NW / 2, y: v.y } : null;
  };

  return (
    <section className="panel overflow-hidden" aria-label="Failure cascade">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <h2 className="text-sm font-semibold">Failure cascade</h2>
          <span className="text-[11px] text-fg-dim">what the injected fault does to the system, stage by stage</span>
        </div>
        <div className="flex items-center gap-1.5">
          <span className="tnum mr-2 text-[12px] text-fg-dim">
            stage {cur + 1}/{n}
          </span>
          <IconBtn label="Previous stage" onClick={() => jump(Math.max(0, cur - 1))}>
            <SkipBack size={14} weight="fill" />
          </IconBtn>
          <IconBtn label={finished ? "Replay" : playing ? "Pause" : "Play"} onClick={toggle} primary>
            {finished ? (
              <ArrowCounterClockwise size={14} weight="bold" />
            ) : playing ? (
              <Pause size={14} weight="fill" />
            ) : (
              <Play size={14} weight="fill" />
            )}
          </IconBtn>
          <IconBtn label="Next stage" onClick={() => jump(Math.min(n - 1, focus === null && !finished ? idx : cur + 1))}>
            <SkipForward size={14} weight="fill" />
          </IconBtn>
        </div>
      </div>

      <div className="grid xl:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]">
        {/* the system board */}
        <div className="border-b border-line bg-ink-950/40 xl:border-b-0 xl:border-r">
          <svg
            viewBox={`0 0 750 ${height}`}
            className="block h-auto w-full"
            role="img"
            aria-label={`System board: ${compromised} of ${ordered.length} services compromised so far`}
          >
            <defs>
              <marker id="fc-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0,0 L8,4 L0,8 z" fill="var(--color-sig-amber)" />
              </marker>
            </defs>

            {ROW_LABEL.slice(0, rows).map((l, r) => (
              <text key={l} x={COL_X[0]} y={TOP + r * ROW_GAP - 12} fontSize="9.5" letterSpacing="1.2" className="fill-fg-dim">
                {l.toUpperCase()}
              </text>
            ))}

            {/* attacker -> gateway */}
            <line
              x1={52} y1={midY} x2={GW_X} y2={midY}
              stroke={finished ? "var(--color-line-2)" : "var(--color-sig-red)"}
              strokeWidth={1.6}
              className={finished || !playing ? "" : "flow"}
            />
            <circle cx={34} cy={midY} r={17} fill="var(--color-ink-800)" stroke="var(--color-sig-red)" strokeWidth={1.5} />
            <text x={34} y={midY + 4} textAnchor="middle" fontSize="10" fontWeight={600} className="fill-sig-red">
              ATK
            </text>
            <text x={34} y={midY + 34} textAnchor="middle" fontSize="9.5" className="fill-fg-dim">
              attacker
            </text>

            <rect x={GW_X} y={22} width={34} height={height - 52} rx={8} fill="var(--color-ink-850)" stroke="var(--color-line-2)" />
            <text
              x={GW_X + 17} y={midY} textAnchor="middle" fontSize="10" letterSpacing="2"
              className="fill-fg-muted" transform={`rotate(-90 ${GW_X + 17} ${midY})`}
            >
              API GATEWAY
            </text>

            {/* gateway -> service: earlier hits stay faint, the current one travels */}
            {steps.map((s, k) => {
              const p = shown(k);
              if (p < 1) return null;
              const current = k === idx && !finished;
              const color =
                s.status !== "verified"
                  ? "var(--color-sig-green)"
                  : p >= 2 ? "var(--color-sig-red)" : "var(--color-iris-400)";
              return servicesOf(s).map((name) => {
                const v = nodes.get(name);
                if (!v) return null;
                const y = v.y + NH / 2;
                return (
                  <path
                    key={`${s.playbook}-${name}`}
                    d={`M${GW_X + 34},${midY} C${GW_X + 80},${midY} ${v.x - 60},${y} ${v.x},${y}`}
                    fill="none"
                    stroke={color}
                    strokeWidth={current ? 2 : 1.1}
                    strokeOpacity={current ? 1 : 0.35}
                    className={current && playing ? "flow" : ""}
                  />
                );
              });
            })}

            {/* propagation: what an earlier stage handed over opens this service */}
            {steps.map((s, k) => {
              if (shown(k) < 0) return null;
              const to = center(servicesOf(s)[0]);
              const current = k === idx && !finished;
              return s.enabled_by.map((src) => {
                const origin = steps.find((t) => t.playbook === src);
                const from = center(origin ? servicesOf(origin)[0] : undefined);
                if (!from || !to || (from.x === to.x && from.y === to.y)) return null;
                const sameRow = from.y === to.y;
                const cx = (from.x + to.x) / 2 + (sameRow ? 0 : 46);
                const cy = (from.y + to.y) / 2 - (sameRow ? 46 : 14);
                return (
                  <g key={`${src}-${s.playbook}`} opacity={current ? 1 : 0.5}>
                    <path
                      d={`M${from.x},${from.y} Q${cx},${cy} ${to.x},${to.y - 2}`}
                      fill="none"
                      stroke="var(--color-sig-amber)"
                      strokeWidth={current ? 1.8 : 1.1}
                      strokeDasharray="4 4"
                      markerEnd="url(#fc-arrow)"
                      className={current && playing ? "flow" : ""}
                    />
                    {current ? (
                      <text x={cx} y={cy - 4} textAnchor="middle" fontSize="10" className="fill-sig-amber">
                        via {src}
                      </text>
                    ) : null}
                  </g>
                );
              });
            })}

            {/* services + their datastores */}
            {[...nodes.values()].map((v) => {
              const tone =
                v.state === "compromised"
                  ? { stroke: "var(--color-sig-red)", fill: "color-mix(in oklab, var(--color-sig-red) 16%, var(--color-ink-900))", text: "fill-sig-red" }
                  : v.state === "held"
                    ? { stroke: "var(--color-sig-green)", fill: "color-mix(in oklab, var(--color-sig-green) 10%, var(--color-ink-900))", text: "fill-sig-green" }
                    : { stroke: v.active ? "var(--color-iris-400)" : "var(--color-line-2)", fill: "var(--color-ink-850)", text: v.active ? "fill-iris-300" : "fill-fg-dim" };
              const status =
                v.state === "compromised"
                  ? `${[...new Set(v.rules)].join(" + ").replace(/INV-/g, "")} broken`
                  : v.state === "held" ? "held by a control" : v.active ? "under attack" : "healthy";
              return (
                <g key={v.svc.name}>
                  <title>{`${v.svc.name}: ${status}`}</title>
                  <rect
                    x={v.x} y={v.y} width={NW} height={NH} rx={8}
                    fill={tone.fill} stroke={tone.stroke} strokeWidth={v.active || v.state !== "idle" ? 1.8 : 1}
                    className={v.active ? "hit" : ""}
                  />
                  <text x={v.x + 10} y={v.y + 19} fontSize="11" fontFamily="var(--font-mono)" className={v.state === "idle" && !v.active ? "fill-fg-muted" : "fill-fg"}>
                    {v.svc.name}
                  </text>
                  <text x={v.x + 10} y={v.y + 36} fontSize="9.5" className={tone.text}>
                    {status.length > 26 ? status.slice(0, 25) + "…" : status}
                  </text>
                  <rect
                    x={v.x + 14} y={v.y + NH + 8} width={NW - 28} height={22} rx={11}
                    fill="var(--color-ink-900)"
                    stroke={v.effect ? "var(--color-sig-red)" : "var(--color-line)"}
                    strokeDasharray={v.effect ? undefined : "3 3"}
                  />
                  <text x={v.x + NW / 2} y={v.y + NH + 23} textAnchor="middle" fontSize="9.5" className={v.effect ? "fill-sig-red" : "fill-fg-dim"}>
                    {v.svc.store}
                    {v.effect ? ` · ${v.effect}` : ""}
                  </text>
                </g>
              );
            })}
          </svg>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line px-4 py-2.5 text-[11px] text-fg-dim">
            <Legend swatch="border-iris-400" label="request in flight" />
            <Legend swatch="border-sig-red bg-sig-red/25" label="compromised: a business rule broke here" />
            <Legend swatch="border-sig-green bg-sig-green/20" label="held by a control" />
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden className="w-4 border-t-2 border-dashed border-sig-amber" />
              stolen capability opens the next service
            </span>
          </div>
        </div>

        {/* stage narrative, or the collapse summary once it has played out */}
        <div className="min-h-[360px] p-5" aria-live="polite">
          {detail === null ? (
            <Summary steps={steps} compromised={compromised} total={ordered.length} rules={rules} locked={damage.locked} onJump={jump} />
          ) : (
            <Stage
              step={steps[detail]}
              phase={focus !== null ? PHASES - 1 : shown(detail)}
              onJump={(pb) => jump(Math.max(0, steps.findIndex((s) => s.playbook === pb)))}
            />
          )}
        </div>
      </div>

      {/* running damage: each kind on its own, never summed */}
      <div className="grid grid-cols-2 border-t border-line sm:grid-cols-3 lg:grid-cols-6 lg:divide-x lg:divide-line">
        <Meter label="services compromised" value={`${compromised}/${ordered.length}`} tone="text-sig-red" />
        <Meter label="business rules broken" value={String(rules)} tone="text-sig-red" />
        <Meter label="money moved · observed" value={fmtVnd(damage.observed)} tone="text-sig-amber" />
        <Meter label="money moved · conditional" value={fmtVnd(damage.conditional)} tone="text-fg-muted" hint="only if the modeled propagation edge holds" />
        <Meter label="customer funds frozen" value={fmtVnd(damage.locked)} tone="text-sig-orange" />
        <Meter label="limit / transfer exposure" value={fmtVnd(damage.potential)} tone="text-fg-muted" />
      </div>

      {/* stage scrubber */}
      <div className="flex flex-wrap items-center gap-1 border-t border-line px-4 py-3">
        {steps.map((s, k) => {
          const p = shown(k);
          const on = k === cur && (!finished || focus !== null);
          const tone =
            p < 0
              ? "border-line-2 text-fg-dim"
              : s.status !== "verified"
                ? "border-sig-green/50 bg-sig-green/10 text-sig-green"
                : p >= 2 ? "border-sig-red/50 bg-sig-red/10 text-sig-red" : "border-iris-500/50 text-iris-300";
          return (
            <span key={s.playbook} className="inline-flex items-center gap-1">
              {k > 0 ? <span aria-hidden className="h-px w-3 bg-line-2" /> : null}
              <button
                onClick={() => jump(k)}
                aria-current={on ? "step" : undefined}
                title={s.name}
                className={`rounded-md border px-2 py-1 font-mono text-[12px] transition-colors ${tone} ${on ? "ring-2 ring-iris-500/50" : ""}`}
              >
                {s.playbook}
              </button>
            </span>
          );
        })}
      </div>
    </section>
  );
}

function Stage({ step, phase, onJump }: { step: CascadeStep; phase: number; onJump: (pb: string) => void }) {
  const verified = step.status === "verified";
  const byKind = new Map<ImpactKind, { sum: number; n: number; detail: string }>();
  for (const it of step.impact) {
    const e = byKind.get(it.kind) ?? { sum: 0, n: 0, detail: it.detail };
    e.sum += it.amount_vnd;
    e.n += 1;
    byKind.set(it.kind, e);
  }
  return (
    <ol key={step.playbook} className="flex flex-col gap-4">
      <Row show={phase >= 0} icon={<Lightning size={15} weight="fill" />} tone="text-iris-300" title={`Stage ${step.order} · fault injected`}>
        <div className="text-[15px] font-semibold text-fg">
          <span className="mr-2 font-mono text-iris-300">{step.playbook}</span>
          {step.name}
        </div>
        <p className="mt-1 text-[13px] leading-relaxed text-fg-muted">{step.claim}</p>
        <p className="mt-1.5 text-[12px] text-fg-dim">
          enters at <span className="font-mono text-fg-muted">{step.entry || "—"}</span>
          {step.enabled_by.length > 0 ? (
            <>
              {" "}· reachable only with what <span className="font-mono text-sig-amber">{step.enabled_by.join(", ")}</span> handed over
            </>
          ) : (
            " · reachable from the attacker's own access"
          )}
        </p>
      </Row>

      <Row show={phase >= 1} icon={<Database size={15} weight="fill" />} tone="text-fg-muted" title="Requests the gateway forwarded">
        <ul className="flex flex-col gap-1 font-mono text-[11.5px]">
          {collapseSpans(step.spans).map(({ span, n }, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-x-2">
              <span className="text-fg">
                {span.method} {span.path}
              </span>
              <span className="text-fg-dim">
                → {span.service} · {span.store}
              </span>
              <span className={span.status < 400 ? "text-sig-amber" : "text-sig-green"}>{span.status}</span>
              {n > 1 ? <span className="rounded bg-sig-red/15 px-1 text-sig-red">×{n}</span> : null}
            </li>
          ))}
          {step.spans.length === 0 ? <li className="text-fg-dim">no gateway spans recorded</li> : null}
        </ul>
      </Row>

      <Row
        show={phase >= 2}
        icon={verified ? <ShieldWarning size={15} weight="fill" /> : <ShieldCheck size={15} weight="fill" />}
        tone={verified ? "text-sig-red" : "text-sig-green"}
        title={verified ? "Business rule broken (oracle verdict)" : "Held: no rule broke, a control stopped it"}
      >
        {step.broken.map((b) => (
          <div key={b.id} className="text-[13px]">
            <span className="font-mono text-sig-red">{b.id}</span>
            {b.severity ? <span className="ml-2 text-[10.5px] uppercase tracking-wide text-fg-dim">{b.severity}</span> : null}
            <p className="text-fg-muted">{b.description}</p>
          </div>
        ))}
        {verified && step.cause ? <p className="mt-1 text-[12px] text-fg-dim">Root cause: {step.cause}</p> : null}
      </Row>

      <Row show={phase >= 3} icon={<CurrencyCircleDollar size={15} weight="fill" />} tone="text-sig-amber" title="Damage">
        {byKind.size === 0 ? (
          <p className="text-[13px] text-fg-dim">No money or data moved.</p>
        ) : (
          <ul className="flex flex-col gap-1.5 text-[13px]">
            {[...byKind].map(([kind, e]) => (
              <li key={kind}>
                <span className="text-fg">{IMPACT_LABEL[kind] ?? kind}</span>
                {e.sum ? <span className="tnum ml-2 font-semibold text-sig-amber">{fmtVnd(e.sum)}</span> : null}
                {e.n > 1 ? <span className="ml-1 text-fg-dim">over {e.n} assets</span> : null}
                {e.detail ? <p className="text-[12px] text-fg-dim">{e.detail}</p> : null}
              </li>
            ))}
          </ul>
        )}
        {step.evidence === "locally_verified" ? (
          <p className="mt-1.5 text-[11.5px] text-fg-dim">Conditional: this stage was reached through a modeled edge.</p>
        ) : null}
      </Row>

      <Row show={phase >= 4} icon={<ShareNetwork size={15} weight="fill" />} tone="text-sig-amber" title="Spreads to">
        {step.granted.length === 0 ? (
          <p className="text-[13px] text-fg-dim">Dead end: the attacker cashes out here.</p>
        ) : (
          <div className="flex flex-col gap-2 text-[12.5px]">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-fg-dim">hands over</span>
              {step.granted.map((g) => (
                <span key={g} className="rounded border border-sig-amber/40 bg-sig-amber/10 px-1.5 py-0.5 font-mono text-[11px] text-sig-amber">
                  {g}
                </span>
              ))}
            </div>
            {step.unlocks.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-fg-dim">which opens</span>
                {step.unlocks.map((u) => (
                  <button
                    key={u}
                    onClick={() => onJump(u)}
                    className="rounded border border-line-2 px-1.5 py-0.5 font-mono text-[11px] text-fg hover:border-iris-500/50 hover:text-iris-300"
                  >
                    {u}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        )}
      </Row>
    </ol>
  );
}

function Summary({
  steps, compromised, total, rules, locked, onJump,
}: {
  steps: CascadeStep[];
  compromised: number;
  total: number;
  rules: number;
  locked: number;
  onJump: (k: number) => void;
}) {
  const pivot = [...steps].sort((a, b) => b.unlocks.length - a.unlocks.length)[0];
  const entries = steps.filter((s) => s.enabled_by.length === 0).length;
  const headline =
    compromised * 2 >= total ? "Integrity collapse" : compromised > 0 ? "Localized breach" : "Contained";
  return (
    <div className="feedin flex h-full flex-col gap-4">
      <div>
        <div className={`text-[26px] font-semibold leading-tight tracking-tight ${compromised ? "text-sig-red" : "text-sig-green"}`}>
          {headline}
        </div>
        <p className="mt-1 text-[13px] text-fg-muted">
          {compromised} of {total} services compromised and {rules} business rule{rules === 1 ? "" : "s"} broken, starting
          from {entries} entry point{entries === 1 ? "" : "s"}.
        </p>
      </div>
      {pivot && pivot.unlocks.length > 0 ? (
        <p className="text-[13px] text-fg-muted">
          The pivot was{" "}
          <button
            onClick={() => onJump(steps.indexOf(pivot))}
            className="font-mono text-iris-300 underline decoration-iris-500/40 underline-offset-2"
          >
            {pivot.playbook}
          </button>{" "}
          ({pivot.name}): what it handed over opened {pivot.unlocks.length} more service
          {pivot.unlocks.length === 1 ? "" : "s"}.
        </p>
      ) : null}
      <ul className="flex flex-col gap-1.5 text-[12.5px]">
        {steps
          .filter((s) => s.unlocks.length > 0)
          .map((s) => (
            <li key={s.playbook} className="flex flex-wrap items-center gap-1.5">
              <span className="font-mono text-fg">{s.playbook}</span>
              <span className="text-fg-dim">opens</span>
              {s.unlocks.map((u) => (
                <span key={u} className="font-mono text-sig-amber">
                  {u}
                </span>
              ))}
            </li>
          ))}
      </ul>
      {locked > 0 ? (
        <p className="text-[12.5px] text-sig-orange">
          Customers lose access to {fmtVnd(locked)} of their own money: an availability failure for them, even though no
          service went down.
        </p>
      ) : null}
      <p className="mt-auto text-[11.5px] leading-relaxed text-fg-dim">
        Compromised means a business invariant broke through that service. The processes kept running: the system
        collapses in integrity, not uptime. Click a stage to replay what it did.
      </p>
    </div>
  );
}

function Row({ show, icon, tone, title, children }: { show: boolean; icon: ReactNode; tone: string; title: string; children: ReactNode }) {
  if (!show) return null;
  return (
    <li className="feedin flex gap-3">
      <span className={`mt-0.5 shrink-0 ${tone}`}>{icon}</span>
      <div className="min-w-0 flex-1">
        <div className={`mb-1 text-[11px] font-semibold uppercase tracking-wide ${tone}`}>{title}</div>
        {children}
      </div>
    </li>
  );
}

function Meter({ label, value, tone, hint }: { label: string; value: string; tone: string; hint?: string }) {
  return (
    <div className="px-4 py-3" title={hint}>
      <div className={`tnum text-[17px] font-semibold ${tone}`}>{value}</div>
      <div className="mt-0.5 text-[11px] text-fg-dim">{label}</div>
    </div>
  );
}

function Legend({ swatch, label }: { swatch: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span aria-hidden className={`h-2.5 w-2.5 rounded-sm border-2 ${swatch}`} />
      {label}
    </span>
  );
}

function IconBtn({ label, onClick, primary, children }: { label: string; onClick: () => void; primary?: boolean; children: ReactNode }) {
  return (
    <button
      onClick={onClick}
      aria-label={label}
      title={label}
      className={`inline-flex h-8 w-8 items-center justify-center rounded-md border transition-colors ${
        primary
          ? "border-iris-500/50 bg-iris-500/15 text-iris-300 hover:bg-iris-500/25"
          : "border-line-2 text-fg-muted hover:border-iris-500/40 hover:text-fg"
      }`}
    >
      {children}
    </button>
  );
}
