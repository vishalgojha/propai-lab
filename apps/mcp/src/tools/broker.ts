import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { findBrokers as findBrokersData, getBrokerActivity, getWorkspaceListings, logToolCall } from "../data.ts";
import { recordAssistantSearchSuccess } from "../supabase.ts";
import { recordSearchUsage } from "../usage.ts";
import type { ToolContext } from "../types.js";

function textResponse(text: string, structured?: unknown) {
  return {
    content: [{ type: "text" as const, text }],
    structuredContent: structured as Record<string, unknown> | undefined,
  };
}

function brokerId(context?: ToolContext) {
  return context?.user?.broker_id || context?.user?.id;
}

function requireBrokerId(context?: ToolContext) {
  const id = brokerId(context);
  if (!id) throw new Error("Authenticated broker id is required for this tool");
  return id;
}

function requireTenantId(context?: ToolContext) {
  const id = context?.user?.tenant_id;
  if (!id) throw new Error("Authenticated organization scope is required");
  return id;
}

export function registerBrokerTools(server: McpServer, context: ToolContext) {
  server.registerTool("broker_search", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Search for brokers by location, city, or specialization",
    inputSchema: {
      location: z.string().optional().describe("Locality the broker operates in (e.g. 'Bandra West', 'Powai')"),
      city: z.string().optional().describe("City (defaults to Mumbai)"),
      specialization: z.string().optional().describe("Specialization area (e.g. 'luxury', 'commercial', 'rentals')"),
      limit: z.number().optional().default(20),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "broker_search", input);
    const brokers = await findBrokersData({
      tenantId: requireTenantId(context),
      locality: input.location,
      city: input.city,
      specialization: input.specialization,
      limit: input.limit,
    });
    recordAssistantSearchSuccess(requireTenantId(context));
    recordSearchUsage(requireTenantId(context));
    if (!brokers.length) {
      return textResponse("No brokers found matching your search.", { brokers: [] });
    }
    const summary = brokers.map((b: any) => `${b.full_name || "Unknown"}${b.phone ? ` · ${b.phone}` : ""}`).join("\n");
    return textResponse(`${brokers.length} broker(s) found:\n${summary}`, { brokers });
  });

  server.registerTool("broker_profile", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get detailed profile for a broker — contact info, locations, role",
    inputSchema: {
      name: z.string().optional().describe("Broker name to look up"),
      phone: z.string().optional().describe("Broker phone number to look up"),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "broker_profile", input);
    const brokers = await findBrokersData({ tenantId: requireTenantId(context), limit: 5 });
    const broker = brokers.find((b: any) =>
      (input.name && b.full_name?.toLowerCase().includes(input.name.toLowerCase())) ||
      (input.phone && b.phone?.includes(input.phone))
    );
    if (!broker) {
      return textResponse("Broker not found. Try searching by location instead.", { broker: null });
    }
    return textResponse(`Profile: ${broker.full_name || "Unknown"}${broker.phone ? ` · ${broker.phone}` : ""}`, broker);
  });

  server.registerTool("broker_activity", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get your recent activity — leads saved, follow-ups scheduled, messages exchanged",
    inputSchema: {
      days: z.number().optional().default(7).describe("Number of days to look back (default 7)"),
    },
  }, async (input) => {
    const id = requireBrokerId(context);
    await logToolCall(id, "broker_activity", input);
    const result = await getBrokerActivity({ brokerId: id, days: input.days });
    return textResponse(
      `Activity over ${input.days}d: ${result.leads_total} total leads, ${result.listings_total} listings, ${result.requirements_total} requirements, ${result.messages_total} messages, ${result.pending_follow_ups} pending follow-ups`,
      result,
    );
  });

  server.registerTool("broker_inventory", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Get your current tenant-scoped inventory with stable listing IDs, facts, freshness, and contact details",
    inputSchema: {
      limit: z.number().optional().default(20),
    },
  }, async (input) => {
    const id = requireBrokerId(context);
    await logToolCall(id, "broker_inventory", input);
    const activity = await getBrokerActivity({ brokerId: id, days: 90 });
    const listings = await getWorkspaceListings({ brokerId: requireTenantId(context), limit: input.limit });
    return textResponse(
      `Your inventory (90d): ${activity.listings_total} listings, ${activity.requirements_total} requirements, ${activity.pending_follow_ups} pending follow-ups\n\nUse a returned listing id with listing_ad_pack to draft an ad for that exact listing.`,
      { ...activity, listings },
    );
  });
}
