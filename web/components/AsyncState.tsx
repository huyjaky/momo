"use client";

import { WarningOctagon, ArrowClockwise } from "@phosphor-icons/react";
import { Button } from "@/components/ui";

// One place owns loading / error / empty so every page handles all three.
export function AsyncState({
  loading,
  error,
  empty,
  onRetry,
  emptyLabel = "Nothing here yet.",
  skeletonRows = 3,
  children,
}: {
  loading: boolean;
  error?: string | null;
  empty?: boolean;
  onRetry?: () => void;
  emptyLabel?: string;
  skeletonRows?: number;
  children: React.ReactNode;
}) {
  if (loading) {
    return (
      <div className="flex flex-col gap-2.5" aria-busy>
        {Array.from({ length: skeletonRows }).map((_, i) => (
          <div
            key={i}
            className="h-12 animate-pulse rounded-lg border border-line bg-ink-850/60"
            style={{ opacity: 1 - i * 0.12 }}
          />
        ))}
      </div>
    );
  }
  if (error) {
    return (
      <div className="flex flex-col items-start gap-3 rounded-lg border border-sig-red/35 bg-sig-red/8 p-4">
        <div className="flex items-center gap-2 text-sig-red">
          <WarningOctagon size={18} weight="bold" />
          <span className="text-sm font-medium">{error}</span>
        </div>
        {onRetry ? (
          <Button variant="subtle" onClick={onRetry}>
            <ArrowClockwise size={14} /> Retry
          </Button>
        ) : null}
      </div>
    );
  }
  if (empty) {
    return (
      <div className="rounded-lg border border-dashed border-line-2 px-4 py-8 text-center text-sm text-fg-dim">
        {emptyLabel}
      </div>
    );
  }
  return <>{children}</>;
}
