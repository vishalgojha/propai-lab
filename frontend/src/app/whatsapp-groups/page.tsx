"use client";

import Link from "next/link";
import WhatsAppGroupsMirror from "@/components/WhatsAppGroupsMirror";

export const dynamic = "force-dynamic";

export default function WhatsAppGroupsPage() {
  return (
    <main className="propai-whatsapp-groups-page mx-auto w-full max-w-none px-4 pb-8 pt-6 lg:px-7">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold text-[var(--zone-light-text-primary)]">WhatsApp groups</h1>
          <p className="mt-1 max-w-2xl text-sm text-zinc-400">
            The groups you have joined, with the messages PropAI captured from them. You send every message yourself.
          </p>
        </div>
        <Link
          href="/whatsapp?tab=groups"
          className="rounded-lg border border-white/15 px-3 py-2 text-sm font-semibold text-zinc-200 transition-colors hover:bg-white/5"
        >
          Group settings and consent
        </Link>
      </div>
      <WhatsAppGroupsMirror />
    </main>
  );
}
