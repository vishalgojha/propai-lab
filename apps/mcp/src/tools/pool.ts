import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { logToolCall } from "../data.ts";
import type { ToolContext } from "../types.js";

const API_BASE = () => (process.env.PROPAI_API_URL || "https://api.propai.live").replace(/\/$/, "");
function serviceToken() {
  return (process.env.PROPAI_INTERNAL_TOKEN || process.env.SUPABASE_SERVICE_ROLE_KEY || process.env.SUPABASE_SERVICE_KEY || "").trim();
}

export function registerPoolTools(server: McpServer, context: ToolContext) {
  server.registerTool("pool_search", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description:
      "Search the SHARED POOL: property group messages that other PropAI brokers chose to share with all brokers. Every broker can use it, including brokers who share no groups. Use it for market-wide questions; the other message tools only read this broker's own feed. The pool is forward-only: it starts 28 Nov 2026 and holds only messages posted after each group was shared, never older history, so do not call it a full market history. Results are consented group messages, plus listings that brokers chose to share from their own inventory (source broker_shared_listing, with the contact that broker chose to show). Never private chats or private cards. Contacts are masked unless the source opted in. Results are original unverified posts, not confirmed inventory. Give a building or locality, or at least two of property_type, transaction, bedrooms.",
    inputSchema: {
      building: z.string().max(100).optional().describe("Building name, e.g. Lodha World One"),
      locality: z.string().max(100).optional().describe("Locality, e.g. Bandra West"),
      property_type: z.enum(["apartment", "penthouse", "villa", "bungalow", "office", "shop", "warehouse", "plot"]).optional(),
      transaction: z.enum(["sale", "rent", "lease", "requirement"]).optional(),
      bedrooms: z.number().int().min(1).max(20).optional(),
      days: z.number().int().min(1).max(90).optional().describe("How many days back, default 30, max 90"),
      limit: z.number().int().min(1).max(20).optional().describe("Default 10, max 20"),
      cursor: z.string().max(1800).optional().describe("next_cursor from the previous page, same criteria"),
    },
  }, async (input) => {
    const tenantId = context?.user?.tenant_id;
    const userId = context?.user?.id;
    if (!tenantId || !userId) throw new Error("Authenticated workspace and user are required");
    const token = serviceToken();
    if (!token) throw new Error("Pool search is not configured");
    await logToolCall(tenantId, "pool_search", { has_building: !!input.building, has_locality: !!input.locality });
    const criteria: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(input)) if (v !== undefined && v !== "") criteria[k] = v;
    const res = await fetch(`${API_BASE()}/api/internal/market/pool-search`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-PropAI-Internal-Token": token },
      body: JSON.stringify({ tenant_id: tenantId, user_id: userId, criteria }),
    });
    const data: any = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(String(data?.detail || `Pool search error (${res.status})`));
    const n = Array.isArray(data.results) ? data.results.length : 0;
    return {
      content: [{ type: "text" as const, text: `Shared pool (from 28 Nov 2026, forward-only): ${n} result(s).\n` + JSON.stringify(data) }],
      structuredContent: data as Record<string, unknown>,
    };
  });
}
