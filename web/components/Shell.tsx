"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Gauge, ArrowsClockwise, ListChecks, ChartBar, TreeStructure, Prohibit } from "@phosphor-icons/react";
import type { Icon } from "@phosphor-icons/react";
import { API_BASE, getCampaigns } from "@/lib/api";

const NAV: { href: string; label: string; icon: Icon }[] = [
  { href: "/", label: "Overview", icon: Gauge },
  { href: "/chain", label: "Chain", icon: TreeStructure },
  { href: "/whatif", label: "What-if", icon: Prohibit },
  { href: "/loop", label: "Loop", icon: ArrowsClockwise },
  { href: "/campaigns", label: "Campaigns", icon: ListChecks },
  { href: "/benchmark", label: "Benchmark", icon: ChartBar },
];

function Mark() {
  // red attack + blue defense fused into violet — the purple-team monogram
  return (
    <svg width="26" height="26" viewBox="0 0 32 32" fill="none" aria-hidden className="shrink-0">
      <rect x="1" y="1" width="30" height="30" rx="8" fill="#130f1e" stroke="#382e52" />
      <path d="M8 23 L16 9 L16 23 Z" fill="#f25563" opacity="0.92" />
      <path d="M24 23 L16 9 L16 23 Z" fill="#4f7bf0" opacity="0.92" />
      <path d="M11.5 23 L16 15 L20.5 23 Z" fill="#8b73f0" />
    </svg>
  );
}

function useApiHealth() {
  const [up, setUp] = useState<boolean | null>(null);
  useEffect(() => {
    let alive = true;
    const ping = () =>
      getCampaigns()
        .then(() => alive && setUp(true))
        .catch(() => alive && setUp(false));
    ping();
    const t = setInterval(ping, 12000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);
  return up;
}

function NavItems({ pathname, onNavigate }: { pathname: string; onNavigate?: () => void }) {
  return (
    <>
      {NAV.map(({ href, label, icon: Ico }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            aria-current={active ? "page" : undefined}
            className={`group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
              active
                ? "bg-iris-500/14 text-iris-300 ring-1 ring-inset ring-iris-500/30"
                : "text-fg-muted hover:text-fg hover:bg-ink-800/70"
            }`}
          >
            <Ico size={18} weight={active ? "fill" : "regular"} />
            {label}
          </Link>
        );
      })}
    </>
  );
}

// static class strings only — Tailwind v4 cannot see runtime-built class names
const HEALTH = {
  checking: { dot: "bg-sig-slate", text: "text-sig-slate", label: "checking", live: false },
  up: { dot: "bg-sig-green", text: "text-sig-green", label: "reachable", live: true },
  down: { dot: "bg-sig-red", text: "text-sig-red", label: "unreachable", live: false },
} as const;

function Health({ up }: { up: boolean | null }) {
  const s = up == null ? HEALTH.checking : up ? HEALTH.up : HEALTH.down;
  return (
    <div className="flex items-center gap-2 text-[12px] text-fg-dim">
      <span className={`h-2 w-2 rounded-full ${s.dot} ${s.live ? "livedot" : ""}`} aria-hidden />
      <span>
        API <span className={s.text}>{s.label}</span>
      </span>
    </div>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const up = useApiHealth();

  return (
    <div className="min-h-full">
      {/* left rail (desktop) */}
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-60 flex-col border-r border-line bg-ink-900/55 px-3 py-5 backdrop-blur-sm lg:flex">
        <Link href="/" className="flex items-center gap-2.5 px-2">
          <Mark />
          <div className="leading-tight">
            <div className="text-[15px] font-semibold tracking-tight">MiniRed</div>
            <div className="text-[11px] text-fg-dim">purple-team console</div>
          </div>
        </Link>
        <nav className="mt-7 flex flex-col gap-1">
          <NavItems pathname={pathname} />
        </nav>
        <div className="mt-auto flex flex-col gap-2 border-t border-line px-2 pt-4">
          <Health up={up} />
          <div className="truncate font-mono text-[11px] text-fg-dim" title={API_BASE}>
            {API_BASE.replace(/^https?:\/\//, "")}
          </div>
        </div>
      </aside>

      {/* top bar (mobile) */}
      <header className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-line bg-ink-900/85 px-4 py-3 backdrop-blur-sm lg:hidden">
        <Link href="/" className="flex items-center gap-2">
          <Mark />
          <span className="text-sm font-semibold tracking-tight">MiniRed</span>
        </Link>
        <Health up={up} />
      </header>
      <nav className="sticky top-[53px] z-10 flex gap-1 overflow-x-auto border-b border-line bg-ink-950/80 px-3 py-2 backdrop-blur-sm lg:hidden">
        <NavItems pathname={pathname} />
      </nav>

      <main className="lg:pl-60">
        <div className="mx-auto w-full max-w-[1400px] px-4 py-6 sm:px-7 sm:py-9">{children}</div>
      </main>
    </div>
  );
}
