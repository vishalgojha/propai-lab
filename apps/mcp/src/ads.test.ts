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
mock.module("./data.js", {
  namedExports: {
    logToolCall: async () => {},
    fetchListingById: async (id: string, tenant: string) =>
      tenant === "tenant-a" && id === "L1"
        ? { title: "2BHK Bandra", bhk: "2", price: "1.2 cr", location: "Bandra", primary_contact_name: "Secret", contact_number: "9999", source_group: "G" }
        : null,
  },
});
const { registerAdsTools, pickAdSafeFields } = await import("./tools/ads.js");

async function connect(tenant: string | undefined) {
  const server = new McpServer({ name: "t", version: "1" });
  registerAdsTools(server, { user: { id: "u", tenant_id: tenant } } as any);
  const client = new Client({ name: "c", version: "1" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await Promise.all([server.connect(a), client.connect(b)]);
  return client;
}

test("ad brief strips contact and group fields", () => {
  const out = pickAdSafeFields({ title: "2BHK", bhk: "2", price: "1.2 cr", primary_contact_name: "X", contact_number: "999", source_group: "G", location: "Bandra" });
  assert.deepEqual(Object.keys(out).sort(), ["bhk", "location", "price", "title"]);
});

test("tools run over MCP, tenant scoped, draft only", async () => {
  const client = await connect("tenant-a");
  const names = (await client.listTools()).tools.map((t) => t.name).sort();
  assert.deepEqual(names, ["ad_listing_brief", "ads_setup", "list_ad_drafts", "save_ad_draft"]);
  const brief: any = await client.callTool({ name: "ad_listing_brief", arguments: { listing_id: "L1" } });
  console.log("EXAMPLE ad_listing_brief ->", JSON.stringify(brief.structuredContent));
  assert.equal(JSON.stringify(brief).includes("9999"), false);
  const other = await connect("tenant-b");
  const miss: any = await other.callTool({ name: "ad_listing_brief", arguments: { listing_id: "L1" } });
  assert.equal(miss.structuredContent.listing, null);
  const saved: any = await client.callTool({ name: "save_ad_draft", arguments: { title: "Bandra 2BHK", headline: "2BHK in Bandra" } });
  console.log("EXAMPLE save_ad_draft ->", JSON.stringify(saved.content[0].text));
  assert.equal(inserted[0].tenant_id, "tenant-a");
  const none = await connect(undefined);
  const bad: any = await none.callTool({ name: "ads_setup", arguments: {} });
  assert.equal(bad.isError, true);
});
