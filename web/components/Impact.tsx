"use client";

import { fmtVnd, IMPACT_LABEL, type FinancialImpact, type ImpactKind } from "@/lib/api";

// Impact kinds are shown SEPARATELY and never summed into one figure (each has its
// own business meaning). Colour follows the signal palette: money out = red,
// revenue lost = orange, locked = amber, capability = iris, data = slate.
const KIND_TONE: Record<ImpactKind, string> = {
  unauthorized_transfer: "text-sig-red",
  financial_loss: "text-sig-orange",
  locked_funds: "text-sig-amber",
  potential_exposure: "text-iris-300",
  data_exposure: "text-sig-slate",
};

const ORDER: ImpactKind[] = [
  "unauthorized_transfer",
  "financial_loss",
  "locked_funds",
  "potential_exposure",
  "data_exposure",
];

export function hasMoney(totals?: Record<string, number>): boolean {
  return !!totals && Object.values(totals).some((v) => v > 0);
}

/** A row of per-kind VND tiles, money-moved kinds first. Zero kinds are hidden. */
export function ImpactTotals({
  totals,
  dataExposures = 0,
  compact = false,
  emptyText = "No financial impact observed.",
}: {
  totals: Record<string, number>;
  dataExposures?: number;
  compact?: boolean;
  emptyText?: string; // e.g. an "unverified" state when evidence is missing
}) {
  const kinds = ORDER.filter((k) =>
    k === "data_exposure" ? dataExposures > 0 : (totals[k] ?? 0) > 0,
  );
  if (kinds.length === 0) {
    return <div className="text-[13px] text-fg-dim">{emptyText}</div>;
  }
  return (
    <div className={`grid gap-3 ${compact ? "grid-cols-2 lg:grid-cols-2" : "sm:grid-cols-2 lg:grid-cols-3"}`}>
      {kinds.map((k) => (
        <div key={k} className="min-w-0 rounded-lg border border-line bg-ink-900/50 px-3.5 py-3">
          <div className={`tnum text-[19px] font-semibold leading-tight tracking-tight break-words ${KIND_TONE[k]}`}>
            {k === "data_exposure" ? `${dataExposures} leak${dataExposures === 1 ? "" : "s"}` : fmtVnd(totals[k])}
          </div>
          <div className="mt-1.5 text-[12px] font-medium text-fg-muted">{IMPACT_LABEL[k]}</div>
        </div>
      ))}
    </div>
  );
}

/** Affected entities grouped by category (users / merchants / tenants / wallets / orders). */
export function AffectedEntities({ affected }: { affected: Record<string, string[]> }) {
  const groups = Object.entries(affected).filter(([, v]) => v.length > 0);
  if (groups.length === 0) return null;
  return (
    <div className="flex flex-col gap-2">
      {groups.map(([cat, names]) => (
        <div key={cat} className="flex flex-wrap items-baseline gap-2">
          <span className="text-[12px] uppercase tracking-wide text-fg-dim">{cat}</span>
          {names.map((n) => (
            <span
              key={n}
              className="rounded-md border border-line-2 bg-ink-850 px-1.5 py-0.5 font-mono text-[11.5px] text-fg-muted"
            >
              {n}
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}

export function ImpactDetail({ impact }: { impact: FinancialImpact }) {
  if (!impact.items.length) return null;
  return (
    <ul className="flex flex-col gap-1.5 text-[13px]">
      {impact.items.map((it, i) => (
        <li key={`${it.kind}-${it.asset_key}-${i}`} className="flex flex-wrap items-baseline gap-2">
          <span className={`tnum font-medium ${KIND_TONE[it.kind] ?? "text-fg"}`}>
            {it.kind === "data_exposure" ? "leak" : fmtVnd(it.amount_vnd)}
          </span>
          <span className="text-fg-muted">{it.detail}</span>
          <span className="font-mono text-[11.5px] text-fg-dim">{it.asset_key}</span>
        </li>
      ))}
    </ul>
  );
}
