"use client";

import Link from "next/link";

export function GroupedTabs({ tabs, active }: { tabs: Array<{ id: string; label: string }>; active: string }) {
  return (
    <nav className="propai-grouped-tabs mb-8 flex gap-2 overflow-x-auto" aria-label="Section tabs">
      {tabs.map((tab) => (
        <Link
          key={tab.id}
          href={`?tab=${tab.id}`}
          aria-current={active === tab.id ? "page" : undefined}
          className={`whitespace-nowrap rounded-full border px-5 py-2.5 text-sm font-semibold transition-colors ${active === tab.id ? "border-emerald-400/50 bg-emerald-400/10 text-emerald-200" : "border-white/10 text-zinc-400 hover:text-[var(--zone-light-text-primary)]"}`}
        >
          {tab.label}
        </Link>
      ))}
    </nav>
  );
}
