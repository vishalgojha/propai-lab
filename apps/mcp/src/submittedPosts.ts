import { createHash } from "node:crypto";

/** Broker-submitted posts: private unless the broker shares one with other PropAI brokers.
 * Mirrors submitted_posts.py. Not WhatsApp capture; extraction stays off. */
export const SUBMITTED_SOURCE = "BROKER_SUBMITTED";
export const SUBMITTED_GROUP_LABEL = "Submitted by you";
export const SHARE_VERSION = "broker-submitted-post-share-v1";
const MIN_TEXT = 10;
const MAX_TEXT = 8000;

export function normalizeText(text: string): string {
  return String(text ?? "").normalize("NFKC").replace(/\r\n?/g, "\n").replace(/[^\P{C}\n\t]/gu, "").trim();
}

export function textHash(tenantId: string, text: string): string {
  const squashed = normalizeText(text).replace(/\s+/g, " ").toLowerCase();
  return createHash("sha256").update(`${tenantId}\n${squashed}`, "utf8").digest("hex");
}

function label(value: unknown, limit: number): string | null {
  const v = normalizeText(String(value ?? "")).replace(/\s+/g, " ").trim();
  return v.slice(0, limit) || null;
}

export function buildSubmittedRow(tenantId: string, text: string, opts: { posterName?: string; posterPhone?: string; note?: string; via?: string; now?: Date } = {}) {
  const clean = normalizeText(text);
  if (clean.length < MIN_TEXT) throw new Error("Post text is too short to save");
  if (clean.length > MAX_TEXT) throw new Error(`Post text is longer than ${MAX_TEXT} characters`);
  const stamp = (opts.now ?? new Date()).toISOString().replace(/\.\d{3}Z$/, "Z");
  return {
    tenant_id: tenantId,
    group_name: SUBMITTED_GROUP_LABEL,
    sender: label(opts.posterName, 120) || "Unknown poster",
    message: clean,
    message_hash: textHash(tenantId, clean),
    // raw_messages.message_uid is NOT NULL in the live table; unique per workspace and text.
    message_uid: `${SUBMITTED_SOURCE}::${tenantId}::${textHash(tenantId, clean)}`,
    message_type: "text",
    timestamp: stamp,
    synced_at: stamp,
    source: SUBMITTED_SOURCE,
    is_group: false,
    processed: false,
    extraction_suppressed: true,
    raw_payload: {
      submitted: true,
      claimed_poster_phone: label(opts.posterPhone, 32), // a claim, never the verified sender
      note: label(opts.note, 500),
      submitted_via: label(opts.via, 80),
    },
  };
}

export function publicPost(row: any, shared: boolean, includeText = true) {
  const payload = row?.raw_payload && typeof row.raw_payload === "object" ? row.raw_payload : {};
  return {
    id: row.id,
    source: "broker_submitted",
    private: !shared,
    share_scope: shared ? "brokers" : "private",
    extraction: row.extraction_suppressed ? "off" : "requested",
    submitted_at: row.timestamp,
    poster_name: row.sender,
    claimed_poster_phone: payload.claimed_poster_phone ?? null,
    note: payload.note ?? null,
    ...(includeText ? { text: row.message } : {}),
  };
}

type Db = { from: (t: string) => any; rpc: (n: string, p: any) => any };

async function sharedIds(db: Db, tenantId: string, ids: number[]): Promise<Set<number>> {
  if (!ids.length) return new Set();
  const { data, error } = await db.from("broker_submitted_post_shares").select("raw_message_id,revoked_at").eq("organization_id", tenantId).in("raw_message_id", ids);
  if (error) throw new Error(error.message);
  return new Set((data || []).filter((r: any) => !r.revoked_at).map((r: any) => Number(r.raw_message_id)));
}

async function setShare(db: Db, tenantId: string, actor: string, rawId: number, shared: boolean) {
  const { error } = await db.rpc("broker_submitted_post_set_share", { p_tenant: tenantId, p_raw: rawId, p_actor: actor || null, p_version: SHARE_VERSION, p_shared: shared });
  if (error) throw new Error(error.message);
}

