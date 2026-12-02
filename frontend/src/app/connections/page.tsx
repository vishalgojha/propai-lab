"use client";

export const dynamic = 'force-dynamic';

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Clock, Database, List, LogOut, MessageSquare, RefreshCw, Shield, Smartphone, AlertTriangle, Users, Zap, X, ChevronLeft, MoreVertical, User, Check, Hash, Play, Pause, Square, Search, Trash2 } from "lucide-react";
import { useAuth } from "@/lib/AuthProvider";
import { getPhones, getPhone, deletePhone, resetPhone, disconnectPhone, connectPhone, pairCodePhone, pairQRPhone, getPairCodePhoneStatus, fetchJSON, getRecentParsedMessages, refreshWhatsAppGroupDirectory, isLiveWhatsAppConnection, getOnboardingGroups, getGroupSelectionConfirmation, checkOnboardingGroup, optOutOnboardingGroup, deselectOnboardingGroup, selectOnboardingGroups, revokeCaptureConsent, CAPTURE_CONSENT_VERSION, getMarketRawSources, confirmMarketRawSources, startExtraction, pauseExtraction, stopExtraction, getCurrentOrg, getPhoneDirectory, addPhoneDirectory, removePhoneDirectory, type Phone, type WhatsAppStatus, type OnboardingGroup, type OnboardingGroupState, type PhoneDirectoryEntry, type MarketShareClass } from "@/lib/api";
import QRCode from "qrcode";
import { connectionHealth, connectionMetric, isNeverPairedPhone, phoneConnectionView } from "@/lib/connectionHealth";
import { buildRestorePayload, buildRestorePlan, buildSharingOutcomeMessage, PROPAI_INTERNAL_GROUP_PATTERN } from "./sharingOutcome";

type HealthStatus = "healthy" | "warning" | "error" | "checking";

type ConnectionSnapshot = {
  totalParsed?: number;
  totalListings?: number;
  totalRequirements?: number;
  totalBrokers?: number;
  rawTotal?: number;
  rawProcessed?: number;
  rawPending?: number;
  rawSuppressed?: number;
  eligiblePending?: number;
  extractionPct?: number;
  recentlyProcessed1h?: number;
};

const PAIRING_SESSION_WINDOW_SECONDS = 160;

function pairingWindowExpiry(result: {
  pairing_window_expires_at?: unknown;
  status?: { pairing_window_expires_at?: unknown };
}): string {
  const supplied = String(
    result?.pairing_window_expires_at || result?.status?.pairing_window_expires_at || ""
  ).trim();
  if (supplied && !Number.isNaN(new Date(supplied).getTime())) return supplied;
  // Compatibility for the short rollout window where the frontend may reach
  // an older ingestor. This is WhatsMeow's documented websocket limit, not a
  // claim about the pairing code's exact lifetime.
  return new Date(Date.now() + PAIRING_SESSION_WINDOW_SECONDS * 1000).toISOString();
}

function formatPairingCountdown(seconds: number): string {
  const bounded = Math.max(0, seconds);
  const minutes = Math.floor(bounded / 60);
  return `${minutes}:${String(bounded % 60).padStart(2, "0")}`;
}

function pairingSecondsUntil(expiresAt: string): number {
  return Math.max(0, Math.ceil((new Date(expiresAt).getTime() - Date.now()) / 1000));
}

type PairingFailureKind = "service" | "retry" | "other";

// Pairing refusals carry a machine code from the ingestor. Service-side codes
// are not caused by the user's phone or number and a reset cannot fix them, so
// say that instead of showing a bare red line next to a "Reset confirmed" note.
function classifyPairingFailure(code: string | null | undefined): PairingFailureKind {
  const value = String(code || "").trim();
  if (value === "lock_held_by_this_process") return "retry";
  if (["lock_held", "db_timeout", "device_lookup_failed", "start_failed"].includes(value)) return "service";
  return "other";
}

function connectionSnapshotKey(userId: string) {
  if (typeof window === "undefined" || !userId) return "";
  const tenant = window.localStorage.getItem("propai_active_tenant") || "default";
  return `propai_connection_snapshot:${userId}:${tenant}`;
}

function readConnectionSnapshot(userId: string): ConnectionSnapshot {
  const key = connectionSnapshotKey(userId);
  if (!key) return {};
  try {
    const snapshot = JSON.parse(window.localStorage.getItem(key) || "{}") as ConnectionSnapshot & { phones?: unknown };
    if ("phones" in snapshot) {
      delete snapshot.phones;
      window.localStorage.setItem(key, JSON.stringify(snapshot));
    }
    return snapshot;
  } catch {
    return {};
  }
}

function writeConnectionSnapshot(userId: string, patch: ConnectionSnapshot) {
  const key = connectionSnapshotKey(userId);
  if (!key) return;
  const current = readConnectionSnapshot(userId);
  window.localStorage.setItem(key, JSON.stringify({ ...current, ...patch }));
}

function StatusDot({ status }: { status: HealthStatus }) {
  const colors = { checking: "bg-zinc-500 animate-pulse", healthy: "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.85)] animate-pulse", warning: "bg-amber-300", error: "bg-red-400" };
  return <span aria-label={status === "healthy" ? "Connected" : status} className={`w-2 h-2 rounded-full ${colors[status]} shrink-0`} />;
}

function StatBox({ icon, label, value, status }: { icon: React.ReactNode; label: string; value: string; status?: HealthStatus }) {
  return (
    <div className="flex items-center gap-3 p-3">
      <div className="flex h-8 w-8 items-center justify-center shrink-0">
        {icon}
      </div>
      <div className="flex-1 min-w-0">
        <div className="text-xs text-zinc-500 uppercase tracking-wider">{label}</div>
        <div className="mt-0.5 flex items-center gap-2">
          <span className="text-sm font-bold text-white break-words">{value}</span>
          {status && <StatusDot status={status} />}
        </div>
      </div>
    </div>
  );
}

function HealthRow({ label, status, detail }: { label: string; status: HealthStatus; detail: string }) {
  const labels = { checking: "Checking", healthy: "Healthy", warning: "Warning", error: "Error" };
  const colors = { checking: "text-zinc-500", healthy: "text-zinc-200", warning: "text-zinc-400", error: "text-red-400" };
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 py-2 border-b border-white/[0.04] last:border-0">
      <span className="text-xs text-zinc-400">{label}</span>
      <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
        <span className="min-w-0 text-right text-xs text-zinc-500 break-words">{detail}</span>
        <span className={`text-xs font-semibold ${colors[status]}`}>{labels[status]}</span>
        <StatusDot status={status} />
      </div>
    </div>
  );
}

function ActivityItem({ icon, text, time }: { icon: React.ReactNode; text: string; time: string }) {
  return (
    <div className="flex items-start gap-3 py-2">
      <div className="mt-0.5 flex h-6 w-6 items-center justify-center">{icon}</div>
      <div className="flex-1 min-w-0">
        <div className="text-xs text-zinc-300">{text}</div>
        <div className="text-[11px] text-zinc-600">{time}</div>
      </div>
    </div>
  );
}

function LoadingDots() {
  const [dots, setDots] = useState("");
  useEffect(() => {
    const interval = setInterval(() => setDots((d) => (d.length >= 3 ? "" : d + ".")), 500);
    return () => clearInterval(interval);
  }, []);
  return <span>{dots}</span>;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="overflow-hidden rounded-xl border border-white/10">
      <div className="px-4 py-2 border-b border-white/10">
        <h3 className="text-xs font-bold text-white uppercase tracking-wider">{title}</h3>
      </div>
      <div className="px-4 py-2">{children}</div>
    </div>
  );
}

function ActionButton({ icon, label, onClick, variant, disabled }: { icon: React.ReactNode; label: string; onClick: () => void; variant?: "primary" | "danger" | "default"; disabled?: boolean }) {
  const styles = {
    primary: "border border-white bg-white text-black hover:bg-zinc-200",
    danger: "border border-white/10 bg-transparent text-zinc-400 hover:border-red-500/40 hover:text-red-300",
    default: "border border-white/10 bg-transparent text-zinc-300 hover:bg-white/5 hover:text-white",
  };
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={`flex min-h-[40px] items-center justify-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${styles[variant || "default"]}`}
    >
      {icon}
      {label}
    </button>
  );
}

function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

function formatTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  const now = Date.now();
  const diff = now - d.getTime();
  if (diff < 60000) return "Just now";
  if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`;
  if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`;
  return d.toLocaleDateString();
}

