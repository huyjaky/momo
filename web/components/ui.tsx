"use client";

import { useState } from "react";
import { Copy, Check } from "@phosphor-icons/react";

export function Panel({ className = "", children }: { className?: string; children: React.ReactNode }) {
  return <section className={`panel ${className}`}>{children}</section>;
}

type BtnVariant = "primary" | "ghost" | "subtle";
const BTN: Record<BtnVariant, string> = {
  primary:
    "bg-iris-500 text-ink-950 hover:bg-iris-400 border border-transparent shadow-[0_6px_20px_-8px] shadow-iris-700/70",
  ghost:
    "bg-transparent text-iris-300 hover:text-iris-400 hover:bg-iris-500/10 border border-line-2",
  subtle:
    "bg-ink-800 text-fg hover:bg-ink-700 border border-line-2",
};

export function Button({
  variant = "primary",
  busy = false,
  className = "",
  children,
  ...rest
}: {
  variant?: BtnVariant;
  busy?: boolean;
  children: React.ReactNode;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...rest}
      disabled={busy || rest.disabled}
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition-[background,transform,color] duration-150 active:translate-y-px disabled:opacity-55 disabled:cursor-wait ${BTN[variant]} ${className}`}
    >
      {children}
    </button>
  );
}

export function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <code className="rounded-md border border-line-2 bg-ink-850 px-1.5 py-0.5 font-mono text-[12px] text-fg-muted">
      {children}
    </code>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1400);
        } catch {
          /* clipboard blocked (insecure origin): no-op, the text stays selectable */
        }
      }}
      className="inline-flex items-center gap-1.5 rounded-md border border-line-2 bg-ink-850 px-2 py-1 text-[12px] text-fg-muted transition-colors hover:text-iris-300 hover:border-iris-500/50"
    >
      {done ? <Check size={13} weight="bold" /> : <Copy size={13} />}
      {done ? "Copied" : label}
    </button>
  );
}

export function Metric({
  value,
  label,
  sub,
  tone = "fg",
}: {
  value: string;
  label: string;
  sub?: string;
  tone?: "fg" | "iris" | "green" | "amber";
}) {
  const col =
    tone === "iris" ? "text-iris-400" : tone === "green" ? "text-sig-green" : tone === "amber" ? "text-sig-amber" : "text-fg";
  return (
    <div className="flex flex-col gap-1">
      <div className={`tnum text-4xl font-semibold leading-none tracking-tight ${col}`}>{value}</div>
      <div className="text-[13px] font-medium text-fg-muted">{label}</div>
      {sub ? <div className="text-[12px] text-fg-dim">{sub}</div> : null}
    </div>
  );
}
