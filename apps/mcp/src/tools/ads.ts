import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { supabase } from "../supabase.ts";
import { logToolCall } from "../data.ts";
import type { ToolContext } from "../types.js";

function textResponse(text: string, structured?: unknown) {
  return {
    content: [{ type: "text" as const, text }],
    structuredContent: structured as Record<string, unknown> | undefined,
  };
}

function requireTenantId(context?: ToolContext) {
  const id = context?.user?.tenant_id;
  if (!id) throw new Error("Authenticated organization scope is required");
  return id;
}

const API_BASE = () => (process.env.PROPAI_API_URL || "https://api.propai.live").replace(/\/$/, "");

function serviceToken() {
  return (
    process.env.PROPAI_INTERNAL_TOKEN ||
    process.env.SUPABASE_SERVICE_ROLE_KEY ||
    process.env.SUPABASE_SERVICE_KEY ||
    ""
  ).trim();
}

function requireUserId(context?: ToolContext) {
  const id = context?.user?.id;
  if (!id) throw new Error("Authenticated user is required");
  return id;
}

// Read-only calls to the PropAI API for data only it can see (own-listing
// proof and the encrypted Meta connection). Scope is passed from the
// authenticated MCP session, never from tool input.
export async function adsApiPost(path: string, body: Record<string, unknown>) {
  const token = serviceToken();
  if (!token) throw new Error("Ads service is not configured");
  const res = await fetch(`${API_BASE()}/api/internal/ads/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-PropAI-Internal-Token": token },
    body: JSON.stringify(body),
  });
  const data: any = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(String(data?.detail || `Ads service error (${res.status})`));
  return data;
}

const DRAFT_COLUMNS = "id,title,listing_ref,headline,primary_text,description,call_to_action,audience,daily_budget_note,notes,status,created_at";

export function registerAdsTools(server: McpServer, context: ToolContext) {
  server.registerTool("ads_setup", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description:
      "Read-only: this workspace's saved Meta Ads setup (page, ad account, currency, timezone, default daily budget, connection status). No tokens are returned. Use it before drafting an ad.",
    inputSchema: {},
  }, async () => {
    const tenantId = requireTenantId(context);
    await logToolCall(tenantId, "ads_setup", {});
    const { data, error } = await supabase
      .from("social_flow_meta_settings")
      .select("page_id,ad_account_id,destination,currency,timezone,default_daily_budget,setup_status,meta_connection_status")
      .eq("tenant_id", tenantId)
      .maybeSingle();
    if (error) throw new Error(error.message);
    const setup = data || { setup_status: "needs_setup", meta_connection_status: "not_connected" };
    return textResponse(
      `Ads setup: ${setup.setup_status}; Meta ${setup.meta_connection_status}. Read-only. Nothing is published from this tool.`,
      { setup },
    );
  });

  server.registerTool("ad_my_listings", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description:
      "Read-only: the broker's OWN open listings (proved from their own WhatsApp messages), with campaign-safe facts. Contact names, phones and group names are never returned. Use source_schema and source_id with ad_listing_brief.",
    inputSchema: { limit: z.number().int().min(1).max(50).optional().default(20) },
  }, async (input) => {
    const tenantId = requireTenantId(context);
    const userId = requireUserId(context);
    await logToolCall(tenantId, "ad_my_listings", input);
    const data = await adsApiPost("my-listings", { tenant_id: tenantId, user_id: userId, limit: input.limit });
    return textResponse(`${data.count} of your own open listing(s). Read-only.`, data);
  });

  server.registerTool("ad_listing_brief", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description:
      "Read-only: campaign-safe facts for one of the broker's OWN listings (price, BHK, area, location, furnishing) so you can write ad copy. Refuses listings that are not the broker's own or are closed. Never returns contacts or group names.",
    inputSchema: {
      source_schema: z.string().min(1).max(80).describe("From ad_my_listings"),
      source_id: z.number().int().min(1).describe("From ad_my_listings"),
    },
  }, async (input) => {
    const tenantId = requireTenantId(context);
    const userId = requireUserId(context);
    await logToolCall(tenantId, "ad_listing_brief", input);
    try {
      const data = await adsApiPost("listing-brief", { tenant_id: tenantId, user_id: userId, ...input });
      return textResponse("Campaign-safe facts of your own listing. Use only these facts in the ad; do not invent others.", data);
    } catch (e) {
      return { isError: true, content: [{ type: "text" as const, text: (e as Error).message }] };
    }
  });

  server.registerTool("ads_meta_read", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: true },
    description:
      "Read-only: use the broker's connected Meta Ads account to read campaigns and reports. Call with no 'tool' to list the read-only Meta tools available, then call again with tool and arguments. Only read-only Meta tools are allowed; creating, pausing, budget changes and publishing are not available here.",
    inputSchema: {
      tool: z.string().max(120).optional().describe("Name from the list; omit to list available read tools"),
      arguments: z.record(z.string(), z.any()).optional(),
    },
  }, async (input) => {
    const tenantId = requireTenantId(context);
    const userId = requireUserId(context);
    await logToolCall(tenantId, "ads_meta_read", { tool: input.tool });
    try {
      const data = await adsApiPost("meta-read", { tenant_id: tenantId, user_id: userId, tool: input.tool, arguments: input.arguments });
      return textResponse(data.message || (input.tool ? "Meta read result." : "Read-only Meta tools available."), data);
    } catch (e) {
      return { isError: true, content: [{ type: "text" as const, text: (e as Error).message }] };
    }
  });

  server.registerTool("save_ad_draft", {
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
    description:
      "Save an ad draft (copy and audience idea) in this workspace. DRAFT ONLY: nothing is sent to Meta, no campaign is created, no money is spent. Publishing is not available through this tool.",
    inputSchema: {
      title: z.string().min(1).max(120).describe("Short name for the draft"),
      listing_ref: z.string().max(200).optional().describe("Listing id this ad is about"),
      headline: z.string().max(200).optional(),
      primary_text: z.string().max(2000).optional(),
      description: z.string().max(500).optional(),
      call_to_action: z.string().max(60).optional(),
      audience: z.string().max(1000).optional().describe("Audience idea, labelled as a hypothesis"),
      daily_budget_note: z.string().max(200).optional(),
      notes: z.string().max(2000).optional(),
    },
  }, async (input) => {
    const tenantId = requireTenantId(context);
    await logToolCall(tenantId, "save_ad_draft", { title: input.title });
    const { data, error } = await supabase
      .from("social_flow_ad_drafts")
      .insert({ tenant_id: tenantId, ...input })
      .select(DRAFT_COLUMNS)
      .single();
    if (error) throw new Error(error.message);
    return textResponse(`DRAFT saved (id ${data.id}). Nothing was sent to Meta and nothing is live.`, { draft: data });
  });

  server.registerTool("list_ad_drafts", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Read-only: list this workspace's saved ad drafts, newest first.",
    inputSchema: { limit: z.number().int().min(1).max(50).optional().default(20) },
  }, async (input) => {
    const tenantId = requireTenantId(context);
    await logToolCall(tenantId, "list_ad_drafts", input);
    const { data, error } = await supabase
      .from("social_flow_ad_drafts")
      .select(DRAFT_COLUMNS)
      .eq("tenant_id", tenantId)
      .eq("status", "draft")
      .order("created_at", { ascending: false })
      .limit(input.limit);
    if (error) throw new Error(error.message);
    return textResponse(`${(data || []).length} ad draft(s).`, { drafts: data || [] });
  });
}