function formatParsedTimestamp(iso: string | null): string {
  if (!iso) return "Time unavailable";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Time unavailable";
  return d.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

function formatPhone(p: string) {
  if (!p) return "—";
  if (p.startsWith("+")) return p;
  const digits = p.replace(/\D/g, "");
  if (digits.length === 12) return `+${digits.slice(0, 2)} ${digits.slice(2)}`;
  if (digits.length === 10) return `+91 ${digits}`;
  return `+${digits}`;
}

function isPlaceholderPhone(phoneNumber?: string | null) {
  if (!phoneNumber) return true;
  const text = phoneNumber.trim();
  if (!text) return true;
  if (text.startsWith("Unpaired")) return true;
  const digits = text.replace(/\D/g, "");
  if (digits.length === 10 && digits.startsWith("0")) return true;
  if (digits.length === 10 && /^0+$/.test(digits)) return true;
  return digits.length < 10;
}

function normalizePhoneDigits(value?: string | null) {
  return (value || "").replace(/\D/g, "");
}

function isConnectedPhone(status: Pick<Phone, "connected" | "connection_state">) {
  return Boolean(
    status.connected ||
    status.connection_state === "open" ||
    status.connection_state === "connected"
  );
}

function whatsappGroupDisplayName(group: Pick<OnboardingGroup, "group_name">): string {
  const name = String(group.group_name || "").trim();
  if (!name || /@g\.us$/i.test(name) || /^\d{12,}$/.test(name)) {
    return "Unnamed WhatsApp group";
  }
  return name;
}

// Keep in sync with broker_market_policy.py. Deliberately NOT matched: bare
// "home" (home chefs/bakers false positives), "proptech" (industry event and
// founder groups are not listing groups), brand/product names.
const REAL_ESTATE_GROUP_NAME_PATTERN = /\b(real\s*estate|realty|realtors?|estates?|acres?|properties|property|builders?|broker(?:s|age)?|flats?|apartments?|housing|rera|rent(als?)?|lease|sale|commercial|residential|industrial|shops?|offices?|warehouses?|land|plots?|inventory|construction|development|bhk|homes)\b/i;

// PropAI/Propi product groups (the workspace's own product groups) are never
// pre-checked in a sharing restore; the broker ticks them explicitly if wanted.

const NON_PROPERTY_GROUP_NAME_HINTS: Array<{ pattern: RegExp; topic: string }> = [
  { pattern: /\b(family|families|relatives|cousins?|friends?|personal)\b/i, topic: "personal or family" },
  { pattern: /\b(hare\s*krishna|bhajan|bhakti|kirtan|satsang|temple|mandir|church|mosque|prayer|katha)\b/i, topic: "religious or devotional" },
  { pattern: /\b(school|college|classmates?|students?|tuition|alumni|batchmates?)\b/i, topic: "school or college" },
  { pattern: /\b(cricket|football|badminton|sports?|gaming|gamers?)\b/i, topic: "sports or gaming" },
  { pattern: /\b(good\s*morning|gm\s*(?:wishes|messages)|daily\s*wishes|festival\s*wishes)\b/i, topic: "greetings or wishes" },
  { pattern: /\b(singles|socialise|socialising|socialize|socializing)\b/i, topic: "social or dating" },
  { pattern: /\b(jamming|music)\b/i, topic: "music" },
  { pattern: /\b(catering|tiffin)\b/i, topic: "food or catering" },
  { pattern: /\b(healing|yoga|meditation)\b/i, topic: "health or wellness" },
];

function whatsappGroupTopicHint(group: Pick<OnboardingGroup, "group_name">): string | null {
  const name = String(group.group_name || "").trim();
  if (!name || REAL_ESTATE_GROUP_NAME_PATTERN.test(name)) return null;
  const hint = NON_PROPERTY_GROUP_NAME_HINTS.find(({ pattern }) => pattern.test(name));
  return hint ? hint.topic : null;
}

function matchesLiveStatus(phone: Phone, status: WhatsAppStatus | null) {
  if (!status || !isLiveWhatsAppConnection(status)) return false;
  const liveDigits = normalizePhoneDigits(status.phone);
  if (!liveDigits) return false;
  const candidateDigits = [
    phone.phone_number_live,
    phone.phone_number,
    phone.display_name,
    phone.instance_name,
  ]
    .map(normalizePhoneDigits)
    .filter(Boolean);
  return candidateDigits.includes(liveDigits);
}

function PhoneCard({
  phone,
  liveStatus,
  onRefresh,
  onDeleted,
  liveStatusChecked,
  liveStatusError,
}: {
  phone: Phone;
  liveStatus: WhatsAppStatus | null;
  liveStatusChecked: boolean;
  liveStatusError: boolean;
  onRefresh: () => Promise<void> | void;
  onDeleted: (phoneId: number) => void;
}) {
  const [actionLoading, setActionLoading] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showMenu, setShowMenu] = useState(false);
  const [showResetDialog, setShowResetDialog] = useState(false);
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);
  const [showPairCodeDialog, setShowPairCodeDialog] = useState(false);
  const [resetReceipt, setResetReceipt] = useState<string | null>(null);
  const [resetWarning, setResetWarning] = useState<string | null>(null);
  const [pairCodeInput, setPairCodeInput] = useState("");
  const [pairCodeResult, setPairCodeResult] = useState<string | null>(null);
  const [pairCodePending, setPairCodePending] = useState(false);
  const [pairQrPending, setPairQrPending] = useState(false);
  const [pairQrStartedAt, setPairQrStartedAt] = useState<number | null>(null);
  const [pairQrValue, setPairQrValue] = useState<string | null>(null);
  const [pairQrDataUrl, setPairQrDataUrl] = useState<string | null>(null);
  const [pairQrExpiresAt, setPairQrExpiresAt] = useState<string | null>(null);
  const [pairQrSecondsRemaining, setPairQrSecondsRemaining] = useState(0);
  const [pairCodeExpiresAt, setPairCodeExpiresAt] = useState<string | null>(null);
  const [pairCodeSecondsRemaining, setPairCodeSecondsRemaining] = useState(0);
  const [pairingSucceeded, setPairingSucceeded] = useState(false);
  const [pairErrorCode, setPairErrorCode] = useState<string | null>(null);
  const [pairCodeCopied, setPairCodeCopied] = useState(false);
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (phone.qr_available && phone.qr) {
      QRCode.toDataURL(phone.qr, { width: 200, margin: 1, color: { dark: "#ffffff", light: "#18181b" } })
        .then(setQrDataUrl)
        .catch(() => setQrDataUrl(null));
    } else {
      setQrDataUrl(null);
    }
  }, [phone.qr_available, phone.qr]);

  useEffect(() => {
    if (!pairQrValue) {
      setPairQrDataUrl(null);
      return;
    }
    let cancelled = false;
    QRCode.toDataURL(pairQrValue, {
      width: 240,
      margin: 2,
      color: { dark: "#111827", light: "#ffffff" },
    }).then((dataUrl) => {
      if (!cancelled) setPairQrDataUrl(dataUrl);
    }).catch(() => {
      if (!cancelled) setPairQrDataUrl(null);
    });
    return () => { cancelled = true; };
  }, [pairQrValue]);

  const handleAction = async (action: string) => {
    setActionLoading(action);
    setActionMessage(null);
    setActionError(null);
    try {
      if (action === "disconnect") await disconnectPhone(phone.id);
      else if (action === "connect") await connectPhone(phone.id);
      else if (action === "reset") await resetPhone(phone.id);
      else if (action === "delete") {
        const result = await deletePhone(phone.id);
        if (!result.ok) throw new Error("Phone could not be removed");
        onDeleted(phone.id);
      }
      else if (action === "pair-code") {
        // A connection has one canonical WhatsApp number. Keeping this value
        // fixed avoids accidentally issuing a pairing code for a mistyped or
        // stale live-status number. A reset connection uses its authenticated
        // workspace directory number as the editable starting value.
        setPairCodeInput(normalizePhoneDigits(
          isPlaceholderPhone(phone.phone_number)
            ? phone.registered_phone_number
            : phone.phone_number
        ));
        setPairCodeResult(null);
        setPairCodePending(false);
        setPairCodeExpiresAt(null);
        setPairingSucceeded(false);
        setPairCodeCopied(false);
        setResetReceipt(null);
        setShowPairCodeDialog(true);
        setActionLoading(null);
        return;
      }
      else await onRefresh();
      if (action !== "pair-code") {
        setActionMessage(
          action === "delete"
            ? "Phone removed"
            : action === "reset"
              ? "Session cleared. Pair this phone again using QR or a linking code."
              : action === "connect"
                ? "Reconnect requested. Checking WhatsApp status…"
                : "Phone disconnected"
        );
      }
      await onRefresh();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : `${action} failed`);
      // A cached card may refer to a connection already removed server-side.
      // Refresh even after a failed action so stale phones disappear.
      await onRefresh();
    } finally {
      setActionLoading(null);
    }
  };

  const handlePairCodeSubmit = async () => {
    if (pairCodeInput.length < 10) return;
    setActionLoading("pair-code");
    setActionError(null);
    setPairErrorCode(null);
    try {
      // Pair-code owns session setup. Starting QR/connect immediately before it
      // races two WhatsApp pairing modes and causes intermittent 502 responses.
      const result = await pairCodePhone(phone.id, pairCodeInput);
      const code = result.pairing_code || result.code || result.status?.pairing_code;
      if (code) {
        const expiresAt = pairingWindowExpiry(result);
        setPairCodeResult(code);
        setPairCodeExpiresAt(expiresAt);
        setPairCodeSecondsRemaining(pairingSecondsUntil(expiresAt));
      } else if (result.state === "generating") {
        setPairCodePending(true);
      } else {
        throw new Error(result.note || result.error || "WhatsApp did not start pairing-code generation");
      }
    } catch (error) {
      const msg = error instanceof Error ? error.message : "Pair code request failed";
      // Preserve the backend/ingestor detail. A blanket 502 rewrite previously
      // hid actionable causes such as a releasing session lock, authentication
      // mismatch, or a database timeout behind an incorrect "backend down"
      // message.
      setActionError(msg);
    } finally {
      setActionLoading(null);
    }
  };

  const handlePairQrStart = async () => {
    setActionLoading("pair-qr");
    setActionError(null);
    setPairCodeResult(null);
    setPairCodePending(false);
    setPairCodeExpiresAt(null);
    setPairQrValue(null);
    setPairQrStartedAt(Date.now());
    const qrExpiresAt = new Date(Date.now() + PAIRING_SESSION_WINDOW_SECONDS * 1000).toISOString();
    setPairQrExpiresAt(qrExpiresAt);
    setPairQrSecondsRemaining(pairingSecondsUntil(qrExpiresAt));
    setPairQrPending(false);
    setShowPairCodeDialog(true);
    try {
      await pairQRPhone(phone.id);
      setPairQrPending(true);
    } catch (error) {
      setPairQrPending(false);
      setPairQrStartedAt(null);
      setActionError(error instanceof Error ? error.message : "Could not start QR pairing");
    } finally {
      setActionLoading(null);
    }
  };

  useEffect(() => {
    if (!pairQrPending || !showPairCodeDialog || pairingSucceeded || !pairQrStartedAt) return;
    let cancelled = false;
    const poll = async () => {
      try {
        const result = await getPhone(phone.id);
        if (cancelled) return;
        const state = String(result.connection_state || "").toLowerCase();
        if (result.connected || ["open", "connected"].includes(state)) {
          setPairQrPending(false);
          setPairingSucceeded(true);
          setActionError(null);
          setActionMessage("WhatsApp paired successfully.");
          await onRefresh();
          return;
        }
        const qr = String(result.qr || "").trim();
        if (qr) setPairQrValue(qr);
        const pairingError = String(result.pairing_error || "").trim();
        if (pairingError || state === "pairing_error") {
          setPairQrPending(false);
          setPairQrStartedAt(null);
          setActionError(pairingError || "WhatsApp could not prepare a QR code. Try the linking-code option.");
          return;
        }
        if (Date.now() - pairQrStartedAt > PAIRING_SESSION_WINDOW_SECONDS * 1000) {
          setPairQrPending(false);
          setPairQrStartedAt(null);
          setPairQrExpiresAt(null);
          setPairQrSecondsRemaining(0);
          setActionError("WhatsApp is taking too long to prepare a QR code. Try the linking-code option; do not reset the session.");
        }
      } catch {
        if (!cancelled && Date.now() - pairQrStartedAt > PAIRING_SESSION_WINDOW_SECONDS * 1000) {
          setPairQrPending(false);
          setPairQrStartedAt(null);
          setPairQrExpiresAt(null);
          setPairQrSecondsRemaining(0);
          setActionError("Could not read QR pairing status. Try the linking-code option.");
        }
      }
    };
    void poll();
    const interval = window.setInterval(() => void poll(), 2_000);
    return () => { cancelled = true; window.clearInterval(interval); };
  }, [pairQrPending, pairQrStartedAt, showPairCodeDialog, pairingSucceeded, phone.id, onRefresh]);

  useEffect(() => {
    if (!pairQrExpiresAt || !showPairCodeDialog || pairingSucceeded) return;
    const updateCountdown = () => {
      const remaining = pairingSecondsUntil(pairQrExpiresAt);
      setPairQrSecondsRemaining(remaining);
      if (remaining === 0 && pairQrPending) {
        setPairQrPending(false);
        setPairQrStartedAt(null);
        setActionError("This QR session expired. Close this window and request one fresh QR code.");
      }
    };
    updateCountdown();
    const interval = window.setInterval(updateCountdown, 1_000);
    return () => window.clearInterval(interval);
  }, [pairQrExpiresAt, pairQrPending, showPairCodeDialog, pairingSucceeded]);

  useEffect(() => {
    if ((!pairCodePending && !pairCodeResult) || !showPairCodeDialog || pairingSucceeded) return;
    let cancelled = false;
    const startedAt = Date.now();
    const poll = async () => {
      try {
        const result = await getPairCodePhoneStatus(phone.id);
        const code = result.pairing_code || result.code || result.status?.pairing_code;
        if (cancelled) return;
        const state = String(result.state || result.connection_state || result.status?.connection_state || "").toLowerCase();
        const connected = Boolean(result.connected || result.status?.connected || ["open", "connected"].includes(state));
        if (connected) {
          setPairCodeResult(null);
          setPairCodeExpiresAt(null);
          setPairCodePending(false);
          setPairingSucceeded(true);
          setActionError(null);
          setActionMessage("WhatsApp paired successfully.");
          await onRefresh();
          return;
        }
        if (code) {
          const expiresAt = pairCodeExpiresAt || pairingWindowExpiry(result);
          setPairCodeResult(code);
          setPairCodeExpiresAt(expiresAt);
          setPairCodeSecondsRemaining(pairingSecondsUntil(expiresAt));
          setPairCodePending(false);
          return;
        }
        const pairingError = String(result.pairing_error || result.status?.pairing_error || "").trim();
        if (pairingError || ["error", "pairing_error", "not_started"].includes(String(result.state || ""))) {
          setPairErrorCode(String(result.pairing_error_code || result.status?.pairing_error_code || "") || null);
          setActionError(pairingError || "WhatsApp did not start pairing. Wait a minute, then request one new code.");
          setPairCodePending(false);
          return;
        }
        if (Date.now() - startedAt > 70_000) {
          setActionError("WhatsApp is taking too long to generate a code. Do not reset the session; close this window and try one new code later.");
          setPairCodePending(false);
        }
      } catch {
        // A short API or proxy blip must not discard an in-progress WhatsApp
        // pairing session. Keep polling until the bounded generation window.
        if (!cancelled && Date.now() - startedAt > 70_000) {
          setActionError("Could not read pairing status. Please try again.");
          setPairCodePending(false);
        }
      }
    };
    void poll();
    const interval = window.setInterval(() => void poll(), 2_000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [pairCodePending, pairCodeResult, pairCodeExpiresAt, pairingSucceeded, showPairCodeDialog, phone.id, onRefresh]);

  useEffect(() => {
    if (!pairCodeResult || !pairCodeExpiresAt || !showPairCodeDialog) return;
    const updateCountdown = () => {
      const remaining = pairingSecondsUntil(pairCodeExpiresAt);
      setPairCodeSecondsRemaining(remaining);
      if (remaining === 0) {
        setPairCodeResult(null);
        setPairCodeExpiresAt(null);
        setActionError("The pairing session closed. Request one new code to try again.");
      }
    };
    updateCountdown();
    const interval = window.setInterval(updateCountdown, 1_000);
    return () => window.clearInterval(interval);
  }, [pairCodeResult, pairCodeExpiresAt, showPairCodeDialog]);

  useEffect(() => {
    if (!pairingSucceeded) return;
    const timeout = window.setTimeout(() => {
      setShowPairCodeDialog(false);
      setPairingSucceeded(false);
      setPairCodeInput("");
      setResetReceipt(null);
      setResetWarning(null);
    }, 1_800);
    return () => window.clearTimeout(timeout);
  }, [pairingSucceeded]);

  const handleResetAndRepair = async () => {
    setActionLoading("reset");
    setActionMessage(null);
    setActionError(null);
    try {
      const receipt = await resetPhone(phone.id);
      let resetAt = receipt.reset_at || "";
      const resetWarning = receipt.remote_unlink_warning || null;
      if (receipt.accepted && receipt.pairing_required !== true) {
        const deadline = Date.now() + 70_000;
        while (Date.now() < deadline) {
          await new Promise((resolve) => window.setTimeout(resolve, 2_000));
          const snapshot = await getPhones(false, 8_000);
          const updated = (snapshot.phones || []).find((candidate) => candidate.id === phone.id);
          if (updated && isPlaceholderPhone(updated.phone_number)) {
            resetAt = new Date().toISOString();
            break;
          }
        }
      }
      if (!resetAt && receipt.pairing_required !== true) {
        throw new Error("Reset is still processing. Wait a moment, then try again.");
      }
      setShowResetDialog(false);
      // Reset clears the linked-device session, not the owner's saved phone
      // directory entry. Prefill that registered number for the fresh pairing
      // attempt while keeping the field editable.
      setPairCodeInput(normalizePhoneDigits(phone.registered_phone_number));
      setPairCodePending(false);
      setPairCodeExpiresAt(null);
      setPairingSucceeded(false);
      setShowPairCodeDialog(true);
      setResetReceipt(resetAt);
      setResetWarning(resetWarning);
      setActionMessage(receipt.message || "Saved WhatsApp session cleared. Pair again using QR or a linking code.");
      await onRefresh();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not reset the WhatsApp session");
      await onRefresh();
    } finally {
      setActionLoading(null);
    }
  };

  // Keep the card's truth identical to the page summary: both derive from the
  // shared connection model. A stored row is last-known state only; a fresh
  // "Connected" requires live probe confirmation, a definitive offline probe
  // always supersedes the stored row, and a failed/unknown probe can only
  // show "Last known connected".
  const view = phoneConnectionView({
    storedConnected: isConnectedPhone(phone),
    placeholder: isPlaceholderPhone(phone.phone_number) || isNeverPairedPhone(phone),
    matchesProbe: matchesLiveStatus(phone, liveStatus),
    status: liveStatus,
    checked: liveStatusChecked,
    error: liveStatusError,
  });
  const isConnected = view === "connected";
  const statusAvailable = view !== "unavailable";
  // An unpaired connection has no canonical WhatsApp account yet. Never use a
  // transient ingestor status value as its identity: that can belong to a
  // stale device/session and makes the card appear to have selected a random
  // account number. A live number becomes displayable only after pairing.
  const canonicalPhone = phone.phone_number;
  const phoneDisplay = isPlaceholderPhone(canonicalPhone)
    ? canonicalPhone
    : (phone.phone_number_live || canonicalPhone);
  const isUnpaired = view === "unpaired";
  // A reset response arrives before the parent refresh finishes. Keep this
  // field editable during that short window even if the old prop is still
  // present, so the user can never be trapped with a stale phone identity.
  const pairingPhoneEditable = isPlaceholderPhone(phone.phone_number) || Boolean(resetReceipt);
  const statusLabel =
    view === "connected"
      ? "Connected"
      : view === "checking"
        ? "Checking…"
        : view === "pairing"
          ? "Reconnecting"
          : view === "last-known"
            ? "Last known connected"
            : view === "unavailable"
              ? "Service unavailable"
              : "Disconnected";
  const health: HealthStatus =
    view === "connected" ? "healthy" : view === "checking" ? "checking" : view === "disconnected" ? "error" : "warning";
  // Pairing is offered only where a session genuinely needs (re)linking:
  // unpaired placeholders, unavailable-with-no-stored-session, or a
  // definitively offline connection. A last-known session with unknown live
  // truth gets Check status, not an asserted relink: re-pairing can replace a
  // session that may still be alive. While the first probe is in flight,
  // neither connected controls nor the pairing panel show.
  const canPair = view === "unpaired" || view === "unavailable";

  const closePairCodeDialog = () => {
    setShowPairCodeDialog(false);
    setPairCodeResult(null);
    setPairCodePending(false);
    setPairCodeExpiresAt(null);
    setPairCodeSecondsRemaining(0);
    setPairingSucceeded(false);
    setPairCodeCopied(false);
    setPairErrorCode(null);
    setPairQrPending(false);
    setPairQrStartedAt(null);
    setPairQrValue(null);
    setPairQrDataUrl(null);
    setPairCodeInput("");
    setResetReceipt(null);
    setResetWarning(null);
  };

  // Close menu on outside click
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setShowMenu(false);
      }
    }
    if (showMenu) {
      document.addEventListener("mousedown", handleClickOutside);
      return () => document.removeEventListener("mousedown", handleClickOutside);
    }
  }, [showMenu]);

  return (
    <div className={`whatsapp-connection-card w-full rounded-xl border border-white/10 p-4 ${!isConnected ? "whatsapp-connection-card-disconnected" : ""}`}>
      {/* Row 1: Avatar + Name + Phone + Status dot */}
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-full border border-white/10 bg-white/[0.03] shrink-0">
          <User className="h-4 w-4 text-zinc-300" />
        </div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm font-bold text-white break-words">
              {isUnpaired ? "New Phone" : (phone.instance_name || formatPhone(phoneDisplay))}
            </span>
            <StatusDot status={health} />
          </div>
          {!isUnpaired && phone.instance_name && (
            <div className="text-xs text-zinc-500 truncate">{formatPhone(phoneDisplay)}</div>
          )}
          {isUnpaired && (
            <div className="text-xs text-zinc-500">
              {(phone.registered_phone_number || (!isPlaceholderPhone(phone.phone_number) ? phone.phone_number : ""))
                ? `Ready to pair ${formatPhone(phone.registered_phone_number || phone.phone_number)}`
                : "Enter the WhatsApp number to pair"}
            </div>
          )}
          {!statusAvailable && phone.live_status_error && (
            <div className="text-xs text-amber-300">Live status check unavailable; using the last confirmed state.</div>
          )}
          {qrDataUrl && !isConnected && (
            <div className="mt-3 flex flex-col items-center gap-1.5">
              <img src={qrDataUrl} alt="WhatsApp QR code" className="w-32 h-32 rounded-lg" />
              <span className="text-[10px] text-zinc-500">Or scan QR with WhatsApp</span>
            </div>
          )}
        </div>
        {/* ⋮ Menu */}
        <div className="relative" ref={menuRef}>
          <button
            onClick={() => setShowMenu(!showMenu)}
            className="flex h-10 w-10 items-center justify-center rounded-lg hover:bg-white/10 transition-colors"
            aria-label="Open WhatsApp connection details"
            aria-expanded={showMenu}
            aria-haspopup="menu"
          >
            <MoreVertical className="h-4 w-4 text-zinc-400" />
          </button>
          {showMenu && (
            <div className="absolute right-0 top-full mt-1 w-56 rounded-xl border border-white/10 bg-zinc-900 shadow-popover z-50 overflow-hidden">
              <div className="px-3 py-2 border-b border-white/10">
                <div className="text-xs font-semibold text-white">Connection Status</div>
                <div className="flex items-center gap-2 mt-1">
                  <StatusDot status={health} />
                  <span className="text-xs text-zinc-300">{statusLabel}</span>
                </div>
              </div>
              <div className="px-3 py-2 border-b border-white/10">
                <div className="text-xs text-zinc-500">Account Number</div>
                <div className="text-xs text-white font-medium">{isPlaceholderPhone(phoneDisplay) ? "Not paired" : formatPhone(phoneDisplay)}</div>
              </div>
              <div className="px-3 py-2 border-b border-white/10">
                <div className="text-xs text-zinc-500">Last Active</div>
                <div className="text-xs text-white font-medium">{formatTime(phone.last_message_at)}</div>
              </div>
              <div className="px-3 py-2 border-b border-white/10">
                <div className="text-xs text-zinc-500">Connected Since</div>
                <div className="text-xs text-white font-medium">{phone.connected_since ? formatTime(phone.connected_since) : "—"}</div>
              </div>
              <div className="px-3 py-2 border-b border-white/10">
                <div className="flex items-center justify-between">
                  <span className="text-xs text-zinc-500">Messages</span>
                  <span className="text-xs text-white font-medium">{phone.total_messages_received ? phone.total_messages_received.toLocaleString() : "Not reported"}</span>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {view !== "connected" && view !== "checking" && view !== "last-known" && (
        <div className="whatsapp-pairing-panel mt-4 rounded-xl border p-4">
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-emerald-400/25 bg-emerald-500/10">
              <Smartphone className="h-4 w-4 text-emerald-300" />
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold text-white">Connect PropAI to WhatsApp</div>
              <p className="mt-1 text-xs leading-5 text-zinc-400">
                Easiest: tap Scan QR code and scan it from WhatsApp on your phone. No QR option on your screen? Use the linking code instead. Your session stays linked after you close this browser.
              </p>
            </div>
          </div>
          <div className="mt-4 grid gap-2 text-[11px] text-zinc-300 sm:grid-cols-3">
            <div className="whatsapp-pairing-step rounded-lg border px-3 py-2.5"><span className="mr-1.5 font-mono text-emerald-300">1</span>Open WhatsApp</div>
            <div className="whatsapp-pairing-step rounded-lg border px-3 py-2.5"><span className="mr-1.5 font-mono text-emerald-300">2</span>Open Linked devices</div>
            <div className="whatsapp-pairing-step rounded-lg border px-3 py-2.5"><span className="mr-1.5 font-mono text-emerald-300">3</span>Tap Link a device, then scan the QR (or choose Link with phone number for a code)</div>
          </div>
        </div>
      )}

      {/* QR and phone-link code are two supported ways to pair this connection. */}
      <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:flex lg:flex-wrap lg:items-center lg:justify-end">
        {isConnected ? (
          <button
            onClick={() => handleAction("disconnect")}
            disabled={actionLoading !== null}
            className="flex h-11 w-11 items-center justify-center rounded-lg border border-white/10 bg-white/[0.03] transition-colors hover:bg-white/10 disabled:opacity-50"
            title="Disconnect"
            aria-label="Disconnect WhatsApp"
          >
            {actionLoading === "disconnect" ? (
              <div className="h-4 w-4 animate-spin rounded-full border-2 border-zinc-500 border-t-white" />
            ) : (
              <LogOut className="h-4 w-4 text-zinc-300" />
            )}
          </button>
        ) : view === "disconnected" || view === "pairing" ? (
          <button
            onClick={() => handleAction("connect")}
            disabled={actionLoading !== null}
            className="whatsapp-reconnect-action flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-emerald-400 px-3 text-xs font-semibold text-black transition-colors hover:bg-emerald-300 disabled:opacity-50 lg:w-auto"
            title="Reconnect this saved WhatsApp session"
          >
            {actionLoading === "connect" ? (
              <div className="h-4 w-4 animate-spin rounded-full border-2 border-emerald-700 border-t-black" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            Reconnect WhatsApp
          </button>
        ) : canPair ? (
          <>
            <button
              onClick={() => void handlePairQrStart()}
              disabled={actionLoading !== null}
              className="whatsapp-pairing-primary flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-white px-3 text-xs font-semibold text-black transition-colors hover:bg-zinc-200 disabled:opacity-50 lg:w-auto"
            >
              {actionLoading === "pair-qr" ? <div className="h-4 w-4 animate-spin rounded-full border-2 border-zinc-500 border-t-white" /> : <Smartphone className="h-4 w-4" />}
              Scan QR code
            </button>
            <button
              onClick={() => handleAction("pair-code")}
              disabled={actionLoading !== null}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-white/10 px-3 text-xs font-semibold text-zinc-200 transition-colors hover:bg-white/10 disabled:opacity-50 lg:w-auto"
            >
              <Hash className="h-4 w-4" />
              Use linking code instead
            </button>
          </>
        ) : (
          <button
            onClick={() => void onRefresh()}
            disabled={actionLoading !== null}
            className="flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-white/10 px-3 text-xs font-semibold text-zinc-300 transition-colors hover:bg-white/10 disabled:opacity-50 lg:w-auto"
            title="Refresh the WhatsApp connection status"
          >
            <RefreshCw className="h-4 w-4" />
            Check status
          </button>
        )}
        <button
          type="button"
          onClick={() => setShowResetDialog(true)}
          disabled={actionLoading !== null}
          className="whatsapp-reset-action flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-amber-400/30 px-3 text-xs font-semibold text-amber-200 transition-colors hover:bg-amber-400/10 disabled:opacity-50 lg:w-auto"
          title="Clear the saved WhatsApp session, then pair it again"
        >
          <RefreshCw className="h-4 w-4" />
          Reset &amp; re-pair
        </button>
        <button
          type="button"
          onClick={() => setShowDeleteDialog(true)}
          disabled={actionLoading !== null}
          className="flex h-11 items-center justify-center gap-2 rounded-lg border border-red-500/25 px-3 text-xs font-semibold text-red-300 transition-colors hover:bg-red-500/10 disabled:opacity-50 lg:w-auto"
          title="Remove this WhatsApp connection from the workspace"
        >
          <Trash2 className="h-4 w-4" />
          Remove
        </button>
      </div>

      {/* Row 3: Stat chips inline */}
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <span
          className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-xs text-zinc-300"
          title="WhatsApp messages captured from this connection"
        >
          <List className="h-3 w-3 text-zinc-400" />
          {phone.total_messages_received ? `${phone.total_messages_received.toLocaleString()} messages` : "Message count not reported"}
        </span>
        <span className="inline-flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.03] px-2.5 py-1 text-xs text-zinc-300">
          <Users className="h-3 w-3 text-zinc-400" />
          {phone.instance_name || "Unknown"}
        </span>
        {isConnected && (
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs text-emerald-300">
            <Check className="h-3 w-3" />
            Active
          </span>
        )}
      </div>

      <div className="whatsapp-connection-recovery mt-3 rounded-lg border border-white/10 bg-white/[0.02] px-3 py-2 text-[11px] leading-5 text-zinc-400">
        <span className="font-semibold text-zinc-300">Recovery guide:</span>{" "}
        use <span className="font-semibold text-zinc-200">Reconnect WhatsApp</span> for a normal offline connection. Use <span className="font-semibold text-amber-200">Reset &amp; re-pair</span> only if reconnect fails or you see “active on another ingestor”—it clears the saved session and requires pairing again.
      </div>

      {/* Action feedback */}
      {actionMessage && <p className="text-xs text-zinc-300 mt-2">{actionMessage}</p>}
      {actionError && <p className="text-xs text-red-400 mt-2">{actionError}</p>}

      {showResetDialog && (
        <div className="workspace-modal-backdrop fixed inset-0 z-50 flex items-center justify-center backdrop-blur-sm p-4" onClick={() => setShowResetDialog(false)}>
          <div className="w-full max-w-sm rounded-xl border border-white/10 bg-zinc-900 shadow-xl" onClick={(event) => event.stopPropagation()}>
            <div className="flex items-center gap-3 border-b border-white/10 px-5 py-4">
              <AlertTriangle className="h-5 w-5 text-amber-300" />
              <div className="text-sm font-semibold text-white">Reset WhatsApp session?</div>
              <button onClick={() => setShowResetDialog(false)} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close"><X className="h-4 w-4" /></button>
            </div>
            <div className="space-y-3 px-5 py-4 text-xs leading-5 text-zinc-400">
              <p>This is a recovery action for a stuck, expired, or conflicting WhatsApp session. It signs PropAI out as a linked device; your phone&apos;s chats are not deleted.</p>
              <div className="rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2.5">
                <div className="font-semibold text-zinc-200">What happens next</div>
                <ol className="mt-1.5 list-decimal space-y-1 pl-4">
                  <li>PropAI clears the saved session and device mapping.</li>
                  <li>Choose <span className="font-semibold text-zinc-200">Scan QR code</span> or <span className="font-semibold text-zinc-200">Use linking code</span>, then finish in WhatsApp.</li>
                  <li>On your phone: WhatsApp → Settings → Linked devices → Link a device → Link with phone number instead.</li>
                  <li>Enter the code shown by PropAI before it expires.</li>
                </ol>
              </div>
              <p className="text-amber-200">Use reset only when reconnecting does not work or the app says the session is active on another ingestor. For a normal offline connection, use Reconnect WhatsApp first.</p>
            </div>
            <div className="flex justify-end gap-2 border-t border-white/10 px-5 py-3">
              <button onClick={() => setShowResetDialog(false)} disabled={actionLoading === "reset"} className="px-3 py-1.5 text-xs text-zinc-400 hover:text-white disabled:opacity-50">Cancel</button>
              <button onClick={handleResetAndRepair} disabled={actionLoading === "reset"} className="rounded-lg bg-amber-400 px-3 py-1.5 text-xs font-semibold text-black hover:bg-amber-300 disabled:opacity-50">
                {actionLoading === "reset" ? "Resetting…" : "Reset & continue"}
              </button>
            </div>
          </div>
        </div>
      )}

      {showDeleteDialog && (
        <div className="workspace-modal-backdrop fixed inset-0 z-50 flex items-center justify-center backdrop-blur-sm p-4" onClick={() => setShowDeleteDialog(false)}>
          <div className="w-full max-w-sm rounded-xl border border-red-500/20 bg-zinc-900 shadow-xl" onClick={(event) => event.stopPropagation()}>
            <div className="flex items-center gap-3 border-b border-white/10 px-5 py-4">
              <Trash2 className="h-5 w-5 text-red-300" />
              <div className="text-sm font-semibold text-white">Remove WhatsApp connection?</div>
              <button onClick={() => setShowDeleteDialog(false)} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close"><X className="h-4 w-4" /></button>
            </div>
            <div className="space-y-3 px-5 py-4 text-xs leading-5 text-zinc-400">
              <p>This removes <span className="font-semibold text-zinc-200">{formatPhone(phoneDisplay)}</span> from this workspace and signs PropAI out as its linked device.</p>
              <p>Previously imported WhatsApp messages and market records are retained. To use this number again, add and pair it as a new connection.</p>
            </div>
            <div className="flex justify-end gap-2 border-t border-white/10 px-5 py-3">
              <button onClick={() => setShowDeleteDialog(false)} disabled={actionLoading === "delete"} className="px-3 py-1.5 text-xs text-zinc-400 hover:text-white disabled:opacity-50">Cancel</button>
              <button
                onClick={() => void handleAction("delete")}
                disabled={actionLoading === "delete"}
                className="rounded-lg bg-red-500 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-400 disabled:opacity-50"
              >
                {actionLoading === "delete" ? "Removing…" : "Remove connection"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Pair Code Dialog */}
      {showPairCodeDialog && (
        <div className="workspace-modal-backdrop fixed inset-0 z-50 flex items-center justify-center backdrop-blur-sm p-4" onClick={closePairCodeDialog}>
          <div className="w-full max-w-sm rounded-xl bg-zinc-900 border border-white/10 shadow-xl" onClick={(e) => e.stopPropagation()}>
            {pairingSucceeded ? (
              <div className="px-5 py-8 text-center">
                <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full border border-emerald-400/30 bg-emerald-500/10">
                  <Check className="h-6 w-6 text-emerald-400" />
                </div>
                <div className="mt-3 text-sm font-semibold text-white">WhatsApp paired successfully</div>
                <p className="mt-1 text-xs text-zinc-400">The connection is active. This window will close automatically.</p>
              </div>
            ) : (pairQrPending || pairQrStartedAt || pairQrValue) ? (
              <>
                <div className="flex items-center gap-3 px-5 py-4 border-b border-white/10">
                  {pairQrPending && !pairQrValue ? <RefreshCw className="h-5 w-5 animate-spin text-emerald-400" /> : <Smartphone className="h-5 w-5 text-emerald-400" />}
                  <div>
                    <div className="text-sm font-semibold text-white">{pairQrValue ? "Scan QR code with WhatsApp" : "Preparing QR code"}</div>
                    <div className="mt-0.5 text-[11px] text-zinc-500">Link this phone number to PropAI</div>
                  </div>
                  <button onClick={closePairCodeDialog} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close QR pairing dialog"><X className="h-4 w-4" /></button>
                </div>
                <div className="px-5 py-5 text-center">
                  {pairQrDataUrl ? (
                    <img src={pairQrDataUrl} alt="WhatsApp linking QR code" className="mx-auto h-60 w-60 rounded-lg bg-white p-2" />
                  ) : (
                    <div className="mx-auto flex h-60 w-60 items-center justify-center rounded-lg border border-white/10 bg-white/[0.03] text-xs text-zinc-400">Waiting for WhatsApp…</div>
                  )}
                  <div className="mt-4 rounded-lg border border-emerald-500/20 bg-emerald-500/[0.06] px-3 py-2.5 text-left text-xs leading-5 text-emerald-100">
                    <div className="font-semibold text-white">On your phone</div>
                    <div>WhatsApp → Settings → Linked devices → Link a device, then scan the QR currently shown here.</div>
                  </div>
                  <p className="mt-2 text-[11px] leading-5 text-zinc-500">Use only one method at a time. Scan the latest QR before this session expires in <span className="font-mono text-zinc-300">{formatPairingCountdown(pairQrSecondsRemaining)}</span>. Do not click Reconnect WhatsApp while pairing.</p>
                  <p className="mt-2 text-[11px] leading-5 text-zinc-500">If linking fails, remove an old linked device from WhatsApp and try one fresh QR code.</p>
                  {actionError && <p className="mt-3 text-xs text-red-400">{actionError}</p>}
                </div>
                <div className="flex justify-between gap-2 px-5 py-3 border-t border-white/10">
                  <button onClick={() => { setPairQrPending(false); setPairQrStartedAt(null); setPairQrValue(null); setActionError(null); setPairCodeInput(normalizePhoneDigits(isPlaceholderPhone(phone.phone_number) ? phone.registered_phone_number : phone.phone_number)); }} className="px-3 py-1.5 text-xs text-zinc-400 hover:text-white">Use linking code instead</button>
                  <button onClick={closePairCodeDialog} className="px-3 py-1.5 text-xs text-zinc-400 hover:text-white">Cancel</button>
                </div>
              </>
            ) : !pairCodeResult && !pairCodePending ? (
              <>
                <div className="flex items-center gap-3 px-5 py-4 border-b border-white/10">
                  <Hash className="h-5 w-5 text-zinc-400" />
                  <div>
                    <div className="text-sm font-semibold text-white">{resetReceipt ? "Session cleared — pair again" : "Connect WhatsApp"}</div>
                    <div className="mt-0.5 text-[11px] text-zinc-500">Link this phone number to PropAI</div>
                  </div>
                  <button onClick={closePairCodeDialog} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close pairing dialog"><X className="h-4 w-4" /></button>
                </div>
                <div className="px-5 py-4 space-y-3">
                  {resetReceipt && (
                    <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs leading-5 text-emerald-200">
                      <div className="font-semibold">Reset confirmed</div>
                      <div>Saved credentials and device mapping were deleted at {formatTime(resetReceipt)}. This phone now needs to be paired again.</div>
                    </div>
                  )}
                  {resetWarning && (
                    <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs leading-5 text-amber-100">
                      <div className="font-semibold">Manual check needed</div>
                      <div>{resetWarning}</div>
                    </div>
                  )}
                  {actionError && classifyPairingFailure(pairErrorCode) !== "other" ? (
                    <div role="alert" className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs leading-5 text-amber-100">
                      <div className="font-semibold">
                        {classifyPairingFailure(pairErrorCode) === "retry" ? "Almost ready" : "Pairing can't start right now"}
                      </div>
                      <div>{actionError}</div>
                      <div className="mt-1 text-amber-200/80">
                        {classifyPairingFailure(pairErrorCode) === "retry"
                          ? "Tap Get linking code once more."
                          : "This is a PropAI service problem. Don't reset again; that won't fix it."}
                      </div>
                    </div>
                  ) : actionError ? (
                    <p className="text-xs text-red-400">{actionError}</p>
                  ) : null}
                  <p className="text-xs text-zinc-400">
                    {pairingPhoneEditable
                      ? "Enter the WhatsApp number to pair, including country code (for India, start with 91):"
                      : "Pairing this connection’s WhatsApp number:"}
                  </p>
                  <input
                    type="tel"
                    value={pairCodeInput}
                    onChange={(e) => {
                      if (pairingPhoneEditable) {
                        setPairCodeInput(e.target.value.replace(/[^0-9]/g, ""));
                      }
                    }}
                    readOnly={!pairingPhoneEditable}
                    aria-label="WhatsApp number being paired"
                    placeholder={pairingPhoneEditable ? "e.g. 919000000000" : undefined}
                    autoFocus={pairingPhoneEditable}
                    className={`w-full rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2.5 text-sm text-white placeholder:text-zinc-600 ${pairingPhoneEditable ? "focus:border-emerald-500/50 focus:outline-none" : "cursor-default"}`}
                    onKeyDown={(e) => { if (e.key === "Enter" && pairCodeInput.length >= 10) handlePairCodeSubmit(); }}
                  />
                  <p className="text-[11px] text-zinc-500">
                    {pairingPhoneEditable
                      ? "After selecting Get linking code, open WhatsApp → Settings → Linked devices → Link a device → Link with phone number instead."
                      : "To pair a different number, add it as a new phone first."}
                  </p>
                  <button type="button" onClick={() => void handlePairQrStart()} disabled={actionLoading !== null} className="text-xs text-emerald-300 underline underline-offset-2 hover:text-emerald-200 disabled:opacity-50">Prefer QR? Scan a code instead</button>
                </div>
                <div className="flex justify-end gap-2 px-5 py-3 border-t border-white/10">
                  <button onClick={closePairCodeDialog} className="px-3 py-1.5 text-xs text-zinc-400 hover:text-white">Cancel</button>
                  <button
                    onClick={handlePairCodeSubmit}
                    disabled={pairCodeInput.length < 10 || actionLoading === "pair-code"}
                    className="px-4 py-1.5 text-xs font-medium rounded-lg bg-emerald-500 text-white hover:bg-emerald-400 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {actionLoading === "pair-code" ? "Preparing…" : "Get linking code"}
                  </button>
                </div>
              </>
            ) : pairCodePending ? (
              <>
                <div className="flex items-center gap-3 px-5 py-4 border-b border-white/10">
                  <RefreshCw className="h-5 w-5 animate-spin text-emerald-400" />
                  <div className="text-sm font-semibold text-white">Generating pairing code</div>
                </div>
                <div className="px-5 py-6 text-center text-xs leading-5 text-zinc-400">
                  WhatsApp is preparing the code. This usually takes a few seconds; this window will update automatically. Do not reset or request another code while this is running.
                </div>
                <div className="flex justify-end px-5 py-3 border-t border-white/10">
                  <button onClick={closePairCodeDialog} className="px-3 py-1.5 text-xs text-zinc-400 hover:text-white">Cancel</button>
                </div>
              </>
            ) : (
              <>
                <div className="flex items-center gap-3 px-5 py-4 border-b border-white/10">
                  <Check className="h-5 w-5 text-emerald-400" />
                  <div className="text-sm font-semibold text-white">Pairing Code</div>
                  <button onClick={closePairCodeDialog} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close pairing code"><X className="h-4 w-4" /></button>
                </div>
                <div className="px-5 py-4 text-center space-y-3">
                  <div className="rounded-lg border border-emerald-400/20 bg-emerald-500/[0.06] px-3 py-2.5 text-left text-xs leading-5 text-emerald-100">
                    <span className="font-semibold text-white">On your phone:</span> WhatsApp → Settings → Linked devices → Link a device → <span className="font-semibold text-white">Link with phone number instead</span>.
                  </div>
                  <p className="text-[11px] leading-5 text-zinc-500">Enter this latest one-time code in WhatsApp before the countdown ends. Use only this method—do not click Reconnect WhatsApp or request another code while this one is active.</p>
                  <button
                    type="button"
                    onClick={() => {
                      if (!pairCodeResult) return;
                      if (!navigator.clipboard) return;
                      void navigator.clipboard.writeText(pairCodeResult).then(() => {
                        setPairCodeCopied(true);
                        window.setTimeout(() => setPairCodeCopied(false), 1800);
                      }).catch(() => undefined);
                    }}
                    className="w-full rounded-lg border border-white/10 bg-white/[0.03] py-3 text-2xl font-mono font-bold tracking-[0.3em] text-white hover:bg-white/[0.07]"
                    title="Copy linking code"
                  >
                    {pairCodeResult}
                  </button>
                  <div className="text-[11px] text-emerald-300">{pairCodeCopied ? "Code copied" : "Tap the code to copy"}</div>
                  <p className="text-[11px] text-zinc-500" aria-live="polite">
                    Pairing session closes in <span className="font-mono text-zinc-300">{formatPairingCountdown(pairCodeSecondsRemaining)}</span>
                  </p>
                  <p className="text-[11px] leading-5 text-zinc-500">If it fails, remove an old linked device from WhatsApp, close this window, and request one fresh code.</p>
                </div>
                <div className="flex justify-end px-5 py-3 border-t border-white/10">
                  <button onClick={closePairCodeDialog} className="px-3 py-1.5 text-xs text-zinc-400 hover:text-white">Done</button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function EmptyConnectionsHint({ onNumbersPage = false }: { onNumbersPage?: boolean }) {
  const router = useRouter();
  return (
    <div className="mb-8 rounded-xl border border-white/10 p-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-lg border border-white/10 bg-white/[0.03]">
          <Smartphone className="h-5 w-5 text-zinc-200" />
        </div>
        <div className="flex-1 min-w-0">
          <div className="text-sm font-bold text-white">No WhatsApp phones in this workspace yet</div>
          <p className="mt-1 text-xs text-zinc-500">
            {onNumbersPage
              ? "Add your first WhatsApp number below, then pair it here. You can connect up to 3 numbers per workspace."
              : "Add the WhatsApp numbers your brokers use from the My Numbers tab (3 numbers per workspace). Pairing and syncing live here."}
          </p>
        </div>
        {!onNumbersPage && (
          <button
            type="button"
            onClick={() => router.push("/whatsapp?tab=numbers")}
            className="flex h-10 items-center gap-2 self-start rounded-lg border border-white bg-white px-4 py-2.5 text-xs font-semibold text-black hover:bg-zinc-200 transition-colors shrink-0"
          >
            Open My Numbers
          </button>
        )}
      </div>
    </div>
  );
}

type MarketSharingState = {
  available: boolean;
  loadError: boolean;
  consentVersion: string;
  consentText: string;
  activeJids: Set<string>;
  revokedJids: Set<string>;
  shareClassByJid: Record<string, MarketShareClass>;
  shareTopicByJid: Record<string, string>;
};

const EMPTY_MARKET_SHARING: MarketSharingState = {
  available: false,
  loadError: false,
  consentVersion: "",
  consentText: "",
  activeJids: new Set<string>(),
  revokedJids: new Set<string>(),
  shareClassByJid: {},
  shareTopicByJid: {},
};

function OnboardingGroupPanel({ phone, liveStatus, onRefresh }: { phone: Phone; liveStatus: WhatsAppStatus | null; onRefresh: () => Promise<void> | void; }) {
  // The group directory is persisted independently of the live socket. A
  // paired phone may be temporarily disconnected or have an unavailable
  // status probe; that must not hide the extraction controls.
  const hasPairingIdentity = !isPlaceholderPhone(phone.phone_number) || !isPlaceholderPhone(phone.phone_number_live);
  const [data, setData] = useState<OnboardingGroupState | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [activeGroup, setActiveGroup] = useState<string | null>(null);
  const [activeControl, setActiveControl] = useState<"start" | "pause" | "stop" | null>(null);
  const [stopConfirmationOpen, setStopConfirmationOpen] = useState(false);
  const [selectionConfirmationOpen, setSelectionConfirmationOpen] = useState(false);
  const [refreshingDirectory, setRefreshingDirectory] = useState(false);
  const [groupQuery, setGroupQuery] = useState("");
  const [groupSort, setGroupSort] = useState<"participants_desc" | "participants_asc" | "recent" | "name">("participants_desc");
  const [selectedGroups, setSelectedGroups] = useState<Set<string>>(new Set());
  const [savingSelection, setSavingSelection] = useState(false);
  const [checkingGroup, setCheckingGroup] = useState<string | null>(null);
  const [marketSharing, setMarketSharing] = useState<MarketSharingState>(EMPTY_MARKET_SHARING);
  const [sharingError, setSharingError] = useState<string | null>(null);
  const [pendingSharing, setPendingSharing] = useState<{ jids: string[]; allowUnclear: string[] } | null>(null);
  const [restoreOpen, setRestoreOpen] = useState(false);
  const [restoreChecked, setRestoreChecked] = useState<Set<string>>(new Set());
  const [includedUnclear, setIncludedUnclear] = useState<Set<string>>(new Set());
  const [savingSharing, setSavingSharing] = useState(false);

  const loadMarketSharing = useCallback(async (): Promise<MarketSharingState> => {
    try {
      const state = await getMarketRawSources(phone.id);
      const shareClassByJid: Record<string, MarketShareClass> = {};
      const shareTopicByJid: Record<string, string> = {};
      for (const row of [...(state.groups || []), ...(state.active_sources || []), ...(state.revoked_sources || [])]) {
        if (row.share_class) shareClassByJid[row.group_jid] = row.share_class;
        if (row.share_class_topic) shareTopicByJid[row.group_jid] = row.share_class_topic;
      }
      const snapshot: MarketSharingState = {
        available: true,
        loadError: false,
        consentVersion: state.consent_version,
        consentText: state.consent_text,
        activeJids: new Set((state.active_sources || []).map((s) => s.group_jid)),
        revokedJids: new Set((state.revoked_sources || []).map((s) => s.group_jid)),
        shareClassByJid,
        shareTopicByJid,
      };
      setMarketSharing(snapshot);
      return snapshot;
    } catch {
      // Sharing controls hidden when the feature is unavailable; nothing changes.
      // loadError marks a failed read so the confirm path can say so honestly
      // instead of letting the confirmation read as if sharing happened.
      const failed: MarketSharingState = { ...EMPTY_MARKET_SHARING, loadError: true };
      setMarketSharing(failed);
      return failed;
    }
  }, [phone.id]);

  const confirmSharing = useCallback(async (jids: string[], allowUnclear: string[] = [], stateOverride?: MarketSharingState): Promise<{ ok: boolean; state: MarketSharingState; beforeActive: Set<string>; attempted: string[] }> => {
    const ms = stateOverride ?? marketSharing;
    const beforeActive = new Set(ms.activeJids);
    if (!ms.available || jids.length === 0) return { ok: true, state: ms, beforeActive, attempted: [] };
    setSavingSharing(true);
    setSharingError(null);
    try {
      await confirmMarketRawSources(phone.id, jids, ms.consentVersion, allowUnclear);
      setPendingSharing(null);
      const state = await loadMarketSharing();
      return { ok: true, state, beforeActive, attempted: jids };
    } catch {
      // Never claim sharing from intent. Status below reads actual consent rows.
      setPendingSharing({ jids, allowUnclear });
      setSharingError("Selection is confirmed, but sharing could not be enabled for the requested groups. Groups already shared stay shared, and the status below shows the recorded state. Retry sends your explicit confirmation again for the same groups.");
      // Best-effort refresh so the visible status is the recorded state, not a guess.
      const state = await loadMarketSharing();
      return { ok: false, state, beforeActive, attempted: jids };
    } finally {
      setSavingSharing(false);
    }
  }, [loadMarketSharing, marketSharing, phone.id]);

  // Sharing set for a confirmation: property groups are in by default,
  // unclear names only with the broker's explicit per-group include, and
  // non-property groups never. Unknown jids are held out (the API rejects
  // anything outside the group directory anyway).
  const computeSharingSet = useCallback((jids: Iterable<string>, shareClassByJid: Record<string, MarketShareClass>): { shareable: string[]; allowUnclear: string[] } => {
    const shareable: string[] = [];
    const allowUnclear: string[] = [];
    for (const jid of jids) {
      const cls = shareClassByJid[jid];
      if (cls === "non_property") continue;
      if (cls === "property") shareable.push(jid);
      else if (includedUnclear.has(jid)) { shareable.push(jid); allowUnclear.push(jid); }
    }
    return { shareable, allowUnclear };
  }, [includedUnclear]);

  // Run the sharing confirmation and report its VERIFIED outcome: counts come
  // from the reloaded server state, never from the attempted set, so a
  // re-confirm of already-shared groups reads as the no-op it is and the
  // remaining unshared groups are named with their real state (paused vs
  // never shared) and review path.
  const runSharingOutcome = useCallback(async (confirmed: Iterable<string>, baseMessage: string) => {
    const confirmedJids = Array.from(confirmed);
    // Always read fresh sharing state here. Computing from a snapshot that is
    // still loading silently skipped sharing after a fast confirm, leaving
    // property groups unshared while the page read as confirmed.
    const fresh = await loadMarketSharing();
    if (!fresh.available) {
      if (fresh.loadError) {
        setMessage(`${baseMessage} Sharing status could not be loaded, so selected property groups are NOT shared yet. Reload the page; a sharing prompt appears if any selected property group is still unshared.`);
      }
      return;
    }
    const sharingSet = computeSharingSet(confirmedJids, fresh.shareClassByJid);
    if (sharingSet.shareable.length === 0) {
      setMessage(`${baseMessage} No clearly property-named groups were selected, so nothing is shared. Other groups stay private.`);
      return;
    }
    const result = await confirmSharing(sharingSet.shareable, sharingSet.allowUnclear, fresh);
    if (!result.ok) {
      // The amber notice with the retry button is shown; keep the headline
      // honest too so a failed share never reads as a completed confirmation.
      setMessage(`${baseMessage} Sharing is NOT on yet; use the retry below to enable it for the selected property groups.`);
      return;
    }
    if (!result.state.available) {
      setMessage(`${baseMessage} Sharing confirmation was recorded; reload the page to see the updated sharing status.`);
      return;
    }
    setMessage(`${baseMessage} ${buildSharingOutcomeMessage({ confirmedJids, attemptedShared: result.attempted, beforeActive: result.beforeActive, afterActive: result.state.activeJids, afterRevoked: result.state.revokedJids, afterShareClassByJid: result.state.shareClassByJid })}`);
  }, [computeSharingSet, confirmSharing, loadMarketSharing]);

  // Restore flow for paused (previously consented) groups: the broker reviews
  // the paused list, unticks any group, and confirms once. Property-named
  // groups restore directly; unclear names go with allow_unclear because the
  // broker just explicitly confirmed them again here. Non-property groups are
  // never listed, and groups never consented before have no paused state, so
  // they only ever enter through the per-group include in the selection dialog.
  // Default ticks mirror the standing sharing semantics: paused PROPERTY-named
  // groups (shared by default anyway) are pre-ticked; paused UNCLEAR names and
  // PropAI/Propi product groups start unticked and need an explicit per-group
  // tick here, same as the per-group include in the selection dialog.
  const openRestore = useCallback(() => {
    const nameByJid = new Map((data?.groups ?? []).map((group) => [group.group_jid, whatsappGroupDisplayName(group)]));
    const plan = buildRestorePlan({ selectedJids: selectedGroups, revokedJids: marketSharing.revokedJids, shareClassByJid: marketSharing.shareClassByJid, nameByJid });
    setRestoreChecked(new Set(plan.preTicked));
    setRestoreOpen(true);
  }, [data, marketSharing, selectedGroups]);

  const confirmRestore = useCallback(async () => {
    const { groupJids, allowUnclear } = buildRestorePayload(Array.from(restoreChecked), marketSharing.shareClassByJid);
    setRestoreOpen(false);
    if (groupJids.length === 0) return;
    const result = await confirmSharing(groupJids, allowUnclear);
    if (result.ok && result.state.available) {
      setMessage(buildSharingOutcomeMessage({ confirmedJids: Array.from(selectedGroups), attemptedShared: result.attempted, beforeActive: result.beforeActive, afterActive: result.state.activeJids, afterRevoked: result.state.revokedJids, afterShareClassByJid: result.state.shareClassByJid }));
    }
  }, [confirmSharing, marketSharing.shareClassByJid, restoreChecked, selectedGroups]);

  const applyDirectorySelection = useCallback((next: OnboardingGroupState) => {
    const selectable = (next.groups || []).filter((group) => group.selectable !== false && !group.opted_out);
    const persisted = selectable.filter((group) => group.connected);
    // Existing confirmed choices are authoritative after a reload. Only a
    // workspace with no persisted choices gets the initial all-eligible draft.
    setSelectedGroups(new Set((persisted.length ? persisted : selectable).map((group) => group.group_jid)));
  }, []);

  const loadGroups = useCallback(async (): Promise<boolean> => {
    if (!hasPairingIdentity) return false;
    setLoading(true);
    try {
      const next = await getOnboardingGroups(phone.id);
      setData(next);
      applyDirectorySelection(next);
      setError(null);
      void Promise.resolve(loadMarketSharing()).catch(() => undefined);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load group onboarding data.");
      return false;
    } finally {
      setLoading(false);
    }
  }, [applyDirectorySelection, hasPairingIdentity, loadMarketSharing, phone.id]);

  const toggleGroupSelection = (group: OnboardingGroup) => {
    if (group.selectable === false || savingSelection) return;
    setSelectedGroups((current) => {
      const next = new Set(current);
      if (next.has(group.group_jid)) next.delete(group.group_jid);
      else if (data?.unlimited || data?.cap == null || next.size < data.cap) next.add(group.group_jid);
      return next;
    });
  };

  const includeAllEligibleGroups = () => {
    if (savingSelection || !data) return;
    const eligible = (data.groups || []).filter((group) => group.selectable !== false);
    setSelectedGroups(new Set(eligible.map((group) => group.group_jid)));
    setMessage(`All ${eligible.length} eligible groups are ready. Confirm once above to include them.`);
    setError(null);
  };

  // One-tap helper: ticks only property-looking groups (by name class), never
  // product groups. It only stages ticks; nothing is saved until the broker
  // presses Confirm and then Allow.
  const selectPropertyGroups = () => {
    if (savingSelection || !data) return;
    const picks = (data.groups || []).filter((group) =>
      group.selectable !== false && !group.opted_out
      && marketSharing.shareClassByJid[group.group_jid] === "property"
      && !PROPAI_INTERNAL_GROUP_PATTERN.test(whatsappGroupDisplayName(group))
      && !whatsappGroupTopicHint(group));
    const cap = data.unlimited || data.cap == null ? picks.length : data.cap;
    const chosen = picks.slice(0, cap);
    setSelectedGroups(new Set(chosen.map((group) => group.group_jid)));
    setMessage(chosen.length
      ? `${chosen.length} property-looking group${chosen.length === 1 ? " is" : "s are"} ticked. Untick any you do not want, then press Confirm. Nothing is saved until you confirm.`
      : "No groups were recognised as property groups by name. Tick the groups you want yourself.");
    setError(null);
  };

  const handleCheckGroup = async (group: OnboardingGroup) => {
    if (checkingGroup) return;
    setCheckingGroup(group.group_jid);
    setError(null);
    try {
      const result = await checkOnboardingGroup(phone.id, group.group_jid);
      setData((current) => current ? {
        ...current,
        groups: current.groups.map((item) => item.group_jid === group.group_jid
          ? {
              ...item,
              ...result.group,
              overlap_score: result.overlap_score,
              overlap_sample_count: result.sample_count,
              overlap_shared_count: result.shared_count,
              overlap_status: result.high_overlap
                ? "high_overlap"
                : result.sample_count > 0 && result.overlap_score >= 0.30
                  ? "moderate_overlap"
                  : result.sample_count > 0
                    ? "new_reach"
                    : "unknown",
              selection_reason: result.high_overlap
                ? "High sender overlap with PropAI's known broker network; likely duplicate reach"
                : result.sample_count > 0 && result.overlap_score >= 0.30
                  ? "Some sender overlap with PropAI's known broker network"
                  : result.sample_count > 0
                    ? "Likely new broker reach for this workspace"
                    : "No sender sample available yet; capture a few messages before judging reach",
            }
          : item),
      } : current);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not check sender overlap for this group.");
    } finally {
      setCheckingGroup(null);
    }
  };

  const handleConfirmSelection = async () => {
    if (!data) return;
    if (data.cap != null && selectedGroups.size > data.cap) {
      setError(`Select at most ${data.cap} groups.`);
      return;
    }
    setSavingSelection(true);
    setError(null);
    setMessage(null);
    const selectedJids = Array.from(selectedGroups);
    const requestId = crypto.randomUUID();
    try {
      // This handler only runs from the "Allow saving group messages"
      // dialog, whose Allow button is the capture-consent acknowledgement.
      // Bind that ack to the receipt so the capture gate can tell an
      // informed Allow apart from a selection saved by an older client.
      const result = await selectOnboardingGroups(phone.id, selectedJids, requestId, { version: CAPTURE_CONSENT_VERSION, confirmed: true });
      // The response is authoritative. Update the local directory immediately
      // so a transient refresh failure cannot make a successful confirmation
      // look like an unsaved draft.
      const confirmed = new Set(result.selected_group_jids);
      setSelectedGroups(confirmed);
      setData((current) => current ? {
        ...current,
        selected_count: result.selected_count,
        selection_confirmation: result.selection_confirmation,
        capture_consent_active: true,
        groups: current.groups.map((group) => ({
          ...group,
          connected: confirmed.has(group.group_jid),
        })),
      } : current);
      const refreshed = await loadGroups();
      setSelectedGroups(confirmed);
      const baseMessage = !refreshed
        ? "Selection saved and confirmed. Group refresh is temporarily unavailable; the saved selection remains active."
        : "Capture is on. New messages from these groups will be saved for you and your assistant to search. Optional extraction is separate.";
      if (!refreshed) {
        setError(null);
      }
      setMessage(baseMessage);
      await runSharingOutcome(confirmed, baseMessage);
      void Promise.resolve(onRefresh()).catch(() => undefined);
    } catch (err) {
      // A lost HTTP response is not a failed transaction. Read only, never POST
      // again, and require this exact completed request plus exact group IDs.
      try {
        const receipt = await getGroupSelectionConfirmation(phone.id);
        const exact = receipt?.selected_group_jids.length === selectedJids.length
          && selectedJids.every((jid) => receipt?.selected_group_jids.includes(jid));
        if (receipt?.complete && receipt.request_id === requestId && exact) {
          setSelectedGroups(new Set(receipt.selected_group_jids));
          setData((current) => current ? {...current, selected_count: receipt.selected_group_jids.length, selection_confirmation: receipt, capture_consent_active: true, groups: current.groups.map((group) => ({...group, connected: receipt.selected_group_jids.includes(group.group_jid), opted_out: receipt.selected_group_jids.includes(group.group_jid) ? false : group.opted_out}))} : current);
          const receiptBaseMessage = "Capture is on. New messages from these groups will be saved for you and your assistant to search. Optional extraction is separate.";
          setMessage(receiptBaseMessage);
          setError(null);
          await runSharingOutcome(receipt.selected_group_jids, receiptBaseMessage);
        } else {
          setError("Could not verify this confirmation completed. Saved choices are shown below. Extraction has not been started.");
        }
      } catch {
        setError("Confirmation response was lost and readback is unavailable. Do not confirm again yet. Extraction has not been started.");
      }
    } finally {
      setSavingSelection(false);
    }
  };

  const requestSelectionConfirmation = () => {
    if (!data || savingSelection || activeControl !== null) return;
    if (data.cap != null && selectedGroups.size > data.cap) {
      setError(`Select at most ${data.cap} groups.`);
      return;
    }
    setIncludedUnclear(new Set());
    setSelectionConfirmationOpen(true);
  };

  useEffect(() => {
    setMessage(null);
    setError(null);
    void loadGroups();
  }, [loadGroups]);

  const handleDeselect = async (group: OnboardingGroup) => {
    const displayName = whatsappGroupDisplayName(group);
    setActiveGroup(group.group_jid);
    setError(null);
    setMessage(null);
    try {
      const result = await deselectOnboardingGroup(phone.id, group.group_jid);
      setSelectedGroups((current) => {
        const next = new Set(current);
        next.delete(group.group_jid);
        return next;
      });
      // Mirror the opt-out handler: make the persisted removal visible
      // immediately; a later refresh must not make a successful save look failed.
      setData((current) => current ? {
        ...current,
        ...result.cap,
        selected_count: Math.max(0, current.selected_count - (current.groups.find((item) => item.group_jid === group.group_jid)?.connected ? 1 : 0)),
        groups: current.groups.map((item) => item.group_jid === group.group_jid
          ? { ...item, connected: false }
          : item),
      } : current);
      setMessage(`Removed ${displayName} from the saved selection.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove the saved selection.");
    } finally {
      setActiveGroup(null);
    }
  };

  const handleOptOut = async (group: OnboardingGroup) => {
    const displayName = whatsappGroupDisplayName(group);
    setActiveGroup(group.group_jid);
    setError(null);
    setMessage(null);
    try {
      const result = await optOutOnboardingGroup(phone.id, group.group_jid, group.group_name);
      setSelectedGroups((current) => {
        const next = new Set(current);
        next.delete(group.group_jid);
        return next;
      });
      // Make the persisted action visible immediately. A directory/status
      // refresh is useful but must not make a successful save look failed.
      setData((current) => current ? {
        ...current,
        ...result.cap,
        groups: current.groups.map((item) => item.group_jid === group.group_jid
          ? { ...item, opted_out: true, connected: false }
          : item),
        opted_out_count: current.opted_out_count + (group.opted_out ? 0 : 1),
      } : current);
      setMessage(`Opted-out ${displayName}.`);
      void loadGroups().catch(() => undefined);
      void Promise.resolve(onRefresh()).catch(() => undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not opt-out the group.");
    } finally {
      setActiveGroup(null);
    }
  };

  const [revokingConsent, setRevokingConsent] = useState(false);
  const handleRevokeCaptureConsent = async () => {
    setRevokingConsent(true);
    setError(null);
    try {
      await revokeCaptureConsent(phone.id);
      setData((current) => current ? {...current, capture_consent_active: false} : current);
      setMessage("Saving is off. New group messages are no longer saved. Confirm your group selection again any time to turn it back on.");
    } catch {
      setError("Could not turn saving off. Please try again.");
    } finally {
      setRevokingConsent(false);
    }
  };

  const handleExtractionControl = async (action: "start" | "pause" | "stop") => {
    // Extraction always requires an explicit, persisted group choice. The
    // unlimited/admin override removes the count cap; it does not bypass
    // consent. Keep this guard here as well as on the button so an older
    // client or a state race cannot turn the API's 400 into a confusing UI
    // error.
    if (action === "start" && !selectionConfirmed) {
      setError("Select and confirm at least one WhatsApp group before starting extraction.");
      setMessage(null);
      return;
    }
    setActiveControl(action);
    setError(null);
    setMessage(null);
    try {
      const result = action === "start"
        ? await startExtraction(phone.id)
        : action === "pause"
          ? await pauseExtraction(phone.id)
          : await stopExtraction(phone.id);
      setMessage(result.message);
      await loadGroups();
      await onRefresh();
    } catch (err) {
      const detail = err instanceof Error ? err.message : "Could not update extraction state.";
      if (action === "start" && detail.toLowerCase().includes("select and confirm")) {
        setError(null);
        setMessage("Raw WhatsApp capture is already active. Extraction is optional for Instinct and MCP, so it was not started.");
      } else {
        setError(detail);
      }
    } finally {
      setActiveControl(null);
    }
  };

  const requestStop = () => {
    if (activeControl !== null || data?.extraction_status === "stopped") return;
    setStopConfirmationOpen(true);
  };

  const confirmStop = async () => {
    setStopConfirmationOpen(false);
    await handleExtractionControl("stop");
  };

  const handleRefreshDirectory = async () => {
    setRefreshingDirectory(true);
    setError(null);
    setMessage(null);
    try {
      await refreshWhatsAppGroupDirectory();
      setMessage("WhatsApp group sync requested. Waiting for the directory...");

      // The ingestor refresh is intentionally asynchronous. A single request
      // two seconds later races GetJoinedGroups and made healthy connections
      // look as if they had no groups. Poll the durable directory while the
      // ingestor retries its WhatsApp query (up to roughly 90 seconds).
      for (let attempt = 0; attempt < 30; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 3000));
        const next = await getOnboardingGroups(phone.id);
        if (next.groups?.length) {
          setData(next);
          applyDirectorySelection(next);
          setMessage("Group directory loaded.");
          await onRefresh();
          return;
        }
      }
      setMessage("WhatsApp is connected, but the group directory is still unavailable. Check the ingestor logs and try again.");
    } catch (err) {
      setMessage(null);
      setError(err instanceof Error ? err.message : "Could not request the WhatsApp group directory.");
    } finally {
      setRefreshingDirectory(false);
    }
  };

  const stageGroupForSelection = (group: OnboardingGroup) => {
    const displayName = whatsappGroupDisplayName(group);
    setError(null);
    setSelectedGroups((current) => new Set(current).add(group.group_jid));
    setData((current) => current ? {
      ...current,
      groups: current.groups.map((item) => item.group_jid === group.group_jid
        ? { ...item, opted_out: false, connected: true }
        : item),
    } : current);
    setMessage(`${displayName} is staged. Confirm the full group selection once above.`);
  };

  const filteredGroups = (data?.groups || []).filter((group) => {
    const query = groupQuery.trim().toLocaleLowerCase();
    if (!query) return true;
    return whatsappGroupDisplayName(group).toLocaleLowerCase().includes(query);
  });
  const sortedGroups = [...filteredGroups].sort((a, b) => {
    if (groupSort === "name") {
      return whatsappGroupDisplayName(a).localeCompare(whatsappGroupDisplayName(b), undefined, { sensitivity: "base" });
    }
    if (groupSort === "recent") {
      return String(b.last_message_at || "").localeCompare(String(a.last_message_at || ""));
    }
    const participantDelta = (Number(b.participants) || 0) - (Number(a.participants) || 0);
    if (groupSort === "participants_asc") return -participantDelta || whatsappGroupDisplayName(a).localeCompare(whatsappGroupDisplayName(b));
    return participantDelta || whatsappGroupDisplayName(a).localeCompare(whatsappGroupDisplayName(b));
  });
  const persistedSelectedJids = new Set(
    (data?.groups || [])
      .filter((group) => group.connected && !group.opted_out && group.selectable !== false)
      .map((group) => group.group_jid),
  );
  const persistedSelectedCount = data?.selected_count ?? persistedSelectedJids.size;
  const networkGroupCount = (data?.groups || []).filter((group) => group.network_owned).length;
  const hasUnpersistedSelection = (
    selectedGroups.size !== persistedSelectedJids.size
    || Array.from(selectedGroups).some((jid) => !persistedSelectedJids.has(jid))
  );
  const receipt = data?.selection_confirmation;
  const receiptMatches = receipt?.complete === true
    && receipt.selected_group_jids.length === persistedSelectedJids.size
    && receipt.selected_group_jids.every((jid) => persistedSelectedJids.has(jid));
  const selectionConfirmed = persistedSelectedCount > 0 && !hasUnpersistedSelection && receiptMatches;
  const captureConnected = isConnectedPhone(phone) || matchesLiveStatus(phone, liveStatus);
  // Server-reported mirror of the capture gate: groups are selected but no current consent receipt exists.
  const savingPaused = Boolean(data) && persistedSelectedCount > 0 && data?.capture_consent_active === false;

  if (!hasPairingIdentity) {
    return (
      <div className="rounded-xl border border-white/10 p-4">
        <div className="flex items-center gap-2">
          <Shield className="h-4 w-4 text-zinc-500" />
          <div className="text-sm font-semibold text-white">WhatsApp message processing</div>
        </div>
        <div className="mt-2 text-xs text-zinc-500">
          Pair this phone to capture new WhatsApp group messages. Private messages are not ingested; message extraction is controlled separately below.
        </div>
      </div>
    );
  }

  return (
    <div className="w-full">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-zinc-300" />
            <div className="text-sm font-semibold text-white">WhatsApp message processing</div>
          </div>
          <div className="mt-1 text-xs text-zinc-500">
            {phone.instance_name || formatPhone(phone.phone_number_live || phone.phone_number)} · {data ? `${data.opted_out_count} excluded from extraction` : "loading group settings"}
          </div>
        </div>
        {data && (
        <div className="rounded-md border border-white/10 bg-white/[0.03] px-3 py-1 text-[11px] text-zinc-300">
            {data.tier} tier{data.overridden ? " · override" : ""}
          </div>
        )}
      </div>

      {data && persistedSelectedCount > 0 && (
        <div className="mt-3 grid gap-1.5 text-[11px] sm:grid-cols-2" data-testid="capture-status">
          <div className="rounded-md border border-white/10 bg-white/[0.03] px-3 py-2 text-zinc-300">
            <span className="text-zinc-500">WhatsApp connection: </span>{captureConnected ? "Connected" : "Not connected"}
          </div>
          <div className={`flex items-center gap-2 rounded-md border px-3 py-2 ${savingPaused ? "border-amber-400/50 bg-amber-400/[0.08] text-amber-100" : "border-white/10 bg-white/[0.03] text-zinc-300"}`}>
            <span className="min-w-0 flex-1">
              <span className={savingPaused ? "text-amber-200/80" : "text-zinc-500"}>Saving group messages: </span>
              {savingPaused ? "OFF until you confirm your groups" : data?.capture_consent_active ? "On" : "Not confirmed yet"}
            </span>
            {data?.capture_consent_active && !savingPaused && (
              <button type="button" data-testid="turn-saving-off" onClick={() => void handleRevokeCaptureConsent()} disabled={revokingConsent} className="capture-toggle shrink-0 inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-[11px] font-semibold text-zinc-200 disabled:opacity-40">
                {revokingConsent ? "Turning off..." : "Turn off"}
              </button>
            )}
            {savingPaused && (
              <button type="button" data-testid="turn-saving-on" onClick={requestSelectionConfirmation} disabled={savingSelection || activeControl !== null} className="capture-toggle-on shrink-0 inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-[11px] font-semibold text-emerald-200 disabled:opacity-40">
                {savingSelection ? "Saving..." : "Turn on"}
              </button>
            )}
          </div>
        </div>
      )}
      {loading && <div className="mt-3 text-xs text-zinc-500">Loading group directory...</div>}
      {error && (
        <div className={`mt-3 text-xs ${data ? "text-amber-200" : "text-red-400"}`}>
          {error}
          {!data && !loading && (
            <button type="button" onClick={() => void loadGroups()} className="ml-2 rounded-md border border-red-400/30 px-2 py-0.5 text-[11px] font-semibold text-red-300 hover:bg-red-500/10">
              Try again
            </button>
          )}
        </div>
      )}
      {data && persistedSelectedCount > 0 && !receiptMatches && (
        <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-amber-200">
          <span>{savingPaused ? "New group messages are not being saved right now. Your group choices are kept, but saving stays off until you confirm them." : "Your group choices are saved, but capture is waiting for your confirmation."} Saved groups that are no longer in your WhatsApp directory are removed and marked opted out. Listings stay private to your workspace unless shared-market publication is separately enabled for your workspace.</span>
          <button type="button" onClick={requestSelectionConfirmation} disabled={activeControl !== null || savingSelection || hasUnpersistedSelection || (data.cap != null && selectedGroups.size > data.cap)} className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-3 py-1.5 text-[11px] font-semibold text-black hover:bg-amber-300 disabled:cursor-not-allowed disabled:opacity-40">
            <Check className="h-3 w-3" /> {savingSelection ? "Saving selection..." : "Confirm saved selection"}
          </button>
        </div>
      )}
      {message && <div className="mt-3 text-xs text-emerald-300">{message}</div>}
      {sharingError && (
        <div className="mt-3 rounded-lg border border-amber-400/30 bg-amber-500/[0.08] px-3 py-2 text-xs text-amber-200">
          {sharingError}
          {pendingSharing && (
            <button type="button" disabled={savingSharing} onClick={() => void confirmSharing(pendingSharing.jids, pendingSharing.allowUnclear).then((result) => {
              if (result.ok && result.state.available) {
                setMessage(buildSharingOutcomeMessage({ confirmedJids: Array.from(selectedGroups), attemptedShared: result.attempted, beforeActive: result.beforeActive, afterActive: result.state.activeJids, afterRevoked: result.state.revokedJids, afterShareClassByJid: result.state.shareClassByJid }));
              }
            })} className="ml-2 rounded-md border border-amber-400/40 px-2 py-0.5 font-semibold text-amber-100 hover:bg-amber-500/20 disabled:opacity-40">
              {savingSharing ? "Confirming..." : "Retry sharing confirmation"}
            </button>
          )}
        </div>
      )}
      {marketSharing.available && !sharingError && (() => {
        const pausedJids = Array.from(selectedGroups).filter((jid) => marketSharing.revokedJids.has(jid));
        if (pausedJids.length === 0) return null;
        const pausedProperty = pausedJids.filter((jid) => marketSharing.shareClassByJid[jid] === "property").length;
        const pausedNever = pausedJids.filter((jid) => marketSharing.shareClassByJid[jid] === "non_property").length;
        const activeSelected = Array.from(selectedGroups).filter((jid) => marketSharing.activeJids.has(jid)).length;
        return (
          <div className="mt-3 rounded-lg border border-amber-400/30 bg-amber-500/[0.08] px-3 py-2 text-xs text-amber-200">
            <p>Sharing paused for {pausedJids.length} of your {selectedGroups.size} selected group{selectedGroups.size === 1 ? "" : "s"} ({activeSelected} shared). Paused groups stay in your account; other brokers cannot search them until you confirm again.</p>
            <p className="mt-1">
              {pausedProperty > 0 && <>Re-confirming restores the {pausedProperty} property-named group{pausedProperty === 1 ? "" : "s"}. </>}
              {pausedNever > 0 && (pausedNever === 1 ? <>1 of the paused groups is not a property group and can never be shared.</> : <>{pausedNever} of the paused groups are not property groups and can never be shared.</>)}
            </p>
            <button type="button" onClick={openRestore} disabled={savingSelection || savingSharing} className="mt-1.5 rounded-md border border-amber-400/40 px-2 py-0.5 font-semibold text-amber-100 hover:bg-amber-500/20 disabled:opacity-40">
              {savingSharing ? "Confirming..." : "Review and restore sharing"}
            </button>
          </div>
        );
      })()}

      {data && (
        <ol className="mt-4 grid gap-2 text-[11px] sm:grid-cols-3" data-testid="groups-setup-steps" aria-label="Setup progress">
          {[
            { done: captureConnected, label: "1. WhatsApp connected", hint: captureConnected ? "Done" : "Connect your number first" },
            { done: selectedGroups.size > 0, label: "2. Tick your groups", hint: selectedGroups.size > 0 ? `${selectedGroups.size} ticked` : "Tick the groups you want PropAI to read" },
            { done: selectionConfirmed && !savingPaused, label: "3. Confirm and Allow", hint: selectionConfirmed && !savingPaused ? "Saving is on" : "Press Confirm, then Allow in the box that opens" },
          ].map((step) => (
            <li key={step.label} className={`rounded-lg border px-3 py-2 ${step.done ? "border-emerald-400/30 bg-emerald-500/[0.06] text-emerald-100" : "border-white/10 bg-white/[0.03] text-zinc-300"}`}>
              <div className="font-semibold">{step.done ? "✓ " : ""}{step.label}</div>
              <div className="mt-0.5 opacity-80">{step.hint}</div>
            </li>
          ))}
        </ol>
      )}

      <div className={`mt-4 rounded-lg border px-3 py-2.5 text-xs ${
        captureConnected && !savingPaused
          ? "border-emerald-400/25 bg-emerald-500/[0.05] text-emerald-100"
          : "border-amber-400/25 bg-amber-500/[0.05] text-amber-100"
      }`}>
        <div className="flex items-center gap-2 font-semibold">
          <MessageSquare className="h-3.5 w-3.5" />
          {savingPaused ? "WhatsApp connected · saving group messages is OFF" : `Live WhatsApp capture · ${captureConnected ? "Connected" : "Disconnected"}`}
        </div>
        <p className="mt-1 leading-5">
          {savingPaused
            ? "This phone is connected, but PropAI is not saving new group messages until you confirm your groups. Nothing is saved from unconfirmed groups, and messages that arrive while saving is off are not stored."
            : captureConnected
            ? "New messages from this phone’s confirmed groups are saved for chat search. Messages from other groups and private chats are never saved."
            : "Reconnect this phone to resume saving new group messages for chat search. Private messages are not captured."}
          {" "}Confirm your group choices below to start saving; you can change them or turn saving off at any time. Optional extraction is separate and does not import chat history.
        </p>
      </div>

      {data && !hasUnpersistedSelection && marketSharing.available && (() => {
        const unsharedProperty = Array.from(selectedGroups).filter((jid) => marketSharing.shareClassByJid[jid] === "property" && !marketSharing.activeJids.has(jid));
        if (persistedSelectedCount === 0 || unsharedProperty.length === 0) return null;
        return (
          <div className="mt-3 flex flex-col items-start gap-2 rounded-lg border border-sky-400/40 bg-sky-500/[0.08] px-3 py-2.5 sm:flex-row sm:items-center sm:gap-3" data-testid="share-property-groups">
            <span className="min-w-0 flex-1 text-xs leading-5 text-sky-100">
              {unsharedProperty.length} selected property group{unsharedProperty.length === 1 ? " is" : "s are"} not shared yet. Shared property groups contribute to PropAI's shared pool and benefit all users. Other groups stay private.
            </span>
            <button type="button" disabled={savingSharing || activeControl !== null} onClick={() => void confirmSharing(unsharedProperty, []).then((result) => { if (result.ok) setMessage(`Sharing is on for ${unsharedProperty.length} selected property group${unsharedProperty.length === 1 ? "" : "s"}.`); })} className="inline-flex items-center gap-1.5 rounded-lg bg-sky-400 px-3 py-1.5 text-[11px] font-semibold text-black hover:bg-sky-300 disabled:cursor-not-allowed disabled:opacity-40">
              <Check className="h-3 w-3" /> {savingSharing ? "Sharing..." : `Share ${unsharedProperty.length} property group${unsharedProperty.length === 1 ? "" : "s"}`}
            </button>
          </div>
        );
      })()}

      {data && hasUnpersistedSelection && (
        <div className="mt-3 flex flex-col items-start gap-2 rounded-lg border border-emerald-400/40 bg-emerald-500/[0.08] px-3 py-2.5 sm:flex-row sm:items-center sm:gap-3" data-testid="visible-confirm-selection">
          <span className="min-w-0 flex-1 text-xs leading-5 text-emerald-100">
            {selectedGroups.size} group{selectedGroups.size === 1 ? " is" : "s are"} checked but not confirmed yet. Nothing is saved until you confirm.
          </span>
          <button type="button" onClick={requestSelectionConfirmation} disabled={activeControl !== null || savingSelection || (data.cap != null && selectedGroups.size > data.cap)} className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-400 px-3 py-1.5 text-[11px] font-semibold text-black hover:bg-emerald-300 disabled:cursor-not-allowed disabled:opacity-40">
            <Check className="h-3 w-3" /> {savingSelection ? "Saving selection..." : `Confirm ${selectedGroups.size} group${selectedGroups.size === 1 ? "" : "s"}`}
          </button>
        </div>
      )}

      {data && (
        <details className="mt-4 border-y border-white/10 py-4">
          <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-3 [&::-webkit-details-marker]:hidden">
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-zinc-300">Optional extraction <span className="font-normal normal-case tracking-normal text-zinc-500">· not required for capture or search</span></div>
              <div className="mt-1 text-[11px] text-zinc-500">
                {data.extraction_status === "running"
                  ? "Extraction is set to running. While the extraction processor is active, queued messages are processed into listings and requirements."
                  : data.extraction_status === "paused"
                    ? (savingPaused ? "Extraction is paused. Queued messages are preserved; saving of new group messages is off until you confirm your groups." : "Extraction is paused. Queued messages are preserved; live capture continues.")
                    : savingPaused
                      ? "Extraction is stopped. Saving of new group messages is off until you confirm your groups; stored raw messages remain searchable."
                      : "Extraction is stopped. Capture continues while this phone is connected; stored raw messages remain searchable."}
              </div>
            </div>
            <span className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold ${
              data.extraction_status === "running"
                ? "border-emerald-400/30 bg-emerald-500/10 text-emerald-300"
                : data.extraction_status === "paused"
                  ? "border-amber-400/30 bg-amber-500/10 text-amber-300"
                  : "border-zinc-500/30 bg-zinc-500/10 text-zinc-300"
            }`}>
              {data.extraction_status === "running" ? "Running" : data.extraction_status === "paused" ? "Paused" : "Stopped"}
            </span>
          </summary>
          {persistedSelectedCount === 0 && !hasUnpersistedSelection && (
            <div className="mt-3 border-l-2 border-amber-400/50 bg-amber-400/[0.04] px-3 py-2 text-[11px] text-amber-200">
              Select and confirm at least one group to start saving. Optional extraction is separate. No group messages are saved until you confirm here.
            </div>
          )}
          {hasUnpersistedSelection && (
            <div className="mt-3 border-l-2 border-cyan-400/50 bg-cyan-400/[0.04] px-3 py-2 text-[11px] text-cyan-200">
              {selectedGroups.size} group{selectedGroups.size === 1 ? " is" : "s are"} checked locally. Confirm the selection above to start saving.
            </div>
          )}
          {selectionConfirmed && (
            <div className="mt-3 flex items-center gap-2 border-l-2 border-emerald-400/50 bg-emerald-400/[0.04] px-3 py-2 text-[11px] text-emerald-200">
              <Check className="h-3.5 w-3.5 shrink-0" />
              <span className="min-w-0 flex-1">{persistedSelectedCount} group{persistedSelectedCount === 1 ? " is" : "s are"} confirmed for saving. Optional extraction is separate.</span>
              {data?.capture_consent_active && (
                <button type="button" onClick={() => void handleRevokeCaptureConsent()} disabled={revokingConsent} className="shrink-0 rounded border border-white/15 px-2 py-1 text-[10px] font-semibold text-zinc-300 hover:bg-white/5 disabled:opacity-40">
                  {revokingConsent ? "Turning off..." : "Turn saving off"}
                </button>
              )}
            </div>
          )}
          {selectionConfirmed && data && data.capture_consent_active === false && (
            <div className="mt-3 border-l-2 border-amber-400/50 bg-amber-400/[0.06] px-3 py-2 text-[11px] text-amber-200">
              Saving is off, so new group messages are not being saved. Confirm your group selection to turn it back on.
            </div>
          )}
          {persistedSelectedCount > 0 && !hasUnpersistedSelection && !receiptMatches && (
            <div className="mt-3 flex flex-wrap items-center gap-3 rounded-lg border border-amber-400/40 bg-amber-500/[0.08] px-3 py-2.5">
              <div className="min-w-0 flex-1 text-[11px] leading-5 text-amber-100">
                {savingPaused ? "New group messages are not being saved right now. Confirm your groups to resume saving; extraction is separate." : "Confirm your groups above to start saving. You do not need to start extraction for capture or search."} Saved groups that are no longer in your WhatsApp directory are removed and marked opted out.
              </div>
              <button type="button" onClick={requestSelectionConfirmation} disabled={activeControl !== null || savingSelection || (data.cap != null && selectedGroups.size > data.cap)} className="inline-flex items-center gap-1.5 rounded-lg bg-amber-400 px-3 py-1.5 text-[11px] font-semibold text-black hover:bg-amber-300 disabled:cursor-not-allowed disabled:opacity-40">
                <Check className="h-3 w-3" /> {savingSelection ? "Saving selection..." : `Confirm ${persistedSelectedCount} saved group${persistedSelectedCount === 1 ? "" : "s"}`}
              </button>
            </div>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            {hasUnpersistedSelection && (
              <button type="button" onClick={requestSelectionConfirmation} disabled={activeControl !== null || savingSelection || (data.cap != null && selectedGroups.size > data.cap)} className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-400 px-3 py-1.5 text-[11px] font-semibold text-black hover:bg-emerald-300 disabled:cursor-not-allowed disabled:opacity-40">
                <Check className="h-3 w-3" /> {savingSelection ? "Saving selection..." : `Confirm ${selectedGroups.size} group${selectedGroups.size === 1 ? "" : "s"}`}
              </button>
            )}
            <button type="button" onClick={() => void handleExtractionControl("start")} disabled={activeControl !== null || savingSelection || hasUnpersistedSelection || data.extraction_status === "running" || !selectionConfirmed} title={!selectionConfirmed ? "Confirm your group selection before starting extraction" : undefined} className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/40 px-3 py-1.5 text-[11px] font-semibold text-emerald-300 hover:bg-emerald-500/10 disabled:cursor-not-allowed disabled:border-zinc-600/50 disabled:bg-transparent disabled:text-zinc-500 disabled:hover:bg-transparent disabled:opacity-70">
              <Play className="h-3 w-3" /> {activeControl === "start" ? "Starting..." : "Start optional extraction"}
            </button>
            <button type="button" onClick={() => void handleExtractionControl("pause")} disabled={activeControl !== null || data.extraction_status !== "running"} className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/30 px-3 py-1.5 text-[11px] font-semibold text-amber-300 hover:bg-amber-500/10 disabled:cursor-not-allowed disabled:opacity-40">
              <Pause className="h-3 w-3" /> {activeControl === "pause" ? "Pausing..." : "Pause extraction"}
            </button>
            {data.extraction_status === "stopped" ? (
              <span
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-500/30 px-3 py-1.5 text-[11px] font-semibold text-zinc-500"
                title="Extraction is already stopped"
              >
                <Square className="h-3 w-3" /> Extraction stopped
              </span>
            ) : (
              <button type="button" onClick={requestStop} disabled={activeControl !== null} className="inline-flex items-center gap-1.5 rounded-lg border border-red-400/30 px-3 py-1.5 text-[11px] font-semibold text-red-300 hover:bg-red-500/10 disabled:cursor-not-allowed disabled:opacity-40">
                <Square className="h-3 w-3" /> {activeControl === "stop" ? "Stopping..." : "Stop extraction"}
              </button>
            )}
          </div>
        </details>
      )}

      {data && (
        <div className="mt-3 grid grid-cols-1 gap-2 text-xs min-[380px]:grid-cols-3">
          <div className="rounded-lg border border-white/10 bg-white/[0.02] px-3 py-2">
            <div className="text-zinc-500">Excluded from extraction</div>
            <div className="mt-1 font-semibold text-white">{data.opted_out_count}</div>
          </div>
          <div className="rounded-lg border border-white/10 bg-white/[0.02] px-3 py-2">
            <div className="text-zinc-500">Remaining</div>
            <div className="mt-1 font-semibold text-white">{data.unlimited || data.cap == null ? "No hard limit" : data.remaining ?? Math.max(0, data.cap - persistedSelectedCount)}</div>
          </div>
          <div className="rounded-lg border border-white/10 bg-white/[0.02] px-3 py-2">
            <div className="text-zinc-500">Limit</div>
            <div className="mt-1 font-semibold text-white">{data.unlimited || data.cap == null ? "No hard limit" : `${data.cap} groups`}</div>
          </div>
        </div>
      )}

      {networkGroupCount > 0 && (
        <div className="mt-3 rounded-lg border border-emerald-400/20 bg-emerald-500/[0.05] px-3 py-2 text-[11px] text-emerald-100">
          <span className="font-semibold text-emerald-300">PropAI network coverage: {networkGroupCount} groups</span>
          <span className="ml-1.5">These groups are already captured by PropAI&apos;s shared WhatsApp network. Include them here too when you want this phone&apos;s broadcasts and messages processed.</span>
        </div>
      )}

      {data && data.groups.length > 0 && (
          <div className="mt-3 border-y border-cyan-500/20 bg-cyan-500/[0.03] px-3 py-2 text-[11px] text-cyan-100">
            Confirm group choices to configure extraction. This does not request a history import and applies only to group messages. Private messages are never captured. Groups already covered by another active connection are unavailable for this extraction selection.
        </div>
      )}

      <div className="mt-4">
        {data?.groups?.length ? (
          <>
            <div className="mb-3 rounded-lg border border-sky-400/25 bg-sky-500/[0.05] px-3 py-2.5 text-xs text-sky-100" data-testid="groups-trust-box">
              <div className="font-semibold">You choose what PropAI reads</div>
              <ul className="mt-1 space-y-0.5 text-[11px] text-sky-100/85">
                <li>✓ Ticks start as a draft. Only groups you confirm are saved, and nothing is saved until you press Confirm and then Allow.</li>
                <li>✓ Your private chats and unticked groups are never saved.</li>
                <li>✓ Many groups? Press Select property groups to keep only property groups, untick any you do not want, then Confirm.</li>
              </ul>
            </div>
            <div className="mb-3 flex items-center gap-2 rounded-lg border border-white/10 bg-white/[0.02] px-3 py-2">
              <Search className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
              <input
                value={groupQuery}
                onChange={(event) => setGroupQuery(event.target.value)}
                placeholder="Search WhatsApp groups..."
                className="min-w-0 flex-1 bg-transparent text-xs text-white outline-none placeholder:text-zinc-600"
              />
              <span className="shrink-0 text-[10px] text-zinc-600">{sortedGroups.length}/{data.groups.length}</span>
            </div>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11px] text-zinc-500">Sort groups</span>
              <div className="flex min-w-0 flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={includeAllEligibleGroups}
                  disabled={savingSelection}
                  className="rounded-lg border border-cyan-400/30 px-2.5 py-1.5 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/10 disabled:opacity-50"
                >
                  Select all groups
                </button>
                {marketSharing.available && (
                  <button
                    type="button"
                    onClick={selectPropertyGroups}
                    disabled={savingSelection}
                    className="rounded-lg border border-emerald-400/40 bg-emerald-500/10 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-200 hover:bg-emerald-500/20 disabled:opacity-50"
                  >
                    Select property groups
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setSelectedGroups(new Set())}
                  disabled={savingSelection || selectedGroups.size === 0}
                  className="rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] font-semibold text-zinc-300 hover:bg-white/10 disabled:opacity-40"
                >
                  Clear ticks
                </button>
                <button
                  type="button"
                  onClick={() => void handleRefreshDirectory()}
                  disabled={refreshingDirectory}
                  className="rounded-lg border border-emerald-400/30 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-50"
                >
                  {refreshingDirectory ? "Refreshing…" : "Refresh membership"}
                </button>
                <select
                  value={groupSort}
                  onChange={(event) => setGroupSort(event.target.value as typeof groupSort)}
                  className="rounded-lg border border-white/10 bg-zinc-950 px-2 py-1.5 text-[11px] text-zinc-300 outline-none"
                  aria-label="Sort WhatsApp groups"
                >
                  <option value="participants_desc">Most participants first</option>
                  <option value="participants_asc">Fewest participants first</option>
                  <option value="recent">Recently active first</option>
                  <option value="name">Name A–Z</option>
                </select>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {sortedGroups.map((group) => {
              const topicHint = whatsappGroupTopicHint(group);
              return (
          <div key={group.group_jid} className={`h-full rounded-lg border p-3 ${selectedGroups.has(group.group_jid) ? "border-emerald-400/35 bg-emerald-500/[0.04]" : "border-white/10 bg-white/[0.02]"}`}>
            <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
              <div className="min-w-0 w-full flex-1">
                {topicHint && (
                  <div className="mb-2 rounded-md border border-amber-400/25 bg-amber-400/[0.06] px-2 py-1 text-[10px] leading-4 text-amber-200" title="This hint uses the group name only. It does not inspect messages or change your selection.">
                    <span className="font-semibold">Possibly not real estate</span>
                    <span className="text-amber-100/75"> · Name suggests a {topicHint} group; review before opting out.</span>
                  </div>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  {group.selectable !== false && !group.opted_out && (
                    <input type="checkbox" checked={selectedGroups.has(group.group_jid)} onChange={() => toggleGroupSelection(group)} disabled={savingSelection} className="h-4 w-4 accent-emerald-400" aria-label={`Select ${whatsappGroupDisplayName(group)}`} />
                  )}
                  <div
                    className="connection-group-name min-w-0 basis-full break-words text-sm font-semibold leading-5 sm:basis-auto sm:flex-1 sm:truncate"
                    title={whatsappGroupDisplayName(group)}
                  >
                    {whatsappGroupDisplayName(group)}
                  </div>
                  {group.network_owned ? (
                    <span title="Detected on PropAI's shared WhatsApp network" className="connection-group-status rounded-md border border-emerald-400/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-300" aria-label="Detected on shared network">PropAI network</span>
                  ) : group.shared_network_member_overlap ? (
                    <span title="A shared-network member is present; message capture is not verified" className="connection-group-status rounded-md border border-amber-400/30 bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-300" aria-label="Shared-network member overlap">Member overlap</span>
                  ) : group.covered_by_other_connection ? (
                    <span className="connection-group-status rounded-md border border-cyan-400/30 bg-cyan-500/10 px-2 py-0.5 text-[10px] font-semibold text-cyan-300">Already covered</span>
                  ) : group.opted_out ? (
                    <span className="connection-group-status rounded-md border border-white/10 px-2 py-0.5 text-[10px] font-semibold text-zinc-500">Opted-out</span>
                  ) : !selectedGroups.has(group.group_jid) ? (
                    <span className="connection-group-status rounded-md border border-white/10 px-2 py-0.5 text-[10px] font-semibold text-zinc-400">Not selected</span>
                  ) : (
                    <span className="connection-group-status connection-group-status-success rounded-md border px-2 py-0.5 text-[10px] font-semibold">
                      {hasUnpersistedSelection && selectedGroups.has(group.group_jid)
                        ? "Checked · confirm above"
                        : group.membership_status === "not_in_latest_directory"
                          ? "Selected · membership unconfirmed"
                        : data?.extraction_status === "running" ? "Included · processing messages" : !receiptMatches ? "Saved · completion unverified" : "Included · ready for extraction"}
                    </span>
                  )}
                  {marketSharing.available && selectedGroups.has(group.group_jid) && !group.opted_out && (
                    marketSharing.activeJids.has(group.group_jid) ? (
                      <span className="connection-group-status rounded-md border border-sky-400/30 bg-sky-500/10 px-2 py-0.5 text-[10px] font-semibold text-sky-300" title="New messages from this group are searchable by other authenticated PropAI brokers' assistants" aria-label="Shared with other brokers">Shared</span>
                    ) : marketSharing.shareClassByJid[group.group_jid] === "non_property" ? (
                      <span className="connection-group-status rounded-md border border-white/10 px-2 py-0.5 text-[10px] font-semibold text-zinc-400" title="Not a property-market group; never shared with other brokers" aria-label="Not shareable">Not shareable</span>
                    ) : marketSharing.revokedJids.has(group.group_jid) ? (
                      <span className="connection-group-status rounded-md border border-amber-400/30 bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-300" title="Sharing was paused by a WhatsApp reconnect or deselect. Re-confirm to resume." aria-label="Sharing paused">Sharing paused</span>
                    ) : (
                      <span className="connection-group-status rounded-md border border-white/10 px-2 py-0.5 text-[10px] font-semibold text-zinc-400" title="Selected but not shared with other brokers" aria-label="Not shared">Not shared</span>
                    )
                  )}
                </div>
                <div className="connection-group-meta mt-1 text-[11px]">
                  {group.participants.toLocaleString()} participants · last active {formatTime(group.last_message_at)}
                </div>
                {group.membership_status === "not_in_latest_directory" && (
                  <div className="mt-2 rounded-md border border-amber-400/30 bg-amber-500/[0.06] px-2 py-1.5 text-[11px] text-amber-200">
                    Not in the latest WhatsApp directory. Refresh membership to confirm whether this phone still belongs to the group.
                    {persistedSelectedJids.has(group.group_jid) && (
                      <button
                        type="button"
                        onClick={() => void handleDeselect(group)}
                        disabled={activeGroup === group.group_jid || savingSelection}
                        className="mt-1.5 inline-flex items-center gap-1.5 rounded-lg border border-amber-400/40 px-2.5 py-1 text-[11px] font-semibold text-amber-200 hover:bg-amber-500/10 disabled:opacity-50"
                      >
                        {activeGroup === group.group_jid ? "Removing..." : "Remove from saved selection"}
                      </button>
                    )}
                  </div>
                )}
                {!data.unlimited && group.member_count != null && group.member_count > 0 && (
                  <div className="mt-2 text-[11px] text-cyan-300">
                    PropAI broker overlap: {group.tracked_member_count ?? Math.max(0, group.member_count - (group.novel_member_count ?? 0))} of {group.member_count} identifiable members already tracked{group.overlap_percent != null ? ` (${group.overlap_percent}%)` : ""}
                  </div>
                )}
                {!data.unlimited && group.member_count === 0 && (
                  <div className="mt-2 text-[11px] text-zinc-500">No identifiable member phones available for overlap.</div>
                )}
                {group.overlap_status && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                    <span className={`rounded-md border px-2 py-0.5 font-semibold ${
                      group.overlap_status === "high_overlap"
                        ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
                        : group.overlap_status === "moderate_overlap"
                          ? "border-yellow-500/30 bg-yellow-500/10 text-yellow-300"
                          : group.overlap_status === "new_reach"
                            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                            : "border-white/10 text-zinc-400"
                    }`}>
                      {group.overlap_status === "high_overlap"
                        ? "Likely duplicate"
                        : group.overlap_status === "moderate_overlap"
                          ? "Some duplicate reach"
                          : group.overlap_status === "new_reach"
                            ? "Likely new reach"
                            : "No overlap sample"}
                    </span>
                    {group.overlap_sample_count ? (
                      <span className="text-zinc-400">
                        {Math.round((group.overlap_score || 0) * 100)}% overlap · {group.overlap_shared_count} of {group.overlap_sample_count} sampled senders already known
                      </span>
                    ) : (
                      <span className="text-zinc-500">No recent sender sample available</span>
                    )}
                  </div>
                )}
                {group.selection_reason && !(group.selection_reason.startsWith("Sender overlap not checked") && (selectedGroups.has(group.group_jid) || group.connected)) && <div className="mt-2 text-[11px] text-zinc-500">
                  {group.selection_reason.startsWith("Sender overlap not checked") ? (
                    <span className="flex flex-wrap items-center gap-2">
                      <span>Optional: see how many people in this group PropAI already knows.</span>
                      <button type="button" onClick={() => void handleCheckGroup(group)} disabled={checkingGroup !== null} className="rounded-md border border-cyan-300/30 px-2 py-1 text-[10px] font-semibold text-cyan-200 hover:bg-cyan-300/10 disabled:cursor-wait disabled:opacity-50">
                        {checkingGroup === group.group_jid ? "Checking…" : "Check group"}
                      </button>
                    </span>
                  ) : <span>Why this matters: <span className="text-zinc-300">{group.selection_reason}</span></span>}
                </div>}
              </div>
              {group.covered_by_other_connection ? (
                <span className="shrink-0 text-[11px] text-zinc-500">Already covered by another connection</span>
              ) : group.opted_out && data.unlimited ? (
                <button
                  onClick={() => stageGroupForSelection(group)}
                  disabled={savingSelection}
                  className="connection-group-action connection-group-action-success rounded-lg border px-3 py-1.5 text-[11px] font-semibold hover:bg-emerald-500/10 disabled:opacity-50"
                >
                  Include group
                </button>
              ) : data.unlimited ? (
                <div className="flex shrink-0 items-center gap-2">
                  <button
                    onClick={() => void handleOptOut(group)}
                    disabled={activeGroup === group.group_jid}
                    className="connection-group-action rounded-lg border px-3 py-1.5 text-[11px] font-semibold hover:border-red-400/40 hover:text-red-300 disabled:opacity-50"
                  >
                    {activeGroup === group.group_jid ? "Saving..." : "Opt out"}
                  </button>
                </div>
              ) : null}
            </div>
          </div>
              );
            })}
            {!filteredGroups.length && <div className="rounded-lg border border-dashed border-white/10 px-3 py-4 text-xs text-zinc-500">No groups match “{groupQuery}”.</div>}
            </div>
          </>
        ) : !loading && !error && (
          <div className="rounded-lg border border-dashed border-white/10 px-3 py-4 text-xs text-zinc-500">
            <div>No group directory is available on this connection yet.</div>
            <button
              type="button"
              onClick={() => void handleRefreshDirectory()}
              disabled={refreshingDirectory}
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/30 px-3 py-1.5 text-[11px] font-semibold text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${refreshingDirectory ? "animate-spin" : ""}`} />
              {refreshingDirectory ? "Requesting groups..." : "Refresh group directory"}
            </button>
          </div>
        )}
      </div>

      {stopConfirmationOpen && (
        <div className="fixed inset-0 z-[60] flex items-end justify-center bg-black/70 backdrop-blur-sm sm:items-center sm:px-4" role="dialog" aria-modal="true" aria-labelledby="stop-sync-title">
          <div className="w-full overflow-hidden rounded-t-2xl border border-white/10 bg-zinc-950 shadow-2xl shadow-black/50 sm:max-w-md sm:rounded-xl">
            <div className="flex items-start gap-3 border-b border-white/10 px-5 py-4">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-red-400/25 bg-red-500/10">
                <Square className="h-4 w-4 text-red-300" />
              </div>
              <div className="min-w-0">
                <h2 id="stop-extraction-title" className="text-sm font-semibold text-white">Stop message extraction?</h2>
                <p className="mt-1 text-xs leading-5 text-zinc-400">Queued messages will be preserved. Live capture continues while this phone is connected.</p>
              </div>
              <button type="button" onClick={() => setStopConfirmationOpen(false)} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close confirmation">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex flex-col-reverse gap-2 border-t border-white/10 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:flex-row sm:justify-end">
              <button type="button" onClick={() => setStopConfirmationOpen(false)} className="w-full rounded-lg border border-white/10 px-3 py-2.5 text-xs font-semibold text-zinc-300 hover:bg-white/5 sm:w-auto sm:py-2">Cancel</button>
              <button type="button" onClick={() => void confirmStop()} className="w-full rounded-lg border border-red-400/40 bg-red-500/10 px-3 py-2.5 text-xs font-semibold text-red-200 hover:bg-red-500/20 sm:w-auto sm:py-2">Stop extraction</button>
            </div>
          </div>
        </div>
      )}

      {selectionConfirmationOpen && (
        <div className="fixed inset-0 z-[60] flex items-end justify-center bg-black/70 backdrop-blur-sm sm:items-center sm:px-4" role="dialog" aria-modal="true" aria-labelledby="confirm-selection-title">
          <div className="flex max-h-[92dvh] w-full flex-col overflow-hidden rounded-t-2xl border border-white/10 bg-zinc-950 shadow-2xl shadow-black/50 sm:max-h-[85vh] sm:max-w-md sm:rounded-xl">
            <div className="flex shrink-0 items-start gap-3 border-b border-white/10 px-5 py-4">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-emerald-400/25 bg-emerald-500/10">
                <Check className="h-4 w-4 text-emerald-300" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 id="confirm-selection-title" className="text-sm font-semibold text-white">Allow saving group messages</h2>
              </div>
              <button type="button" onClick={() => setSelectionConfirmationOpen(false)} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close selection confirmation">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
              <div className="min-w-0">
                <p className="mt-1 text-xs leading-5 text-zinc-400">PropAI will save messages from the {selectedGroups.size} group{selectedGroups.size === 1 ? "" : "s"} you confirm here, so you and your assistant can search them. Messages from unchecked groups and your personal chats are never saved. Selected property groups contribute to PropAI's shared pool and benefit all users. Groups whose names are not clearly property-related stay private unless you include them below, and non-property groups are never shared. You can change your groups or turn saving off at any time. Saved groups that are no longer in your latest WhatsApp directory are removed from the selection and marked opted out.</p>
                {marketSharing.available && selectedGroups.size > 0 && (() => {
                  const nameByJid = new Map((data?.groups ?? []).map((group) => [group.group_jid, whatsappGroupDisplayName(group)]));
                  const selected = Array.from(selectedGroups);
                  const propertyJids = selected.filter((jid) => marketSharing.shareClassByJid[jid] === "property");
                  const unclearJids = selected.filter((jid) => { const cls = marketSharing.shareClassByJid[jid]; return cls !== "property" && cls !== "non_property"; });
                  const nonPropertyJids = selected.filter((jid) => marketSharing.shareClassByJid[jid] === "non_property");
                  const excludedCount = nonPropertyJids.length + unclearJids.filter((jid) => !includedUnclear.has(jid)).length;
                  const sharingCount = selected.length - excludedCount;
                  return (
                    <div className="mt-3 space-y-1.5 rounded-lg border border-sky-400/25 bg-sky-500/[0.06] px-3 py-2">
                      <p className="text-[11px] font-semibold text-sky-200">Raw group-message sharing (confirmed here)</p>
                      <p className="text-[11px] leading-4 text-sky-100/80">Sharing lets other authenticated PropAI brokers' assistants search new message text in the shared groups for property requests. Only the groups covered by this confirmation are shared; nothing is posted anywhere by sharing. Your listings stay private: structured market publication is a separate, optional feature that stays off unless separately enabled, and confirming sharing here does not enable it.</p>
                      <p className="text-[11px] leading-4 text-sky-100/80">Sharing when you confirm: {sharingCount} of {selected.length} selected group{selected.length === 1 ? "" : "s"}{propertyJids.length > 0 ? ` (${propertyJids.length} property group${propertyJids.length === 1 ? "" : "s"} included automatically)` : ""}.</p>
                      <p className="text-[11px] leading-4 text-sky-100/80">Staying private: {excludedCount} selected group{excludedCount === 1 ? "" : "s"} whose names are not clearly property-related, unless you include them below. Broadcast lists are not groups, so they never appear here and are never shared.</p>
                      {nonPropertyJids.length > 0 && (
                        <p className="text-[11px] leading-4 text-sky-100/80">Never shared (not property-market groups): {nonPropertyJids.map((jid) => { const topic = marketSharing.shareTopicByJid[jid]; return `${nameByJid.get(jid) ?? jid}${topic ? ` (${topic})` : ""}`; }).join(", ")}.</p>
                      )}
                      {unclearJids.length > 0 && (
                        <div className="max-h-40 overflow-y-auto pr-1 text-[11px] leading-4 text-sky-100/80">
                          <p>Not clearly property-market groups, left out unless you include them:</p>
                          {unclearJids.map((jid) => (
                            <label key={jid} className="mt-0.5 flex items-center gap-1.5">
                              <input
                                type="checkbox"
                                className="h-3 w-3 accent-sky-400"
                                checked={includedUnclear.has(jid)}
                                onChange={() => setIncludedUnclear((current) => { const next = new Set(current); if (next.has(jid)) { next.delete(jid); } else { next.add(jid); } return next; })}
                              />
                              <span>{nameByJid.get(jid) ?? jid}</span>
                            </label>
                          ))}
                        </div>
                      )}
                      <p className="text-[11px] leading-4 text-sky-100/80">Reconnecting WhatsApp or removing a group pauses its sharing until you confirm again. Unchecked groups and private messages are never shared.</p>
                      <p className="text-[10px] leading-4 text-sky-100/60">Recorded consent for each shared group: {marketSharing.consentText}</p>
                    </div>
                  );
                })()}
              </div>
            </div>
            <div className="flex shrink-0 flex-col-reverse gap-2 border-t border-white/10 bg-zinc-950 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:flex-row sm:justify-end">
              <button type="button" onClick={() => setSelectionConfirmationOpen(false)} className="w-full rounded-lg border border-white/10 px-3 py-2.5 text-xs font-semibold text-zinc-300 hover:bg-white/5 sm:w-auto sm:py-2">Cancel</button>
              <button type="button" onClick={() => { setSelectionConfirmationOpen(false); void handleConfirmSelection(); }} className="w-full rounded-lg border border-emerald-400/40 bg-emerald-500/10 px-3 py-2.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/20 sm:w-auto sm:py-2">Allow saving for {selectedGroups.size} group{selectedGroups.size === 1 ? "" : "s"}</button>
            </div>
          </div>
        </div>
      )}
      {restoreOpen && (
        <div className="fixed inset-0 z-[60] flex items-end justify-center bg-black/70 backdrop-blur-sm sm:items-center sm:px-4" role="dialog" aria-modal="true" aria-labelledby="restore-sharing-title">
          <div className="flex max-h-[92dvh] w-full flex-col overflow-hidden rounded-t-2xl border border-white/10 bg-zinc-950 shadow-2xl shadow-black/50 sm:max-h-[85vh] sm:max-w-md sm:rounded-xl">
            <div className="flex shrink-0 items-start gap-3 border-b border-white/10 px-5 py-4">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-amber-400/25 bg-amber-500/10">
                <Check className="h-4 w-4 text-amber-300" />
              </div>
              <div className="min-w-0 flex-1">
                <h2 id="restore-sharing-title" className="text-sm font-semibold text-white">Restore paused sharing</h2>
              </div>
              <button type="button" onClick={() => setRestoreOpen(false)} className="ml-auto text-zinc-500 hover:text-white" aria-label="Close restore sharing">
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
              {(() => {
                const nameByJid = new Map((data?.groups ?? []).map((group) => [group.group_jid, whatsappGroupDisplayName(group)]));
                const plan = buildRestorePlan({ selectedJids: selectedGroups, revokedJids: marketSharing.revokedJids, shareClassByJid: marketSharing.shareClassByJid, nameByJid });
                const restorable = plan.restorable;
                const neverJids = Array.from(selectedGroups).filter((jid) => marketSharing.revokedJids.has(jid) && marketSharing.shareClassByJid[jid] === "non_property");
                const internalCount = plan.internalCount;
                return (
                  <>
                    <p className="text-xs leading-5 text-zinc-400">These {restorable.length} group{restorable.length === 1 ? "" : "s"} were shared before and are paused now. Only the ticked groups are shared again when you confirm: other authenticated PropAI brokers' assistants can search their new messages for property requests. Property-named groups are pre-ticked; the rest start unticked. Tick them one by one, or all at once below, and untick any you don't want. Nothing is posted anywhere, and your saved group selection is unchanged.</p>
                    {(() => {
                      const bulkJids = plan.bulkJids;
                      const allTicked = bulkJids.length > 0 && bulkJids.every((jid) => restoreChecked.has(jid));
                      return bulkJids.length > 1 ? (
                        <label className="mt-3 flex items-center gap-2 rounded-lg border border-amber-400/30 bg-amber-500/[0.06] px-3 py-2 text-xs font-semibold text-amber-100">
                          <input
                            type="checkbox"
                            className="h-3.5 w-3.5 accent-amber-400"
                            checked={allTicked}
                            onChange={() => setRestoreChecked((current) => { const next = new Set(current); if (allTicked) { bulkJids.forEach((jid) => next.delete(jid)); } else { bulkJids.forEach((jid) => next.add(jid)); } return next; })}
                          />
                          <span>Tick all {bulkJids.length} groups in this list</span>
                        </label>
                      ) : null;
                    })()}
                    <div className="mt-3 max-h-60 space-y-0.5 overflow-y-auto rounded-lg border border-white/10 px-3 py-2 text-xs text-zinc-200">
                      {restorable.map((jid) => (
                        <label key={jid} className="flex items-center gap-2 py-0.5">
                          <input
                            type="checkbox"
                            className="h-3.5 w-3.5 accent-amber-400"
                            checked={restoreChecked.has(jid)}
                            onChange={() => setRestoreChecked((current) => { const next = new Set(current); if (next.has(jid)) { next.delete(jid); } else { next.add(jid); } return next; })}
                          />
                          <span className="min-w-0 truncate">{nameByJid.get(jid) ?? jid}</span>
                        </label>
                      ))}
                    </div>
                    {internalCount > 0 && (
                      <p className="mt-2 text-[11px] leading-4 text-zinc-500">PropAI/Propi product groups stay unticked. Tick one only if you want it shared.</p>
                    )}
                    {restorable.some((jid) => marketSharing.shareClassByJid[jid] !== "property" && !PROPAI_INTERNAL_GROUP_PATTERN.test(nameByJid.get(jid) ?? "")) && (
                      <p className="mt-2 text-[11px] leading-4 text-zinc-500">Groups whose names are not clearly property-related stay unticked. Tick one only if you want it shared.</p>
                    )}
                    {neverJids.length > 0 && (
                      <p className="mt-2 text-[11px] leading-4 text-amber-200/80">Not property groups, stay unshared: {neverJids.map((jid) => nameByJid.get(jid) ?? jid).join(", ")}.</p>
                    )}
                  </>
                );
              })()}
            </div>
            <div className="flex shrink-0 flex-col-reverse gap-2 border-t border-white/10 bg-zinc-950 px-5 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:flex-row sm:justify-end">
              <button type="button" onClick={() => setRestoreOpen(false)} className="w-full rounded-lg border border-white/10 px-3 py-2.5 text-xs font-semibold text-zinc-300 hover:bg-white/5 sm:w-auto sm:py-2">Cancel</button>
              <button type="button" disabled={restoreChecked.size === 0 || savingSharing} onClick={() => void confirmRestore()} className="w-full rounded-lg border border-amber-400/40 bg-amber-500/10 px-3 py-2.5 text-xs font-semibold text-amber-200 hover:bg-amber-500/20 disabled:cursor-not-allowed disabled:opacity-40 sm:w-auto sm:py-2">{savingSharing ? "Restoring..." : `Restore sharing for ${restoreChecked.size} group${restoreChecked.size === 1 ? "" : "s"}`}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export function ConnectionCenterPage({ view = "numbers" }: { view?: "numbers" | "groups" }) {
  const router = useRouter();
  const { user, loading: authLoading } = useAuth();

  useEffect(() => {
    if (!authLoading && !user) {
      router.push("/auth/login?next=/whatsapp%3Ftab%3Dnumbers");
    }
  }, [user, authLoading, router]);

  const [phones, setPhones] = useState<Phone[]>([]);
  const [liveStatus, setLiveStatus] = useState<WhatsAppStatus | null>(null);
  const [phonesLoading, setPhonesLoading] = useState(true);
  const [phonesError, setPhonesError] = useState<string | null>(null);
  const [liveStatusChecked, setLiveStatusChecked] = useState(false);
  const [liveStatusError, setLiveStatusError] = useState(false);
  const [statsLoading, setStatsLoading] = useState(true);

  const [totalParsed, setTotalParsed] = useState(0);
  const [totalListings, setTotalListings] = useState(0);
  const [totalRequirements, setTotalRequirements] = useState(0);
  const [totalBrokers, setTotalBrokers] = useState(0);
  const [rawTotal, setRawTotal] = useState(0);
  const [rawProcessed, setRawProcessed] = useState(0);
  const [rawPending, setRawPending] = useState(0);
  const [rawSuppressed, setRawSuppressed] = useState(0);
  const [eligiblePending, setEligiblePending] = useState(0);
  const [extractionPct, setExtractionPct] = useState(0);
  const [recentlyProcessed1h, setRecentlyProcessed1h] = useState(0);
  const [extractionCacheRows, setExtractionCacheRows] = useState(0);
  const [progressAvailable, setProgressAvailable] = useState(false);
  const [statsAvailable, setStatsAvailable] = useState(false);
  const [extractionLag, setExtractionLag] = useState<any>(null);
  const [recentParsedMessages, setRecentParsedMessages] = useState<any[]>([]);
  const [directoryEntries, setDirectoryEntries] = useState<PhoneDirectoryEntry[]>([]);
  const [directoryCap, setDirectoryCap] = useState(3);
  const [directoryUsed, setDirectoryUsed] = useState(0);
  const [directoryOrgId, setDirectoryOrgId] = useState<string | null>(null);
  const [addNumberOpen, setAddNumberOpen] = useState(false);
  const [addNumber, setAddNumber] = useState("");
  const [addNumberLabel, setAddNumberLabel] = useState("");
  const [addingNumber, setAddingNumber] = useState(false);
  const [removingNumberId, setRemovingNumberId] = useState<string | null>(null);
  const [directoryError, setDirectoryError] = useState<string | null>(null);

  const fetchPhones = useCallback(async () => {
    try {
      // The live ingestor merge can stall under load and shouldn't block the
      // management UI. Fetch the durable phone records first; live status is
      // polled separately.
      const response = await getPhones(false, 8000);
      const nextPhones = response.phones || [];
      setPhones(nextPhones);
      if (user?.id) {
        localStorage.setItem(`propai_phones:${user.id}`, JSON.stringify(nextPhones));
      }
      setPhonesError(null);
    } catch (error) {
      setPhonesError(error instanceof Error ? error.message : "Could not load phones right now.");
    } finally {
      setPhonesLoading(false);
    }
  }, [user?.id]);

  useEffect(() => {
    if (!user?.id) return;
    const hydrateTimer = window.setTimeout(() => {
      try {
        const cached = JSON.parse(localStorage.getItem(`propai_phones:${user.id}`) || "[]") as Phone[];
        if (cached.length > 0) setPhones(cached);
      } catch {
        // A corrupt local snapshot must not block the live request.
      }
    }, 0);
    return () => window.clearTimeout(hydrateTimer);
  }, [user?.id]);

  useEffect(() => {
    if (!user?.id) return;
    let active = true;
    getCurrentOrg()
      .then((org) => {
        if (!active || !org?.id) return;
        setDirectoryOrgId(org.id);
        return getPhoneDirectory(org.id);
      })
      .then((directory) => {
        if (!active || !directory) return;
        setDirectoryEntries(directory.entries || []);
        setDirectoryCap(directory.cap ?? 3);
        setDirectoryUsed(directory.used ?? (directory.entries || []).length);
      })
      .catch(() => undefined);
    return () => { active = false; };
  }, [user?.id]);

  const handleAddNumber = async () => {
    const phoneNumber = addNumber.trim();
    if (!directoryOrgId || !phoneNumber || addingNumber) return;
    setAddingNumber(true);
    setDirectoryError(null);
    try {
      const created = await addPhoneDirectory(directoryOrgId, {
        phone_number: phoneNumber,
        display_label: addNumberLabel.trim(),
      });
      setDirectoryEntries((current) => [...current, created]);
      setDirectoryUsed((current) => current + 1);
      setAddNumber("");
      setAddNumberLabel("");
      setAddNumberOpen(false);
    } catch (error) {
      setDirectoryError(error instanceof Error ? error.message : "Could not add this WhatsApp number.");
    } finally {
      setAddingNumber(false);
    }
  };

  const handleRemoveNumber = async (entry: PhoneDirectoryEntry) => {
    if (!directoryOrgId || removingNumberId) return;
    if (!window.confirm(`Remove ${entry.display_label || entry.phone_number}? This disconnects the number and deletes its broker record.`)) return;
    setRemovingNumberId(entry.id);
    setDirectoryError(null);
    try {
      await removePhoneDirectory(directoryOrgId, entry.id);
      setDirectoryEntries((current) => current.filter((item) => item.id !== entry.id));
      setDirectoryUsed((current) => Math.max(0, current - 1));
      await fetchPhones();
    } catch (error) {
      setDirectoryError(error instanceof Error ? error.message : "Could not remove this WhatsApp number.");
    } finally {
      setRemovingNumberId(null);
    }
  };

  const fetchLiveStatus = useCallback(async () => {
    try {
      const status = await fetchJSON<WhatsAppStatus>("/dashboard/whatsapp-status", undefined, 8000);
      setLiveStatus(status);
      setLiveStatusError(false);
    } catch {
      setLiveStatusError(true);
    } finally {
      setLiveStatusChecked(true);
    }
  }, []);

  const fetchStats = useCallback(async () => {
    try {
      // Aggregate counters are exact counts and a cold pass can exceed 8s.
      // Give them a longer budget plus one immediate retry, so a slow first
      // load keeps the truthful "Loading" state instead of flipping the
      // health row to a false "unavailable" warning.
      const fetchAggregate = <T,>(path: string): Promise<T | Record<string, never>> =>
        fetchJSON<T>(path, undefined, 20000).catch(() =>
          fetchJSON<T>(path, undefined, 20000).catch(() => ({})),
        );
      const [stats, extProgress] = await Promise.all([
        fetchAggregate<any>("/stats"),
        fetchAggregate<any>("/extraction/progress"),
      ]);
      getRecentParsedMessages(10).then(setRecentParsedMessages).catch(() => undefined);
      const snapshotPatch: ConnectionSnapshot = {};
      const hasStats = stats?.stats_available === true;
      setStatsAvailable(hasStats);
      if (hasStats && stats?.total_parsed != null) setTotalParsed(stats.total_parsed);
      if (hasStats && stats?.total_parsed != null) snapshotPatch.totalParsed = stats.total_parsed;
      if (hasStats && stats?.total_listings != null) setTotalListings(stats.total_listings);
      if (hasStats && stats?.total_listings != null) snapshotPatch.totalListings = stats.total_listings;
      if (hasStats && stats?.total_requirements != null) setTotalRequirements(stats.total_requirements);
      if (hasStats && stats?.total_requirements != null) snapshotPatch.totalRequirements = stats.total_requirements;
      if (hasStats && stats?.total_brokers != null) setTotalBrokers(stats.total_brokers);
      if (hasStats && stats?.total_brokers != null) snapshotPatch.totalBrokers = stats.total_brokers;
      const hasProgress = extProgress?.total_raw_messages != null;
      setProgressAvailable(hasProgress);
      // The exact extraction progress RPC can be temporarily unavailable;
      // stats still gives us a real raw-message total, so never display a
      // misleading zero in the page header.
      if (!hasProgress && hasStats && stats?.total_messages != null) {
        setRawTotal(stats.total_messages);
        snapshotPatch.rawTotal = stats.total_messages;
      }
      try {
        // The progress endpoint is the source of truth for the live backlog.
        // sync-activity is useful context, but may be cached while a worker is
        // running and must not make these counters appear stuck.
        if (extProgress?.total_raw_messages != null) {
          setRawTotal(extProgress.total_raw_messages);
          snapshotPatch.rawTotal = extProgress.total_raw_messages;
        }
        if (extProgress?.processed != null) {
          setRawProcessed(extProgress.processed);
          snapshotPatch.rawProcessed = extProgress.processed;
        }
        if (extProgress?.pending != null) {
          setRawPending(extProgress.pending);
          snapshotPatch.rawPending = extProgress.pending;
        }
        if (extProgress?.suppressed != null) {
          setRawSuppressed(extProgress.suppressed);
          snapshotPatch.rawSuppressed = extProgress.suppressed;
        }
        if (extProgress?.eligible_pending != null) {
          setEligiblePending(extProgress.eligible_pending);
          snapshotPatch.eligiblePending = extProgress.eligible_pending;
        }
        if (extProgress?.progress_pct != null) {
          setExtractionPct(extProgress.progress_pct);
          snapshotPatch.extractionPct = extProgress.progress_pct;
        }
        const recentlyProcessed = extProgress?.recently_processed_1h ?? extProgress?.recently_processed;
        if (recentlyProcessed != null) setRecentlyProcessed1h(recentlyProcessed);
        if (extProgress?.extraction_cache_rows != null) setExtractionCacheRows(extProgress.extraction_cache_rows);
        if (recentlyProcessed != null) snapshotPatch.recentlyProcessed1h = recentlyProcessed;
        if (extProgress?.lag != null) setExtractionLag(extProgress.lag);
      } catch { /* ignore */ }
      writeConnectionSnapshot(user?.id || "", snapshotPatch);
    } catch { /* preserve last-known values */ }
    finally { setStatsLoading(false); }
  }, [user?.id]);

  useEffect(() => {
    if (!user?.id) return;
    const cached = readConnectionSnapshot(user.id);
    if (cached.totalParsed != null) setTotalParsed(cached.totalParsed);
    if (cached.totalListings != null) setTotalListings(cached.totalListings);
    if (cached.totalRequirements != null) setTotalRequirements(cached.totalRequirements);
    if (cached.totalBrokers != null) setTotalBrokers(cached.totalBrokers);
    if (cached.rawTotal != null) setRawTotal(cached.rawTotal);
    if (cached.rawProcessed != null) setRawProcessed(cached.rawProcessed);
    if (cached.rawPending != null) setRawPending(cached.rawPending);
    if (cached.rawSuppressed != null) setRawSuppressed(cached.rawSuppressed);
    if (cached.eligiblePending != null) setEligiblePending(cached.eligiblePending);
    if (cached.extractionPct != null) setExtractionPct(cached.extractionPct);
    if (cached.recentlyProcessed1h != null) setRecentlyProcessed1h(cached.recentlyProcessed1h);
  }, [user?.id]);

  const refreshData = useCallback(() => {
    void fetchPhones();
    void fetchLiveStatus();
  }, [fetchPhones, fetchLiveStatus]);

  const handlePhoneDeleted = useCallback((phoneId: number) => {
    setPhones((current) => {
      const next = current.filter((phone) => phone.id !== phoneId);
      if (user?.id) {
        localStorage.setItem(`propai_phones:${user.id}`, JSON.stringify(next));
      }
      return next;
    });
  }, [user?.id]);

  useEffect(() => {
      if (!authLoading && user) {
        refreshData();
      const interval = setInterval(() => {
        refreshData();
      }, 15000);
      const onStatusUpdate = () => {
        void refreshData();
      };
      window.addEventListener("propai_whatsapp_status_updated", onStatusUpdate);
      return () => {
        clearInterval(interval);
        window.removeEventListener("propai_whatsapp_status_updated", onStatusUpdate);
      };
    }
  }, [authLoading, user?.id, refreshData]);

  useEffect(() => {
    if (authLoading || !user) return;
    if (phonesLoading) return;
    void fetchStats();
    // The worker polls every few seconds, but exact progress is deliberately
    // cached server-side. Refreshing this dashboard every 30 seconds keeps
    // the panel current without making every open admin tab scan the queue.
    const interval = setInterval(() => void fetchStats(), 30000);
    return () => clearInterval(interval);
  }, [authLoading, user?.id, phonesLoading, fetchStats]);

  if (authLoading || !user) return null;

  const phoneViews = phones.map((p) =>
    phoneConnectionView({
      storedConnected: isConnectedPhone(p),
      placeholder: isPlaceholderPhone(p.phone_number),
      matchesProbe: matchesLiveStatus(p, liveStatus),
      status: liveStatus,
      checked: liveStatusChecked,
      error: liveStatusError,
    }),
  );
  const connectedCount = phoneViews.filter((v) => v === "connected").length;
  // Connection status counters are not populated by the current WhatsMeow
  // path. The extraction progress endpoint is the live database-backed count.
  const phoneMessageTotal = phones.reduce((sum, p) => sum + (p.total_messages_received || 0), 0);
  const totalMessages = progressAvailable ? rawTotal : phoneMessageTotal || rawTotal;
  const health = connectionHealth({ phonesLoading, liveStatusChecked, phonesError, liveStatusError, views: phoneViews });
  const displayMetric = (value: number, live: boolean) => connectionMetric(value, live, statsLoading);

  return (
    <div className={`theme-connections mx-auto w-full px-4 pb-12 pt-8 lg:px-8 ${view === "groups" ? "max-w-[1800px]" : "max-w-6xl"}`}>
      {/* Compact Header */}
      {view === "numbers" && <div className="mb-7 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <button
            onClick={() => router.back()}
            className="flex h-10 w-10 items-center justify-center rounded-lg hover:bg-white/10 transition-colors"
          >
            <ChevronLeft className="h-5 w-5 text-zinc-300" />
          </button>
          <div>
            <p className="propai-kicker text-[10px] font-semibold">Connection control</p>
            <h2 className="mt-1 text-2xl font-semibold tracking-[-0.03em] text-white">WhatsApp Phones</h2>
            <p className="text-xs text-zinc-500">
              {health.detail} · {displayMetric(totalMessages, progressAvailable || phoneMessageTotal > 0)} messages
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
        </div>
      </div>}

      {phonesLoading ? (
        <div className="flex items-center justify-center py-16 text-sm text-zinc-500">Loading phones...</div>
      ) : (
        <div className={view === "groups" ? "flex flex-col" : ""}>
          {phonesError && (
            <div className="mb-6 rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 text-sm text-zinc-300">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="font-semibold text-white">Couldn't load phones</div>
                  <div className="mt-1 text-xs text-zinc-500">{phonesError}</div>
                </div>
                <button
                  onClick={refreshData}
                  className="flex items-center gap-2 rounded-lg bg-white/5 px-2.5 py-1.5 text-xs font-medium text-zinc-300 hover:bg-white/10 hover:text-white transition-colors"
                >
                  <RefreshCw className="w-3 h-3" />
                  Retry
                </button>
              </div>
            </div>
          )}
          {phones.length === 0 && !phonesError && (
            <EmptyConnectionsHint onNumbersPage={view === "numbers"} />
          )}
          {/* Phone Cards - Compact Grid */}
          {view === "numbers" && phones.length > 0 && (
            <div className="grid w-full grid-cols-1 gap-4 mb-8 md:grid-cols-2 xl:grid-cols-3">
              {phones.map((phone) => (
                <PhoneCard
                  key={phone.id}
                  phone={phone}
                  liveStatus={liveStatus}
                  liveStatusChecked={liveStatusChecked}
                  liveStatusError={liveStatusError}
                  onRefresh={refreshData}
                  onDeleted={handlePhoneDeleted}
                />
              ))}
            </div>
          )}

          {view === "numbers" && (
            <div className="whatsapp-directory-card mb-8 rounded-xl border border-white/10 p-4">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-white">WhatsApp numbers</h3>
                  <p className="mt-1 text-xs text-zinc-500">Add another number here. Pairing and syncing stay on this page.</p>
                </div>
                <button type="button" onClick={() => setAddNumberOpen((open) => !open)} disabled={directoryUsed >= directoryCap || !directoryOrgId} className="rounded-lg border border-emerald-400/30 px-3 py-2 text-xs font-semibold text-emerald-300 hover:bg-emerald-400/10 disabled:cursor-not-allowed disabled:opacity-40">
                  {directoryUsed >= directoryCap ? "Limit reached" : "Add number"}
                </button>
              </div>
              {directoryError && <p className="mt-3 text-xs text-red-300">{directoryError}</p>}
              {addNumberOpen && (
                <div className="mt-4 grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
                  <div>
                    <input value={addNumber} onChange={(event) => setAddNumber(event.target.value)} placeholder="e.g. +91 9000000000" inputMode="tel" className="w-full rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2 text-sm text-white outline-none placeholder:text-zinc-600" />
                    <p className="mt-1 text-[10px] text-zinc-500">Include country code. India example: +91 followed by 10 digits.</p>
                  </div>
                  <input value={addNumberLabel} onChange={(event) => setAddNumberLabel(event.target.value)} placeholder="Label (optional)" className="rounded-lg border border-white/10 bg-white/[0.03] px-3 py-2 text-sm text-white outline-none placeholder:text-zinc-600" />
                  <button type="button" onClick={() => void handleAddNumber()} disabled={addingNumber || !addNumber.trim()} className="rounded-lg bg-emerald-400 px-3 py-2 text-xs font-semibold text-black disabled:opacity-40">{addingNumber ? "Adding..." : "Save"}</button>
                </div>
              )}
              {directoryEntries.length > 0 && <div className="mt-4 space-y-2">{directoryEntries.map((entry) => <div key={entry.id} className="flex items-center gap-3 rounded-lg border border-white/10 px-3 py-2 text-xs"><span className="min-w-0 flex-1 text-zinc-200">{entry.display_label || "WhatsApp number"}</span><span className="font-mono text-zinc-500">{entry.phone_number}</span><button type="button" onClick={() => void handleRemoveNumber(entry)} disabled={removingNumberId === entry.id} className="shrink-0 text-red-300 hover:text-red-200 disabled:opacity-40">{removingNumberId === entry.id ? "Removing…" : "Remove"}</button></div>)}</div>}
            </div>
          )}

          {view === "groups" && phones.some((phone) => !isPlaceholderPhone(phone.phone_number) || !isPlaceholderPhone(phone.phone_number_live)) ? (
            <div className="order-3 mb-8">
              <Section title="Message capture">
                <div className="space-y-6">
                  {phones
                    .filter((phone) => !isPlaceholderPhone(phone.phone_number) || !isPlaceholderPhone(phone.phone_number_live))
                    .map((phone) => (
                      <OnboardingGroupPanel
                        key={`active-groups-${phone.id}`}
                        phone={phone}
                        liveStatus={liveStatus}
                        onRefresh={refreshData}
                      />
                    ))}
                </div>
              </Section>
            </div>
          ) : view === "groups" && phones.length > 0 ? (
            <div className="order-3 mb-8 rounded-xl border border-white/10 p-4 text-xs text-zinc-500">
              Pair a WhatsApp phone to manage active groups.
            </div>
          ) : null}

          {/* Summary Stats - Compact */}
          {view === "groups" && <div className="order-1 grid lg:grid-cols-2 gap-4 mb-8">
            <Section title="Summary">
              <div className="grid grid-cols-2 gap-0 [&>*:nth-child(2n)]:border-l [&>*:nth-child(2n)]:border-white/10 [&>*:nth-child(n+3)]:border-t [&>*:nth-child(n+3)]:border-white/10">
                <StatBox icon={<Smartphone className="w-4 h-4 text-zinc-400" />} label="Phones" value={health.pending ? "Checking…" : health.unknown ? "Unavailable" : `${connectedCount}/${phones.length}`} />
                <StatBox icon={<MessageSquare className="w-4 h-4 text-zinc-400" />} label="Total Messages" value={displayMetric(totalMessages, progressAvailable || phoneMessageTotal > 0)} />
                <StatBox icon={<Zap className="w-4 h-4 text-zinc-400" />} label="Market opportunities" value={displayMetric(totalParsed, statsAvailable)} />
                <StatBox icon={<List className="w-4 h-4 text-zinc-400" />} label="Listings / Requirements" value={`${displayMetric(totalListings, statsAvailable)} / ${displayMetric(totalRequirements, statsAvailable)}`} />
              </div>
            </Section>

            <Section title="System Health">
              <div>
                <HealthRow label="WhatsApp" status={health.status} detail={health.detail} />
                <HealthRow
                  label="Market counters"
                  status={statsLoading ? "checking" : statsAvailable ? "healthy" : "warning"}
                  detail={statsLoading ? "Loading aggregate counts…" : statsAvailable ? `${totalParsed.toLocaleString()} market opportunities` : "Aggregate counts unavailable"}
                />
                <HealthRow
                  label="Messages saved"
                  status={statsLoading ? "checking" : !progressAvailable ? "warning" : "healthy"}
                  detail={statsLoading ? "Loading progress…" : !progressAvailable ? "Progress temporarily unavailable" : `${rawTotal.toLocaleString()} saved and searchable in chat`}
                />
                <HealthRow
                  label="Optional extraction"
                  status={statsLoading ? "checking" : !progressAvailable ? "warning" : "healthy"}
                  detail={statsLoading ? "Loading progress…" : !progressAvailable ? "Progress temporarily unavailable" : eligiblePending > 0 ? `${eligiblePending.toLocaleString()} awaiting extraction · pending messages stay searchable` : `Queue clear · ${recentlyProcessed1h} in last hour`}
                />
              </div>
            </Section>
          </div>}

          {/* Extraction Pipeline - Compact */}
          {view === "groups" && <div className="order-2"><Section title="Message syncing">
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-0 min-[640px]:grid-cols-3 min-[640px]:[&>*:nth-child(2n)]:border-l min-[640px]:[&>*:nth-child(2n)]:border-white/10">
                <StatBox icon={<Database className="w-4 h-4 text-zinc-400" />} label="Saved & searchable" value={displayMetric(rawTotal, progressAvailable)} />
                <StatBox icon={<Zap className="w-4 h-4 text-zinc-400" />} label="Extracted (optional)" value={progressAvailable ? rawProcessed.toLocaleString() : "—"} />
                <StatBox icon={<Clock className="w-4 h-4 text-zinc-400" />} label="Awaiting extraction" value={progressAvailable ? eligiblePending.toLocaleString() : "—"} />
              </div>
              {progressAvailable && rawTotal > 0 && (
                <div className="px-4 pb-2">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-xs font-medium text-zinc-500 uppercase tracking-wider">Extraction progress</span>
                    <span className="text-xs font-bold text-white">{extractionPct}%</span>
                  </div>
                  <div className="h-2 rounded-full bg-zinc-800 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-[var(--accent-primary)] transition-all duration-500"
                      style={{ width: `${Math.min(extractionPct, 100)}%` }}
                    />
                  </div>
                </div>
              )}
              <div className="px-4 pb-2 text-[11px] text-zinc-500">
                Saved messages are searchable in chat right away; extraction into structured listings is optional and awaiting extraction is not a fault. Cache: {extractionCacheRows.toLocaleString()} unique message extractions
              </div>
            </div>
          </Section></div>}

          {view === "groups" && <div className="order-5"><Section title="Last 10 messages read">
            <div className="divide-y divide-white/[0.06]">
              {recentParsedMessages.length ? recentParsedMessages.map((item) => (
                <div key={item.id} className="px-4 py-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold text-white">
                        {item.broker_name || item.building_name || item.group_name || "Parsed WhatsApp message"}
                      </div>
                      <div className="mt-1 truncate text-[11px] text-zinc-500">
                        {[
                          item.micro_market,
                          item.transaction_type,
                          item.group_name,
                          item.opportunity_count > 1 ? `${item.opportunity_count} opportunities` : "",
                        ].filter(Boolean).join(" · ") || "Structured extraction saved"}
                      </div>
                    </div>
                    <span className="shrink-0 text-right text-[10px] text-zinc-500">
                      <span className="block">Extracted {formatParsedTimestamp(item.created_at)}</span>
                      {item.raw_timestamp && item.raw_timestamp !== item.created_at && (
                        <span className="mt-0.5 block text-zinc-600">Source {formatParsedTimestamp(item.raw_timestamp)}</span>
                      )}
                    </span>
                  </div>
                  <div className="mt-2 line-clamp-2 text-[11px] leading-relaxed text-zinc-400">{item.raw_message || "No raw text available"}</div>
                </div>
              )) : <div className="px-4 py-4 text-xs text-zinc-500">No parsed messages returned yet.</div>}
            </div>
          </Section></div>}
        </div>
      )}
    </div>
  );
}

export default function LegacyConnectionsPage() {
  const router = useRouter();
  useEffect(() => { router.replace("/whatsapp?tab=numbers"); }, [router]);
  return null;
}
