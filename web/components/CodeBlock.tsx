"use client";

import { CopyButton } from "@/components/ui";

// Mono block for genuine data: PoC cURL, evidence JSON. Monospace here is
// measurement, not a "technical" costume.
export function CodeBlock({ text, title }: { text: string; title?: string }) {
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-ink-950/70">
      {title ? (
        <div className="flex items-center justify-between gap-3 border-b border-line px-3 py-1.5">
          <span className="font-mono text-[11px] uppercase tracking-wider text-fg-dim">{title}</span>
          <CopyButton text={text} />
        </div>
      ) : null}
      <pre className="max-h-80 overflow-auto px-3 py-2.5 font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap break-words text-fg-muted tnum">
        {text}
      </pre>
    </div>
  );
}
