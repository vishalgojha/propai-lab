"use client";

import { useState } from "react";
import { ExternalLink } from "lucide-react";
import { INSTINCT_APP_URL, INSTINCT_SETUP_MESSAGE } from "@/lib/instinctHandoff";

// Broker handoff into the Instinct app. The app has no prefilled message, so
// the request travels through the copy link instead of a URL. Copying grants
// nothing; the broker still sends the message and approves the connection.
export default function InstinctAppHandoff() {
  const [copied, setCopied] = useState(false);

  async function copyMessage() {
    await navigator.clipboard.writeText(INSTINCT_SETUP_MESSAGE);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  }

  return (
    <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
      <a href={INSTINCT_APP_URL} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 rounded-lg bg-emerald-300 px-4 py-2.5 text-sm font-semibold text-black hover:bg-emerald-200" style={{ color: "#052e24" }}>
        Open Instinct app <ExternalLink className="h-4 w-4" aria-hidden="true" />
      </a>
      <button type="button" onClick={() => void copyMessage()} className="text-sm font-semibold text-zinc-300 underline underline-offset-2 hover:text-white">
        {copied ? "Copied" : "Copy the message"}
      </button>
    </div>
  );
}
