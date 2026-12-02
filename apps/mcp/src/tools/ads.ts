import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { supabase } from "../supabase.ts";
import { fetchListingById, logToolCall } from "../data.ts";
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

// Campaign-safe fields only: never contact names, phones or group names.
const SAFE_LISTING_FIELDS = [
  "title", "building_name", "location", "sub_area", "area", "bhk", "price", "price_unit",
  "transaction_type", "property_type", "area_sqft", "furnishing", "floor", "possession", "availability",
] as const;

export function pickAdSafeFields(listing: Record<string, unknown>) {
  const out: Record<string, unknown> = {};
  for (const key of SAFE_LISTING_FIELDS) {
    const value = listing[key];
    if (value !== undefined && value !== null && value !== "") out[key] = value;
  }
  return out;
}

const DRAFT_COLUMNS = "id,title,listing_ref,headline,primary_text,description,call_to_action,audience,daily_budget_note,notes,status,created_at";

export function registerAdsTools(server: McpServer, context: ToolContext) {
  server.registerTool("ads_setup", {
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

  server.registerTool("ad_listing_brief", {
    description:
      "Read-only: campaign-safe facts for one listing (price, BHK, area, location, furnishing) so you can write ad copy. Contact names, phone numbers and group names are never returned. PropAI cannot confirm from here that the listing is the broker's own: ask the broker to confirm before drafting an ad for it.",
    inputSchema: {
      listing_id: z.string().describe("Listing id, as returned by market_search / listing_get"),
    },
  }, async (input) => {
    const tenantId = requireTenantId(context);
    await logToolCall(tenantId, "ad_listing_brief", input);
    const listing = await fetchListingById(input.listing_id, tenantId);
    if (!listing) return textResponse(`Listing "${input.listing_id}" not found.`, { listing: null });
    const facts = pickAdSafeFields(listing as unknown as Record<string, unknown>);
    return textResponse(
      "Campaign-safe listing facts. Use only these facts in the ad; do not invent others. Confirm with the broker that this is their own listing before saving a draft.",
      { listing_id: input.listing_id, facts, ownership_verified: false },
    );
  });

  server.registerTool("save_ad_draft", {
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
