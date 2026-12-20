import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { fetchListingById, getStaleInventory, logToolCall, normalizeAvailabilityStatus, verifyListingAvailability } from "../data.ts";
import type { ToolContext } from "../types.js";
import { deprecatedAlias } from "../compat.ts";
import { formatCurrencyCr } from "../format.ts";

function textResponse(text: string, structured?: unknown) {
  return {
    content: [{ type: "text" as const, text }],
    structuredContent: structured as Record<string, unknown> | undefined,
  };
}

function brokerId(context?: ToolContext) {
  return context?.user?.broker_id || context?.user?.id;
}

function requireTenantId(context?: ToolContext) {
  const id = context?.user?.tenant_id;
  if (!id) throw new Error("Authenticated organization scope is required");
  return id;
}

export function registerListingTools(server: McpServer, context: ToolContext) {
  server.registerTool("listing_get", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get full details for a specific listing by ID — price, location, broker, description",
    inputSchema: {
      listing_id: z.string().describe("The listing source_message_id"),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "listing_get", input);
    const listing = await fetchListingById(input.listing_id, requireTenantId(context));
    if (!listing) return textResponse(`Listing "${input.listing_id}" not found.`, { listing: null });
    return textResponse(
      `${listing.title || "Listing"} — ${formatCurrencyCr(listing.price)} · ${listing.bhk || "?"} BHK · ${listing.sub_area || listing.area || listing.location || ""}${listing.primary_contact_name ? ` · ${listing.primary_contact_name}` : ""} · posted ${listing.first_seen || listing.created_at || "date unavailable"} · last seen ${listing.last_seen || "date unavailable"}`,
      listing,
    );
  });

  server.registerTool("get_listing", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get full details for a listing by ID — ChatGPT-compatible alias for listing_get",
    inputSchema: {
      listing_id: z.string().describe("The listing source_message_id"),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "get_listing", input);
    const listing = await fetchListingById(input.listing_id, requireTenantId(context));
    if (!listing) return textResponse(`Listing "${input.listing_id}" not found.`, { listing: null });
    return textResponse(
      `${listing.title || "Listing"} — ${formatCurrencyCr(listing.price)} · ${listing.bhk || "?"} BHK · ${listing.sub_area || listing.area || listing.location || ""}${listing.primary_contact_name ? ` · ${listing.primary_contact_name}` : ""}`,
      deprecatedAlias(listing, "listing_get"),
    );
  });

  server.registerTool("listing_similar", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Find similar listings by location, BHK, or budget",
    inputSchema: {
      location: z.string().optional(),
      bhk: z.number().optional(),
      max_budget_cr: z.number().optional(),
      property_type: z.enum(["sale", "rent", "lease", "all"]).optional().default("sale"),
      limit: z.number().optional().default(10),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "listing_similar", input);
    return textResponse("Use market_search with location + BHK to find similar listings.", { filters: input });
  });

  server.registerTool("listing_history", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get the history of a listing — first seen, source, and metadata",
    inputSchema: {
      listing_id: z.string().describe("The listing ID"),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "listing_history", input);
    const listing = await fetchListingById(input.listing_id, requireTenantId(context));
    if (!listing) return textResponse(`Listing "${input.listing_id}" not found.`, { listing: null });
    return textResponse(
      `Listing ${input.listing_id}: posted ${listing.first_seen || listing.created_at || "date unavailable"}, last seen ${listing.last_seen || "date unavailable"}, source: ${listing.source_group_name || listing.listing_type || "unknown"}`,
      { listing },
    );
  });

  const contactBroker = async (input: { listing_id: string }, toolName: string, deprecated = false) => {
    const id = brokerId(context);
    await logToolCall(id, toolName, input);
    const listing = await fetchListingById(input.listing_id, requireTenantId(context));
    if (!listing) return textResponse(`Listing "${input.listing_id}" not found.`, { listing: null });
    const broker = listing.primary_contact_name || "Unknown";
    const phone = listing.primary_contact_number || "";
    const waLink = listing.primary_contact_wa || (phone ? `https://wa.me/91${phone.replace(/\D/g, "").slice(-10)}` : null);
    const payload = { broker_name: broker, phone, wa_link: waLink };
    return textResponse(
      `Listed by ${broker}${phone ? ` · ${phone}` : ""}${waLink ? `\nChat: ${waLink}` : ""}`,
      deprecated ? deprecatedAlias(payload, "listing_contact_broker") : payload,
    );
  };

  server.registerTool("listing_contact_broker", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get the broker/contact info for a listing — name, phone, WhatsApp link",
    inputSchema: {
      listing_id: z.string().describe("The listing ID"),
    },
  }, async (input) => contactBroker(input, "listing_contact_broker"));

  server.registerTool("listing_contactBroker", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Deprecated 30-day alias for listing_contact_broker.",
    inputSchema: { listing_id: z.string().describe("The listing ID") },
  }, async (input) => contactBroker(input, "listing_contactBroker", true));

  server.registerTool("listing_timeline", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get listing timeline — created date and metadata",
    inputSchema: {
      listing_id: z.string().describe("The listing ID"),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "listing_timeline", input);
    const listing = await fetchListingById(input.listing_id, requireTenantId(context));
    if (!listing) return textResponse(`Listing "${input.listing_id}" not found.`, { listing: null });
    return textResponse(
      `Listing ${input.listing_id}: posted ${listing.first_seen || listing.created_at || "date unavailable"}, last seen ${listing.last_seen || "date unavailable"}, price ${formatCurrencyCr(listing.price)}`,
      { listing },
    );
  });

  server.registerTool("verify_listing_availability", {
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
    description: "Record a broker-approved availability status for one tenant-owned listing. This updates PropAI records only and never sends a message.",
    inputSchema: {
      listing_id: z.string().describe("Source listing id returned by market_search, for example 123:0"),
      status: z.enum(["available", "not_specified", "sold", "let_out", "withdrawn", "closed"]),
      source: z.enum(["manual", "broker_response", "source_message"]).optional().default("manual"),
      next_check_at: z.string().optional().describe("ISO timestamp for the next verification reminder"),
    },
  }, async (input) => {
    const tenant = requireTenantId(context);
    await logToolCall(brokerId(context), "verify_listing_availability", input, tenant);
    const result = await verifyListingAvailability({
      tenantId: tenant,
      checkedBy: context?.user?.id,
      listingId: input.listing_id,
      status: normalizeAvailabilityStatus(input.status),
      source: input.source,
      nextCheckAt: input.next_check_at,
    });
    if (!result.found) return textResponse(`Listing ${input.listing_id} was not found in this workspace.`, result);
    return textResponse(`Availability recorded as ${result.status} for ${input.listing_id}. No message was sent.`, result);
  });

  server.registerTool("stale_inventory", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "List tenant-owned inventory that has not been refreshed recently and may need availability verification.",
    inputSchema: {
      older_than_hours: z.number().int().min(1).max(2160).optional().default(72),
      limit: z.number().int().min(1).max(100).optional().default(25),
    },
  }, async (input) => {
    const tenant = requireTenantId(context);
    await logToolCall(brokerId(context), "stale_inventory", input, tenant);
    const result = await getStaleInventory({ tenantId: tenant, olderThanHours: input.older_than_hours, limit: input.limit });
    return textResponse(`${result.results.length} stale workspace listings found.`, result);
  });
}
