"use client";

// Full-screen connect gate shown by AppShell when a signed-in broker has no
// WhatsApp connection evidence (never paired, no live session). Everything
// else in the app stays locked until pairing completes. The connect step is
// the production PhoneCard pairing flow (linking code or QR), and a small
// sample of real public listings sits beside it to show what connecting
// unlocks.

import { useCallback, useEffect, useRef, useState } from "react";
import { LogOut, Pause, Play, RefreshCw, Volume2 } from "lucide-react";
import { getPhones, type Phone } from "@/lib/api";
import { PhoneCard } from "@/app/connections/page";
import { useAuth } from "@/lib/AuthProvider";

type SampleListing = {
  title: string | null;
  location: string | null;
  bhk: number | null;
  price: number | null;
  price_unit: string | null;
  intent: string | null;
  listed_on: string | null;
};

function formatSamplePrice(listing: SampleListing): string | null {
  const value = Number(listing.price);
  if (!value || !Number.isFinite(value) || value <= 0) return null;
  const unit = String(listing.price_unit || "abs").toLowerCase();
  let label: string;
  if (unit === "abs") {
    if (value >= 10000000) label = `₹${(value / 10000000).toFixed(value >= 100000000 ? 0 : 2)} Cr`;
    else if (value >= 100000) label = `₹${(value / 100000).toFixed(value >= 1000000 ? 0 : 1)} L`;
    else label = `₹${value.toLocaleString("en-IN")}`;
  } else if (unit === "cr") label = `₹${value} Cr`;
  else if (unit === "lac" || unit === "l") label = `₹${value} L`;
  else label = `₹${value.toLocaleString("en-IN")}`;
  if (String(listing.intent || "").toLowerCase().includes("rent")) label = `${label}/mo`;
  return label;
}

function formatListedOn(value: string | null): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

