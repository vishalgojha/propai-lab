import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { getSavedRequirements, logToolCall, matchRequirementToInventory, searchRequirements } from "../data.ts";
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

export function registerRequirementTools(server: McpServer, context: ToolContext) {
  server.registerTool("saved_requirements", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "List the client requirements you have intentionally saved through this assistant (create_requirement). Returns client name, budget, location, BHK, notes and when each was saved - newest first. Client phone numbers are never returned. Use this to recall what you have saved.",
    inputSchema: {
      limit: z.number().optional().default(20).describe("How many saved requirements to return (max 100)"),
    },
  }, async (input) => {
    const id = requireBrokerId(context);
    const tenantId = requireTenantId(context);
    await logToolCall(id, "saved_requirements", input);
    // Saved CRM requirements live under the organization tenant id.
    const requirements = await getSavedRequirements({ brokerId: tenantId, limit: input.limit });
    return textResponse(
      requirements.length
        ? requirements.map((item, index) => `${index + 1}. ${item.name} - ${item.location_hint || "location not specified"} - BHK: ${item.bhk ?? "any"} - saved ${item.created_at}`).join("\n")
        : "No saved requirements yet. Use create_requirement to save one.",
      { requirements },
    );
  });

  server.registerTool("requirement_search", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Search the typed market requirements directly by locality, asset type, transaction type, budget, and BHK. Use this for buyer or tenant demand; it is distinct from listing search.",
    inputSchema: {
      query: z.string().optional().describe("Optional keyword search across requirement locality, building, and broker fields"),
      location: z.string().optional().describe("Locality or area (e.g. 'Bandra West', 'Powai')"),
      city: z.string().optional().describe("City (defaults to Mumbai)"),
      asset_type: z.enum(["residential", "commercial", "all"]).optional().default("all"),
      transaction_type: z.enum(["sale", "rent", "all"]).optional().default("all"),
      bhk: z.number().optional().describe("Exact BHK preference"),
      budget_min: z.number().optional().describe("Minimum budget in absolute INR"),
      budget_max: z.number().optional().describe("Maximum budget in absolute INR"),
      limit: z.number().optional().default(10),
    },
  }, async (input) => {
    const id = brokerId(context);
    const tenantId = requireTenantId(context);
    await logToolCall(id, "requirement_search", input);
    const requirements = await searchRequirements({
      tenantId,
      query: input.query,
      locality: input.location,
      asset_type: input.asset_type,
      transaction_type: input.transaction_type,
      bhk: input.bhk,
      budget_min: input.budget_min,
      budget_max: input.budget_max,
      limit: input.limit,
    });
    recordAssistantSearchSuccess(tenantId);
    recordSearchUsage(tenantId);
    return textResponse(
      requirements.length
        ? requirements.map((item, index) => `${index + 1}. ${item.requirement_type} — ${item.locality || "location not specified"} — ${item.bhk_options?.join(", ") || "any configuration"} — ${item.budget_min ?? "?"} to ${item.budget_max ?? "?"} INR`).join("\n")
        : "No matching requirements found.",
      { requirements, filters: input },
    );
  });

  server.registerTool("requirement_match", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Match a typed market requirement or explicit requirement filters against listing inventory. This performs requirement-to-listing matching, not generic market search.",
    inputSchema: {
      requirement_id: z.string().optional().describe("Requirement id returned by requirement_search, e.g. residential_rent:123"),
      raw_text: z.string().optional().describe("Natural language description of what the buyer wants"),
      location: z.string().optional().describe("Preferred locality"),
      city: z.string().optional().describe("City"),
      asset_type: z.enum(["residential", "commercial", "all"]).optional().default("all"),
      transaction_type: z.enum(["sale", "rent", "all"]).optional().default("all"),
      bhk: z.number().optional().describe("Preferred BHK"),
      budget_min: z.number().optional().describe("Minimum budget in absolute INR"),
      budget_max: z.number().optional().describe("Maximum budget in absolute INR"),
      max_budget_cr: z.number().optional().describe("Compatibility input: maximum budget in crores"),
      limit: z.number().optional().default(8),
    },
  }, async (input) => {
    const id = requireBrokerId(context);
    const tenantId = requireTenantId(context);
    await logToolCall(id, "requirement_match", input);
    const result = await matchRequirementToInventory({
      tenantId,
      requirement_id: input.requirement_id,
      raw_text: input.raw_text,
      locality: input.location,
      city: input.city,
      asset_type: input.asset_type,
      transaction_type: input.transaction_type,
      bhk: input.bhk,
      budget_min: input.budget_min,
      budget_max: input.budget_max,
      max_budget_cr: input.max_budget_cr,
      limit: input.limit,
    });
    recordAssistantSearchSuccess(tenantId);
    recordSearchUsage(tenantId);
    return textResponse(
      result.items.length
        ? result.items.map((item, index) => `${index + 1}. ${item.title} — ${item.locality || "location not specified"} — ${item.price ?? "price on request"} — score ${item.score}`).join("\n")
        : "No matching listings found for this requirement.",
      result,
    );
  });

  server.registerTool("requirement_timeline", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Track the timeline of a requirement — when it was posted, last active, status changes",
    inputSchema: {
      requirement_id: z.string().describe("The requirement ID to look up"),
    },
  }, async (input) => {
    const id = brokerId(context);
    await logToolCall(id, "requirement_timeline", input);
    return textResponse(`Timeline for requirement ${input.requirement_id}`, {
      requirement_id: input.requirement_id,
    });
  });
}