export async function submitPost(db: Db, input: { tenantId: string; actor: string; text: string; posterName?: string; posterPhone?: string; note?: string; share: "private" | "brokers"; confirmed: boolean; via?: string; sharingEnabled?: boolean }) {
  if (!input.tenantId) throw new Error("Tenant scope is required");
  if (!input.confirmed) throw new Error("Saving a post requires the broker's explicit confirmation");
  const row = buildSubmittedRow(input.tenantId, input.text, { posterName: input.posterName, posterPhone: input.posterPhone, note: input.note, via: input.via });
  const cols = "id,sender,message,timestamp,raw_payload,extraction_suppressed";
  const found = await db.from("raw_messages").select(cols).eq("tenant_id", input.tenantId).eq("source", SUBMITTED_SOURCE).eq("message_hash", row.message_hash).limit(1).maybeSingle();
  if (found.error) throw new Error(found.error.message);
  if (found.data) {
    // A repeat never changes sharing.
    const shared = (await sharedIds(db, input.tenantId, [Number(found.data.id)])).has(Number(found.data.id));
    return { ok: true, idempotent_replay: true, post: publicPost(found.data, shared, false) };
  }
  // Same gate as the REST API: fail before saving anything if sharing cannot take effect.
  if (input.share === "brokers" && !input.sharingEnabled) throw new Error("Sharing with other brokers is not enabled");
  const ins = await db.from("raw_messages").insert(row).select(cols).single();
  if (ins.error || !ins.data) throw new Error(ins.error?.message || "The post could not be saved");
  let shared = false;
  let shareFailed = false;
  if (input.share === "brokers") {
    try { await setShare(db, input.tenantId, input.actor, Number(ins.data.id), true); shared = true; } catch { shareFailed = true; }
  }
  return { ok: true, idempotent_replay: false, ...(shareFailed ? { share_failed: true } : {}), post: publicPost(ins.data, shared, false) };
}

export async function listPosts(db: Db, input: { tenantId: string; limit?: number; q?: string }) {
  if (!input.tenantId) throw new Error("Tenant scope is required");
  const limit = Math.min(Math.max(Math.floor(input.limit ?? 20), 1), 50);
  let query = db.from("raw_messages").select("id,sender,message,timestamp,raw_payload,extraction_suppressed").eq("tenant_id", input.tenantId).eq("source", SUBMITTED_SOURCE);
  const term = String(input.q || "").replace(/[%_\\,()]/g, " ").trim();
  if (term) query = query.ilike("message", `%${term}%`);
  const { data, error } = await query.order("id", { ascending: false }).limit(limit);
  if (error) throw new Error(error.message);
  const rows = data || [];
  const shared = await sharedIds(db, input.tenantId, rows.map((r: any) => Number(r.id)));
  return { posts: rows.map((r: any) => publicPost(r, shared.has(Number(r.id)))), count: rows.length };
}

export async function changeShare(db: Db, input: { tenantId: string; actor: string; postId: number; shared: boolean; confirmed: boolean; sharingEnabled?: boolean }) {
  if (!input.confirmed) throw new Error("Changing who can see a post requires the broker's explicit confirmation");
  // Turning sharing on needs the shared-search feature; ending a share is always allowed.
  if (input.shared && !input.sharingEnabled) throw new Error("Sharing with other brokers is not enabled");
  const { data, error } = await db.from("raw_messages").select("id").eq("tenant_id", input.tenantId).eq("source", SUBMITTED_SOURCE).eq("id", input.postId).limit(1).maybeSingle();
  if (error) throw new Error(error.message);
  if (!data) throw new Error("Submitted post not found in this workspace");
  await setShare(db, input.tenantId, input.actor, input.postId, input.shared);
  return { ok: true, post_id: input.postId, share_scope: input.shared ? "brokers" : "private" };
}
