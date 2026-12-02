"use client";

import { useEffect, useState } from "react";
import { Copy, Check, Share2, Gift } from "lucide-react";
import { getMyReferrals, type MyReferrals } from "@/lib/api";

function dateLabel(ts: string) {
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export default function ReferralPanel() {
  const [data, setData] = useState<MyReferrals | null>(null);
  const [error, setError] = useState(false);
  const [copied, setCopied] = useState<"link" | "msg" | null>(null);

  useEffect(() => {
    getMyReferrals().then(setData).catch(() => setError(true));
  }, []);

  async function copy(text: string, which: "link" | "msg") {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(which);
      setTimeout(() => setCopied(null), 1800);
    } catch {
      /* clipboard blocked */
    }
  }

  return (
    <section className="rounded-2xl border border-white/10 p-6" data-testid="referral-panel">
      <h2 className="mb-2 flex items-center gap-2 text-sm font-bold text-white">
        <Gift className="h-4 w-4 text-emerald-400" />
        Refer a broker, both get 15 extra free days
      </h2>
      {error && <p className="text-sm text-zinc-400">Referral link is not available right now. Try again later.</p>}
      {!error && !data && <p className="text-sm text-zinc-500">Loading...</p>}
      {data?.link && (
        <>
          <p className="mb-3 text-sm leading-6 text-zinc-400">
            You and the broker you refer each get +{data.bonus_days_per_referral} trial days once they connect WhatsApp.
            Up to {data.cap} referrals.
          </p>
          <div className="flex items-center gap-2">
            <input readOnly value={data.link} className="min-w-0 flex-1 rounded-lg border border-white/10 bg-zinc-900 p-3 text-sm text-zinc-200" />
            <button type="button" onClick={() => copy(data.link!, "link")}
              className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-emerald-400/40 px-3 text-sm font-bold text-emerald-200 hover:bg-emerald-400/10">
              {copied === "link" ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copied === "link" ? "Copied" : "Copy"}
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <a href={`https://wa.me/?text=${encodeURIComponent(data.message || data.link)}`} target="_blank" rel="noopener noreferrer"
              className="inline-flex min-h-11 items-center gap-1 rounded-lg bg-emerald-500 px-4 text-sm font-bold text-black">
              <Share2 className="h-4 w-4" /> Share on WhatsApp
            </a>
            <button type="button" onClick={() => copy(data.message || data.link!, "msg")}
              className="inline-flex min-h-11 items-center rounded-lg border border-white/10 px-4 text-sm font-semibold text-zinc-300 hover:bg-white/5">
              {copied === "msg" ? "Message copied" : "Copy message"}
            </button>
          </div>
          <div className="mt-5 grid grid-cols-3 gap-2 text-center text-xs text-zinc-400">
            <div className="rounded-lg border border-white/10 p-2"><div className="text-lg font-bold text-white">{data.counts.signed_up}</div>Signed up</div>
            <div className="rounded-lg border border-white/10 p-2"><div className="text-lg font-bold text-white">{data.counts.connected_whatsapp}</div>Connected WhatsApp</div>
            <div className="rounded-lg border border-white/10 p-2"><div className="text-lg font-bold text-white">{data.counts.started_trial}</div>Started trial</div>
          </div>
          <p className="mt-2 text-xs text-zinc-500">Extra days earned so far: {data.bonus_days_total}</p>
          {data.referrals.length > 0 && (
            <ul className="mt-4 divide-y divide-white/5 text-sm">
              {data.referrals.map((r, i) => (
                <li key={i} className="flex items-center justify-between gap-3 py-2">
                  <span className="min-w-0 truncate text-zinc-200">{r.workspace} <span className="text-xs text-zinc-500">{dateLabel(r.signed_up_at)}</span></span>
                  <span className="shrink-0 text-xs text-zinc-400">
                    {r.rewarded ? "WhatsApp connected, reward given" : r.connected_whatsapp ? "WhatsApp connected" : "Signed up"}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
