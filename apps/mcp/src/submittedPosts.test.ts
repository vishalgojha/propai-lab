import assert from "node:assert/strict";
import test from "node:test";
import { buildSubmittedRow, changeShare, listPosts, submitPost, textHash } from "./submittedPosts.ts";

const TEXT = "2BHK for rent Bandra West, 85k, furnished. Call for details.";

class Q {
  filters: Record<string, any> = {}; mode = "select"; payload: any; constructor(private db: any, private t: string) {}
  select() { return this; } insert(p: any) { this.mode = "insert"; this.payload = p; return this; }
  eq(c: string, v: any) { this.filters[c] = v; return this; }
  in(c: string, v: any[]) { this.filters[c + "__in"] = v; return this; }
  ilike(c: string, v: string) { this.filters[c + "__ilike"] = v.replace(/%/g, "").toLowerCase(); return this; }
  order() { return this; } limit() { return this; }
  match(r: any) {
    return Object.entries(this.filters).every(([k, v]) => k.endsWith("__in") ? (v as any[]).includes(r[k.slice(0, -4)]) : k.endsWith("__ilike") ? String(r[k.slice(0, -7)] || "").toLowerCase().includes(v as string) : r[k] === v);
  }
  run() {
    if (this.t === "broker_submitted_post_shares") return { data: this.db.shares.filter((r: any) => this.match(r)), error: null };
    if (this.mode === "insert") { const row = { ...this.payload, id: 501 }; this.db.rows.push(row); return { data: row, error: null }; }
    return { data: this.db.rows.filter((r: any) => this.match(r)), error: null };
  }
  maybeSingle() { const r = this.run(); return Promise.resolve({ data: Array.isArray(r.data) ? r.data[0] ?? null : r.data, error: null }); }
  single() { return Promise.resolve(this.run()); }
  then(res: any, rej: any) { return Promise.resolve(this.run()).then(res, rej); }
}
function fakeDb(rpcFails = false) {
  const db: any = { rows: [] as any[], shares: [] as any[], rpcs: [] as any[] };
  db.from = (t: string) => new Q(db, t);
  db.rpc = async (n: string, p: any) => {
    db.rpcs.push([n, p]);
    if (rpcFails) return { error: { message: "off" } };
    db.shares = db.shares.filter((r: any) => r.raw_message_id !== p.p_raw);
    db.shares.push({ raw_message_id: p.p_raw, organization_id: p.p_tenant, revoked_at: p.p_shared ? null : "now" });
    return { error: null };
  };
  return db;
}
const base = { tenantId: "t1", actor: "u1", text: TEXT, share: "private" as const, confirmed: true };

test("hash matches the Python side and is tenant scoped", () => {
  assert.equal(textHash("t1", TEXT), "8304c4d201ececee8cb905375f31afa7b38834bd7113d9b04afe74f22019659d");
  assert.notEqual(textHash("t1", TEXT), textHash("t2", TEXT));
  assert.equal(textHash("t1", TEXT), textHash("t1", `  ${TEXT.replace(/ /g, "  ")}\n`));
});

test("row carries a workspace-unique message_uid because the live table requires it", () => {
  const a: any = buildSubmittedRow("t1", TEXT);
  const b: any = buildSubmittedRow("t2", TEXT);
  assert.ok(String(a.message_uid).startsWith("BROKER_SUBMITTED::t1::"));
  assert.notEqual(a.message_uid, b.message_uid);
});

test("row is private, unextracted, not a group row, phone only a claim", () => {
  const r: any = buildSubmittedRow("t1", TEXT, { posterPhone: "98200 00000" });
  assert.equal(r.source, "BROKER_SUBMITTED"); assert.equal(r.is_group, false); assert.equal(r.extraction_suppressed, true);
  assert.equal("sender_phone" in r, false); assert.equal(r.raw_payload.claimed_poster_phone, "98200 00000");
  assert.throws(() => buildSubmittedRow("t1", "hi")); assert.throws(() => buildSubmittedRow("t1", "x".repeat(9000)));
});

test("needs confirmation; default save is private with no share call; repeat is a no-op", async () => {
  const db = fakeDb();
  await assert.rejects(submitPost(db, { ...base, confirmed: false }));
  assert.equal(db.rows.length, 0);
  const out: any = await submitPost(db, base);
  assert.equal(out.post.share_scope, "private"); assert.equal(db.rpcs.length, 0); assert.equal("text" in out.post, false);
  const again: any = await submitPost(db, { ...base, share: "brokers", sharingEnabled: true });
  assert.equal(again.idempotent_replay, true); assert.equal(again.post.share_scope, "private"); assert.equal(db.rows.length, 1); assert.equal(db.rpcs.length, 0);
});

test("share=brokers records a per-post share; failure leaves it private and says so", async () => {
  const db = fakeDb();
  const out: any = await submitPost(db, { ...base, share: "brokers", sharingEnabled: true });
  assert.equal(out.post.share_scope, "brokers");
  assert.deepEqual(db.rpcs[0][1], { p_tenant: "t1", p_raw: 501, p_actor: "u1", p_version: "broker-submitted-post-share-v1", p_shared: true });
  const bad: any = await submitPost(fakeDb(true), { ...base, share: "brokers", sharingEnabled: true });
  assert.equal(bad.share_failed, true); assert.equal(bad.post.share_scope, "private");
});

test("change share needs confirmation and an own-workspace post; list shows state and filters", async () => {
  const db = fakeDb();
  await submitPost(db, { ...base, share: "brokers", sharingEnabled: true });
  await assert.rejects(changeShare(db, { tenantId: "t1", actor: "u1", postId: 501, shared: false, confirmed: false }));
  await assert.rejects(changeShare(db, { tenantId: "t2", actor: "u9", postId: 501, shared: true, confirmed: true, sharingEnabled: true }));
  assert.equal(((await listPosts(db, { tenantId: "t1" })) as any).posts[0].share_scope, "brokers");
  await changeShare(db, { tenantId: "t1", actor: "u1", postId: 501, shared: false, confirmed: true });
  assert.equal(((await listPosts(db, { tenantId: "t1" })) as any).posts[0].share_scope, "private");
  assert.equal((await listPosts(db, { tenantId: "t1", q: "bandra" })).count, 1);
  assert.equal((await listPosts(db, { tenantId: "t1", q: "zzzz" })).count, 0);
  assert.equal((await listPosts(db, { tenantId: "t2" })).count, 0);
});

test("sharing needs the shared-search feature, same as the REST API; ending a share never does", async () => {
  const off = fakeDb();
  await assert.rejects(submitPost(off, { ...base, share: "brokers" }), /not enabled/);
  assert.equal(off.rows.length, 0); assert.equal(off.rpcs.length, 0);
  const priv: any = await submitPost(off, base);
  assert.equal(priv.post.share_scope, "private");
  await assert.rejects(changeShare(off, { tenantId: "t1", actor: "u1", postId: 501, shared: true, confirmed: true }), /not enabled/);
  assert.equal(off.rpcs.length, 0);
  const on = fakeDb();
  await submitPost(on, { ...base, share: "brokers", sharingEnabled: true });
  const ended: any = await changeShare(on, { tenantId: "t1", actor: "u1", postId: 501, shared: false, confirmed: true });
  assert.equal(ended.share_scope, "private");
});
