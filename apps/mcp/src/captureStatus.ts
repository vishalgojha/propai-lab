import { supabase } from "./supabase.ts";

// Capture-paused visibility, shared with the app banner and the REST API via
// the whatsapp_capture_attention database function: when a broker's Allow +
// group-selection confirmation goes stale, capture stops and every read
// surface must say so instead of silently serving old data.

export type CaptureAttention = {
  status?: string;
  capture_paused?: boolean;
  selected_group_count?: number;
  message?: string;
};

type CaptureStatusFetcher = (tenantId: string) => Promise<CaptureAttention | null>;

const defaultFetcher: CaptureStatusFetcher = async (tenantId) => {
  try {
    const { data, error } = await supabase.rpc("whatsapp_capture_attention", { p_tenant: tenantId });
    if (error) return null;
    return (data ?? null) as CaptureAttention | null;
  } catch {
    return null;
  }
};

let fetcher: CaptureStatusFetcher = defaultFetcher;

/** Test hook: replace the status lookup. Pass null to restore the default. */
export function __setCaptureStatusFetcherForTests(f: CaptureStatusFetcher | null): void {
  fetcher = f ?? defaultFetcher;
}

const CACHE_TTL_MS = 60_000;
const cache = new Map<string, { at: number; note: string }>();

/**
 * One-line notice for read tools when the tenant's capture is paused, or ""
 * when capture is healthy or the status cannot be read. Fail-open by design:
 * a status hiccup must never break a search.
 */
export async function capturePausedNotice(tenantId: string): Promise<string> {
  const key = String(tenantId || "").trim();
  if (!key) return "";
  const cached = cache.get(key);
  if (cached && Date.now() - cached.at < CACHE_TTL_MS) return cached.note;
  let note = "";
  const state = await fetcher(key);
  if (state && state.capture_paused === true) {
    const selected = Number.isFinite(state.selected_group_count) ? Number(state.selected_group_count) : 0;
    note = `⚠️ WhatsApp group capture is PAUSED for this workspace (${selected} group(s) currently confirmed). The broker must open the PropAI app, tap Allow and confirm their group selection again before anything new is captured. The results below may be stale: say so plainly and tell the user to finish the Allow + group selection, never present this data as current.`;
  }
  cache.set(key, { at: Date.now(), note });
  return note;
}

/** Reset the per-tenant notice cache. Exported for tests. */
export function resetCaptureStatusCache(): void {
  cache.clear();
}
