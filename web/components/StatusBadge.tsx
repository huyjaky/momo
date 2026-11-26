"use client";

import { Warning, XCircle, CheckCircle, MinusCircle, Circle, Target, Question } from "@phosphor-icons/react";
import type { Icon } from "@phosphor-icons/react";

// Status/verdict carried by colour AND a distinct icon shape AND a label, so it
// survives greyscale and colour-blindness (never colour alone).
type Tone = "red" | "amber" | "green" | "slate";

const TONE: Record<Tone, string> = {
  red: "text-sig-red border-sig-red/40 bg-sig-red/12",
  amber: "text-sig-amber border-sig-amber/40 bg-sig-amber/12",
  green: "text-sig-green border-sig-green/40 bg-sig-green/12",
  slate: "text-sig-slate border-sig-slate/40 bg-sig-slate/12",
};

interface Spec { tone: Tone; icon: Icon; label: string }

const SENTINEL: Record<string, Spec> = {
  NEEDS_FIX: { tone: "amber", icon: Warning, label: "NEEDS FIX" },
  RETEST_FAIL: { tone: "red", icon: XCircle, label: "chưa · RETEST FAIL" },
  RETEST_PASS: { tone: "green", icon: CheckCircle, label: "fixed · RETEST PASS" },
  NOT_EXPLOITABLE: { tone: "slate", icon: MinusCircle, label: "NOT EXPLOITABLE" },
  DETECTED: { tone: "slate", icon: Circle, label: "DETECTED" },
};

const VERDICT: Record<string, Spec> = {
  CONFIRMED: { tone: "red", icon: Target, label: "CONFIRMED" },
  PLAUSIBLE: { tone: "amber", icon: Question, label: "PLAUSIBLE" },
  FAILED: { tone: "slate", icon: MinusCircle, label: "FAILED" },
};

function render(spec: Spec | undefined, raw: string, size: "sm" | "md") {
  const s = spec ?? { tone: "slate" as Tone, icon: Circle, label: raw };
  const Ico = s.icon;
  const pad = size === "md" ? "px-2.5 py-1 text-[12px]" : "px-2 py-0.5 text-[11px]";
  return (
    <span
      key={s.label}
      className={`flap inline-flex items-center gap-1.5 rounded-full border font-medium tracking-wide tnum ${pad} ${TONE[s.tone]}`}
    >
      <Ico size={size === "md" ? 14 : 12} weight="bold" aria-hidden />
      {s.label}
    </span>
  );
}

export function StatusBadge({ status, size = "md" }: { status: string; size?: "sm" | "md" }) {
  return render(SENTINEL[status], status, size);
}

export function VerdictBadge({ verdict, size = "md" }: { verdict: string; size?: "sm" | "md" }) {
  return render(VERDICT[verdict], verdict, size);
}

const SEV: Record<string, string> = {
  critical: "text-sig-red border-sig-red/40",
  high: "text-sig-orange border-sig-orange/40",
  medium: "text-sig-amber border-sig-amber/40",
  low: "text-iris-400 border-iris-400/40",
  info: "text-sig-slate border-sig-slate/40",
};

export function SeverityTag({ severity }: { severity: string }) {
  const cls = SEV[severity] ?? SEV.info;
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide ${cls}`}>
      {severity}
    </span>
  );
}
