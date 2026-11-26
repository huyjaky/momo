"use client";

import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

// one harmonized series palette, accessible on the violet-ink ground
export const SERIES = ["#8b73f0", "#37d08f", "#e3a53c", "#f25563", "#49b4d6", "#8d96ad"];

// Render charts only after first paint, so ResponsiveContainer measures a real
// size. Recharts 3 otherwise builds its bar clip-path against a width-0 container
// and the bars render invisibly. setState runs in the rAF callback, not the
// effect body, so it does not trip react-hooks/set-state-in-effect.
function useChartReady() {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setReady(true));
    return () => cancelAnimationFrame(id);
  }, []);
  return ready;
}

const AXIS = "#a8a1be";
const GRID = "#271f3a";

export interface BarSpec {
  key: string;
  label: string;
  color: string;
}

interface Row {
  name: string;
  [k: string]: number | string;
}

function Tip(props: {
  active?: boolean;
  label?: string | number;
  payload?: Array<{ dataKey?: string; name?: string; value?: number; color?: string }>;
}) {
  if (!props.active || !props.payload?.length) return null;
  return (
    <div className="rounded-lg border border-line-2 bg-ink-850 px-3 py-2 text-[12px] shadow-xl shadow-black/40">
      <div className="mb-1.5 font-mono text-[11px] uppercase tracking-wider text-fg-dim">{props.label}</div>
      <div className="flex flex-col gap-1">
        {props.payload.map((p) => (
          <div key={p.dataKey} className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-sm" style={{ background: p.color }} />
            <span className="text-fg-muted">{p.name}</span>
            <span className="ml-auto tnum font-medium text-fg">{Number(p.value).toFixed(3)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// grouped bars — several metrics per category (e.g. F1 + FPR per detector)
export function GroupedBars({
  data,
  bars,
  height = 260,
  yMax = 1,
}: {
  data: Row[];
  bars: BarSpec[];
  height?: number;
  yMax?: number;
}) {
  const ready = useChartReady();
  return (
    <div style={{ width: "100%", height }}>
      {ready ? (
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 8, left: -18, bottom: 0 }} barGap={3} barCategoryGap="22%">
            <CartesianGrid strokeDasharray="2 4" stroke={GRID} vertical={false} />
            <XAxis dataKey="name" tick={{ fill: AXIS, fontSize: 12 }} tickLine={false} axisLine={{ stroke: GRID }} />
            <YAxis
              domain={[0, yMax]}
              tick={{ fill: AXIS, fontSize: 12 }}
              tickLine={false}
              axisLine={false}
              width={46}
            />
            <Tooltip content={<Tip />} cursor={{ fill: "#ffffff", fillOpacity: 0.04 }} />
            {bars.map((b) => (
              <Bar
                key={b.key}
                dataKey={b.key}
                name={b.label}
                fill={b.color}
                radius={[3, 3, 0, 0]}
                maxBarSize={46}
                isAnimationActive={false}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      ) : null}
    </div>
  );
}

