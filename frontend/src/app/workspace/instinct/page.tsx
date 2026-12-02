import Link from "next/link";
import InstinctManualSetup from "@/components/InstinctManualSetup";
import { INSTINCT_WHATSAPP_URL } from "@/lib/instinctHandoff";
import { ArrowRight, ExternalLink, KeyRound, MessageCircle } from "lucide-react";

export default function InstinctWorkspacePage() {
  return (
    <section className="mx-auto max-w-3xl px-4 pb-12 pt-8 lg:px-6">
      <div className="max-w-xl">
        <h1 className="mt-2 text-4xl font-semibold tracking-tight text-white">Connect Instinct</h1>
      </div>

      <div className="mt-8 grid gap-6">
        <article className="rounded-2xl border border-white/10 bg-white/[0.03] p-7">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-xl font-semibold text-white">1. Connect WhatsApp</h2>
            </div>
            <MessageCircle className="mt-1 h-5 w-5 shrink-0 text-emerald-300" aria-hidden="true" />
          </div>
          <Link href="/whatsapp?tab=numbers" className="mt-4 inline-flex items-center gap-2 rounded-lg border border-white/20 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/[0.06]">
            Open WhatsApp <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </article>

        <article className="rounded-2xl border border-emerald-400/25 bg-emerald-400/[0.07] p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-xl font-semibold text-white">2. Approve Instinct</h2>
            </div>
            <ExternalLink className="mt-1 h-5 w-5 shrink-0 text-emerald-200" aria-hidden="true" />
          </div>
          <a href={INSTINCT_WHATSAPP_URL} target="_blank" rel="noreferrer" className="mt-4 inline-flex items-center gap-2 rounded-lg bg-emerald-300 px-4 py-2.5 text-sm font-semibold text-black hover:bg-emerald-200" style={{ color: "#052e24" }}>
            Open Instinct <ExternalLink className="h-4 w-4" aria-hidden="true" />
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
