import Link from "next/link";
import InstinctManualSetup from "@/components/InstinctManualSetup";
import { INSTINCT_WHATSAPP_URL } from "@/lib/instinctHandoff";
import { ArrowRight, ExternalLink, KeyRound, MessageCircle } from "lucide-react";

export default function InstinctWorkspacePage() {
  return (
    <section className="mx-auto max-w-3xl px-4 pb-12 pt-8 lg:px-6">
      <div className="max-w-xl">
        <p className="text-xs font-semibold uppercase tracking-[0.16em] text-emerald-300">Broker assistant</p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">Connect Instinct</h1>
        <p className="mt-2 text-sm leading-6 text-zinc-400">Give Instinct access to this workspace after you choose what PropAI captures.</p>
      </div>

      <div className="mt-7 grid gap-4">
        <article className="rounded-2xl border border-white/10 bg-white/[0.03] p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-zinc-500">Step 1</p>
              <h2 className="mt-1 text-lg font-semibold text-white">Connect WhatsApp</h2>
              <p className="mt-1 text-sm leading-6 text-zinc-400">Pair your number, then choose the groups and broadcasts PropAI may capture. Private chats are never captured.</p>
            </div>
            <MessageCircle className="mt-1 h-5 w-5 shrink-0 text-emerald-300" aria-hidden="true" />
          </div>
          <Link href="/whatsapp?tab=numbers" className="mt-4 inline-flex items-center gap-2 rounded-lg border border-white/20 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/[0.06]">
            Open WhatsApp setup <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </article>

        <article className="rounded-2xl border border-emerald-400/25 bg-emerald-400/[0.07] p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.14em] text-emerald-200">Step 2</p>
              <h2 className="mt-1 text-lg font-semibold text-white">Approve Instinct</h2>
              <p className="mt-1 text-sm leading-6 text-zinc-400">Open Instinct, send the request, then review and approve the secure PropAI link it gives you.</p>
            </div>
            <ExternalLink className="mt-1 h-5 w-5 shrink-0 text-emerald-200" aria-hidden="true" />
          </div>
          <a href={INSTINCT_WHATSAPP_URL} target="_blank" rel="noreferrer" className="mt-4 inline-flex items-center gap-2 rounded-lg bg-emerald-300 px-4 py-2.5 text-sm font-semibold text-black hover:bg-emerald-200" style={{ color: "#052e24" }}>
            Open Instinct in WhatsApp <ExternalLink className="h-4 w-4" aria-hidden="true" />
          </a>
        </article>
      </div>

      <details className="mt-4 rounded-2xl border border-white/10 bg-white/[0.02] p-5">
        <summary className="flex cursor-pointer list-none items-center gap-3 text-sm font-semibold text-zinc-300">
          <KeyRound className="h-4 w-4 text-zinc-500" aria-hidden="true" /> Advanced connection settings
        </summary>
        <div className="mt-4 border-t border-white/10 pt-4 text-sm leading-6 text-zinc-400">
          <p>Manual API-key setup is for technical integrations. The approval link above is the normal route.</p>
          <div className="mt-4"><InstinctManualSetup /></div>
          <Link href="/workspace/mcp" className="mt-4 inline-flex items-center gap-2 rounded-lg border border-white/15 px-3 py-2 text-xs font-semibold text-zinc-300 hover:bg-white/[0.06]">
            Open integrations <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
      </details>
    </section>
  );
}
