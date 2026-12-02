import assert from "node:assert/strict";
import test, { mock } from "node:test";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";

const inserted: any[] = [];
const rows: any[] = [];
function chain(table: string): any {
  const state: any = { filters: {} };
  const c: any = {
    select: () => c,
    eq: (k: string, v: unknown) => { state.filters[k] = v; return c; },
    order: () => c, limit: () => c,
    insert: (row: any) => { state.row = { id: "draft-1", status: "draft", created_at: "now", ...row }; inserted.push(state.row); return c; },
    maybeSingle: async () => ({ data: table === "social_flow_meta_settings" ? { currency: "INR", setup_status: "needs_setup", meta_connection_status: "not_connected" } : null, error: null }),
    single: async () => ({ data: state.row, error: null }),
    then: (res: any) => res({ data: rows.filter((r) => r.tenant_id === state.filters.tenant_id), error: null }),
  };
  return c;
}
mock.module("./supabase.js", { namedExports: { supabase: { from: chain } } });
mock.module("./data.js", { namedExports: { logToolCall: async () => {} } });
process.env.SUPABASE_SERVICE_KEY = "svc";
const apiCalls: { url: string; token: string | null; body: any }[] = [];
globalThis.fetch = (async (url: any, init: any) => {
  const body = JSON.parse(init.body);
  apiCalls.push({ url: String(url), token: init.headers["X-PropAI-Internal-Token"], body });
  const path = String(url).split("/api/internal/ads/")[1];
  const json = (o: any, status = 200) => new Response(JSON.stringify(o), { status });
  if (path === "my-listings") return json({ count: 1, listings: [{ source_schema: "s", source_id: 5, title: "2BHK Bandra", details: { bhk: 2 } }] });
  if (path === "listing-brief") return body.source_id === 5 ? json({ source_schema: "s", source_id: 5, title: "2BHK Bandra", details: { bhk: 2 } }) : json({ detail: "That listing is not one of your own listings" }, 404);
  if (path === "meta-read") return json(body.tool ? { connected: true, result: { content: "campaign rows" } } : { connected: true, available: true, tools: [{ name: "get_campaigns", description: "read" }] });
  return json({}, 404);
}) as any;
const { registerAdsTools } = await import("./tools/ads.js");

async function connect(tenant: string | undefined) {
  const server = new McpServer({ name: "t", version: "1" });
  registerAdsTools(server, { user: { id: "user-1", tenant_id: tenant } } as any);
  const client = new Client({ name: "c", version: "1" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await Promise.all([server.connect(a), client.connect(b)]);
  return client;
}

test("tools run over MCP, tenant scoped, read-only or draft only", async () => {
  const client = await connect("tenant-a");
  const names = (await client.listTools()).tools.map((t) => t.name).sort();
  assert.deepEqual(names, ["ad_listing_brief", "ad_my_listings", "ads_meta_read", "ads_setup", "list_ad_drafts", "save_ad_draft"]);
  const mine: any = await client.callTool({ name: "ad_my_listings", arguments: {} });
  console.log("EXAMPLE ad_my_listings ->", JSON.stringify(mine.structuredContent));
  assert.equal(apiCalls[0].body.tenant_id, "tenant-a");
  assert.equal(apiCalls[0].body.user_id, "user-1");
  assert.equal(apiCalls[0].token, "svc");
  const brief: any = await client.callTool({ name: "ad_listing_brief", arguments: { source_schema: "s", source_id: 5 } });
  console.log("EXAMPLE ad_listing_brief ->", JSON.stringify(brief.structuredContent));
  const notMine: any = await client.callTool({ name: "ad_listing_brief", arguments: { source_schema: "s", source_id: 99 } });
  console.log("EXAMPLE ad_listing_brief (not own) ->", notMine.content[0].text);
  assert.equal(notMine.isError, true);
  const list: any = await client.callTool({ name: "ads_meta_read", arguments: {} });
  console.log("EXAMPLE ads_meta_read ->", JSON.stringify(list.structuredContent));
  const saved: any = await client.callTool({ name: "save_ad_draft", arguments: { title: "Bandra 2BHK", headline: "2BHK in Bandra" } });
  console.log("EXAMPLE save_ad_draft ->", JSON.stringify(saved.content[0].text));
  assert.equal(inserted[0].tenant_id, "tenant-a");
  const none = await connect(undefined);
  const bad: any = await none.callTool({ name: "ads_setup", arguments: {} });
  assert.equal(bad.isError, true);
});