export function ConnectGate({ onSignOut }: { onSignOut: () => void }) {
  const { user } = useAuth();
  const [phones, setPhones] = useState<Phone[]>([]);
  const [phonesLoading, setPhonesLoading] = useState(true);
  const [phonesError, setPhonesError] = useState<string | null>(null);
  const [sample, setSample] = useState<SampleListing[]>([]);
  const [voiceLang, setVoiceLang] = useState<"hi" | "en">("hi");
  const [voicePlaying, setVoicePlaying] = useState(false);
  const voiceRef = useRef<HTMLAudioElement | null>(null);

  const toggleVoiceNote = useCallback(() => {
    const audio = voiceRef.current;
    if (!audio) return;
    if (voicePlaying) {
      audio.pause();
      return;
    }
    audio.currentTime = 0;
    void audio.play().catch(() => setVoicePlaying(false));
  }, [voicePlaying]);

  const switchVoiceLang = useCallback((lang: "hi" | "en") => {
    setVoiceLang(lang);
    setVoicePlaying(false);
    voiceRef.current?.pause();
  }, []);

  const fetchPhones = useCallback(async () => {
    try {
      const response = await getPhones(false, 8000);
      const nextPhones = response?.phones || [];
      setPhones(nextPhones);
      if (user?.id) {
        try {
          localStorage.setItem(`propai_phones:${user.id}`, JSON.stringify(nextPhones));
        } catch { /* storage is best-effort */ }
      }
      setPhonesError(null);
    } catch (error) {
      setPhonesError(error instanceof Error ? error.message : "Could not load your WhatsApp number right now.");
    } finally {
      setPhonesLoading(false);
    }
  }, [user?.id]);

  useEffect(() => {
    if (!user?.id) return;
    try {
      const cached = JSON.parse(localStorage.getItem(`propai_phones:${user.id}`) || "[]") as Phone[];
      if (cached.length > 0) setPhones(cached);
    } catch { /* ignore corrupt snapshots */ }
    void fetchPhones();
  }, [user?.id, fetchPhones]);

  useEffect(() => {
    let cancelled = false;
    void fetch("/api/connect-sample", { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : { listings: [] }))
      .then((data) => {
        if (!cancelled && Array.isArray(data?.listings)) setSample(data.listings.slice(0, 3));
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const handleRefresh = useCallback(async () => {
    await fetchPhones();
    // Let AppShell re-check the connection state immediately so the gate
    // lifts as soon as pairing completes.
    window.dispatchEvent(new Event("propai_whatsapp_status_updated"));
  }, [fetchPhones]);

  return (
    <div className="min-h-dvh overflow-y-auto bg-background text-text-primary">
      <div className="mx-auto flex min-h-dvh w-full max-w-5xl flex-col px-5 py-8">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <img src="/propai-logo.svg" alt="PropAI" className="h-9 w-9" />
            <div>
              <div className="text-[15px] font-bold tracking-tight leading-none">PropAI</div>
              <div className="mt-0.5 text-[9px] font-medium uppercase tracking-[0.15em] text-zinc-400">Broker OS</div>
            </div>
          </div>
          <button
            type="button"
            onClick={onSignOut}
            className="flex items-center gap-1.5 rounded-lg border border-white/10 px-3 py-2 text-xs text-zinc-400 hover:bg-white/5 hover:text-white"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign out
          </button>
        </div>

        <div className="flex flex-1 flex-col justify-center gap-8 py-10 lg:flex-row lg:items-center lg:gap-12">
          <div className="w-full max-w-xl">
            <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Connect your WhatsApp</h1>
            <p className="mt-3 text-sm leading-6 text-zinc-400">
              Your workspace unlocks as soon as your WhatsApp is linked. It is one step:
              get a linking code or scan a QR with the phone you use for your broker business.
            </p>

            <div className="mt-5 flex flex-wrap items-center gap-3 rounded-2xl border border-emerald-400/20 bg-emerald-500/[0.06] px-4 py-3">
              <button
                type="button"
                onClick={toggleVoiceNote}
                aria-label={voicePlaying ? "Pause voice note" : "Play voice note"}
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-emerald-400 text-black transition-colors hover:bg-emerald-300"
              >
                {voicePlaying ? <Pause className="h-5 w-5" /> : <Play className="ml-0.5 h-5 w-5" />}
              </button>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5 text-[13px] font-semibold text-white">
                  <Volume2 className="h-3.5 w-3.5 text-emerald-300" />
                  {voiceLang === "hi" ? "सुनिए: क्या करना है" : "Listen: what to do here"}
                </div>
                <div className="mt-0.5 text-[11px] text-zinc-500">
                  {voiceLang === "hi" ? "35 सेकंड का छोटा voice note" : "A short 27-second voice note"}
                </div>
              </div>
              <div className="flex shrink-0 rounded-lg border border-white/10 p-0.5 text-[11px] font-semibold">
                <button
                  type="button"
                  onClick={() => switchVoiceLang("hi")}
                  className={`rounded-md px-2.5 py-1.5 transition-colors ${voiceLang === "hi" ? "bg-emerald-400 text-black" : "text-zinc-400 hover:text-white"}`}
                >
                  हिंदी
                </button>
                <button
                  type="button"
                  onClick={() => switchVoiceLang("en")}
                  className={`rounded-md px-2.5 py-1.5 transition-colors ${voiceLang === "en" ? "bg-emerald-400 text-black" : "text-zinc-400 hover:text-white"}`}
                >
                  English
                </button>
              </div>
              <audio
                ref={voiceRef}
                key={voiceLang}
                src={`/audio/connect-gate-${voiceLang}.mp3`}
                preload="none"
                onEnded={() => setVoicePlaying(false)}
                onPlay={() => setVoicePlaying(true)}
                onPause={() => setVoicePlaying(false)}
              />
            </div>

            <div className="mt-6">
              {phonesLoading && phones.length === 0 ? (
                <div className="flex items-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-4 py-6 text-sm text-zinc-500">
                  <RefreshCw className="h-4 w-4 animate-spin" />
                  Loading your WhatsApp number…
                </div>
              ) : phonesError && phones.length === 0 ? (
                <div className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-4">
                  <div className="text-sm font-semibold text-white">Couldn&apos;t load your number</div>
                  <div className="mt-1 text-xs text-zinc-500">{phonesError}</div>
                  <button
                    type="button"
                    onClick={() => void handleRefresh()}
                    className="mt-3 flex items-center gap-2 rounded-lg bg-white/5 px-3 py-2 text-xs font-medium text-zinc-300 hover:bg-white/10"
                  >
                    <RefreshCw className="h-3 w-3" />
                    Retry
                  </button>
                </div>
              ) : phones.length > 0 ? (
                <div className="max-w-md">
                  <PhoneCard
                    key={phones[0].id}
                    phone={phones[0]}
                    liveStatus={null}
                    liveStatusChecked={true}
                    liveStatusError={false}
                    onRefresh={handleRefresh}
                    onDeleted={() => void handleRefresh()}
                  />
                </div>
              ) : (
                <div className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-4">
                  <div className="text-sm font-semibold text-white">No WhatsApp number on file</div>
                  <p className="mt-1 text-xs leading-5 text-zinc-500">
                    This account has no registered WhatsApp number yet. Sign out and contact the
                    PropAI team so we can add your number.
                  </p>
                </div>
              )}
            </div>
          </div>

          {sample.length > 0 && (
            <div className="w-full max-w-sm rounded-2xl border border-white/10 bg-white/[0.03] p-5">
              <div className="text-sm font-semibold text-white">What you&apos;ll see after connecting</div>
              <p className="mt-1 text-[11px] leading-5 text-zinc-500">
                A sample of listings currently on PropAI. Full details and broker contacts unlock once your WhatsApp is connected.
              </p>
              <div className="mt-4 space-y-3">
                {sample.map((listing, index) => {
                  const price = formatSamplePrice(listing);
                  const listedOn = formatListedOn(listing.listed_on);
                  return (
                    <div key={index} className="rounded-xl border border-white/10 bg-white/[0.02] px-3.5 py-3">
                      <div className="truncate text-[13px] font-semibold text-zinc-100">
                        {listing.title || "Property listing"}
                      </div>
                      <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-zinc-500">
                        <span className="truncate">{listing.location || "Mumbai"}</span>
                        {price && <span className="shrink-0 font-semibold text-emerald-300">{price}</span>}
                      </div>
                      {listedOn && <div className="mt-1 text-[10px] text-zinc-600">Listed on {listedOn}</div>}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default ConnectGate;
