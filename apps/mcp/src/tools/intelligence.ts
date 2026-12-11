import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { getMarketSummary, getBuildingIntel, logToolCall } from "../data.ts";
import { formatCurrencyCr } from "../format.ts";
import type { ToolContext } from "../types.js";
import { recordAssistantSearchSuccess } from "../supabase.ts";
import { recordSearchUsage } from "../usage.ts";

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

export function extractIntelLocality(question: string) {
  const query = String(question || "").trim();
  const match = query.match(/\bin\s+(.+?)(?=\s+(?:under|between|over|above|below|for|right\s+now|currently|today|this\s+week)\b|[?.!,]|$)/i);
  return match?.[1]?.trim() || null;
}

export function registerIntelligenceTools(server: McpServer, context: ToolContext) {
  server.registerTool("intel_ask", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Ask a question about the real estate market — combines market data, building intel, and analysis",
    inputSchema: {
      question: z.string().describe("Your question. Examples: 'What's happening in Bandra West?', 'How is the market in Powai?'"),
    },
  }, async (input) => {
    const id = brokerId(context);
    const tenantId = requireTenantId(context);
    await logToolCall(id, "intel_ask", input);
    const location = extractIntelLocality(input.question);
    const summary = location ? await getMarketSummary({ tenantId, locality: location, days: 90 }) : null;
    if (location) recordAssistantSearchSuccess(tenantId); if (location) recordSearchUsage(tenantId); // only a real data search starts the clock
    const parts = [`Analysis for: "${input.question}"`];
    if (summary?.listing_count) {
      parts.push(`${location}: ${summary.listing_count} listings`);
      if (summary.avg_price_cr != null) parts.push(`Average sale price: ${formatCurrencyCr(summary.avg_price_cr)}`);
      if (summary.avg_rent_per_month != null) parts.push(`Average monthly rent: ${formatCurrencyCr(summary.avg_rent_per_month)}`);
      if (summary.avg_price_per_sqft != null) parts.push(`Average rate: ₹${summary.avg_price_per_sqft.toLocaleString("en-IN")}/sqft`);
    } else {
      parts.push(location
        ? `No live listing data is available for ${location} in the last 90 days.`
        : "I need a locality or building name to produce a data-backed market analysis.");
    }
    return textResponse(parts.join("\n"), { question: input.question, market_data: summary });
  });

  server.registerTool("intel_explain", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Explain a market trend or topic with supporting data",
    inputSchema: {
      topic: z.string().describe("What to explain (e.g. 'supply and demand in Powai', 'price trends in Bandra')"),
      location: z.string().optional().describe("Optional location context"),
    },
  }, async (input) => {
    const id = brokerId(context);
    const tenantId = requireTenantId(context);
    await logToolCall(id, "intel_explain", input);
    const summary = input.location ? await getMarketSummary({ tenantId, locality: input.location, days: 90 }) : null;
    if (input.location) recordAssistantSearchSuccess(tenantId); if (input.location) recordSearchUsage(tenantId);
    const ctx = summary ? `${input.location}: ${summary.listing_count} listings, avg sale ${formatCurrencyCr(summary.avg_price_cr)} over 90d` : "";
    return textResponse(`Explaining: ${input.topic}\n${ctx}`, { topic: input.topic, market_data: summary });
  });

  server.registerTool("intel_compare", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Compare two localities or buildings side by side",
    inputSchema: {
      entity_a: z.string().describe("First entity (locality or building)"),
      entity_b: z.string().describe("Second entity"),
      type: z.enum(["locality", "building"]).optional().default("locality"),
    },
  }, async (input) => {
    const id = brokerId(context);
    const tenantId = requireTenantId(context);
    await logToolCall(id, "intel_compare", input);
    const [a, b] = await Promise.all([
      input.type === "building"
        ? getBuildingIntel({ tenantId, building_name: input.entity_a, days_back: 90 })
        : getMarketSummary({ tenantId, locality: input.entity_a, days: 90 }),
      input.type === "building"
        ? getBuildingIntel({ tenantId, building_name: input.entity_b, days_back: 90 })
        : getMarketSummary({ tenantId, locality: input.entity_b, days: 90 }),
    ]);
    recordAssistantSearchSuccess(tenantId);
    recordSearchUsage(tenantId);
    const fmt = (x: any) => input.type === "building"
      ? `${x.building_name || "N/A"}: ${x.matched_localities?.join(", ") || "N/A"}`
      : `${x.listing_count} listings, avg sale ${formatCurrencyCr(x.avg_price_cr)}`;
    return textResponse(`Comparison: ${input.entity_a} vs ${input.entity_b}\nA: ${fmt(a)}\nB: ${fmt(b)}`, { a, b });
  });
}
