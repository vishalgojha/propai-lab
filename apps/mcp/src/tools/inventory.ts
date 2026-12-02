import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { logToolCall } from "../data.ts";
import type { ToolContext } from "../types.js";

const API_BASE = () => (process.env.PROPAI_API_URL || "https://api.propai.live").replace(/\/$/, "");
function serviceToken() {
  return (process.env.PROPAI_INTERNAL_TOKEN || process.env.SUPABASE_SERVICE_ROLE_KEY || process.env.SUPABASE_SERVICE_KEY || "").trim();
}

export function registerInventoryTools(server: McpServer, context: ToolContext) {
  server.registerTool("save_inventory", {
    description:
      "Save ONE property from the broker's own inventory into their PropAI workspace (the Inventory page at app.propai.live/crm, stage New). Private to this broker, create only: it never edits or deletes. Pass raw_text exactly as the broker wrote or forwarded it, in their own words, and add whichever fields you can read from it. Never refuse or ask the broker for a form because building or location is missing; save what they sent. Saving the same text or the same building, location, BHK and quote again returns the existing card instead of a duplicate. Photos: pass them as base64 in `photos` (JPEG, PNG or WebP, up to 5 per call, 10 MB each); they attach to the same card. If photos arrive after the text, call again with inventory_id from the earlier save (no raw_text needed). One property per call: if the message lists several, call once per property with that property's own words. Ask the broker before saving unless they clearly told you to save it.",
    inputSchema: {
      raw_text: z.string().min(4).max(20000).optional().describe("The broker's original words for this property, unchanged. Required unless only adding photos to an existing card"),
      inventory_id: z.number().int().positive().optional().describe("Card id from an earlier save, to add photos to that same property"),
      photos: z.array(z.string().max(14_000_000)).max(5).optional().describe("Base64 image data (JPEG, PNG or WebP)"),
      building_name: z.string().max(200).optional(),
      location: z.string().max(200).optional().describe("Locality or area"),
      tower: z.string().max(100).optional(),
      bhk: z.string().max(40).optional(),
      floor: z.string().max(60).optional(),
      area_sqft: z.string().max(40).optional(),
      quote: z.string().max(100).optional().describe("Asking price or rent as written"),
      furnishing: z.string().max(100).optional(),
      amenities: z.string().max(500).optional(),
      owner_name: z.string().max(200).optional(),
      availability: z.string().max(200).optional(),
      pets_okay: z.string().max(40).optional(),
      contact_name: z.string().max(200).optional(),
      contact_number: z.string().max(64).optional(),
      visibility: z.enum(["private", "shared"]).optional().describe("Ask the broker once at save time: share with other PropAI brokers, or keep private. Default private"),
      visibility_confirmed: z.boolean().optional().describe("True only if the broker explicitly said yes to sharing in this save"),
      confirmed: z.boolean().describe("True only after the broker agreed to save this"),
    },
  }, async (input) => {
    const tenantId = context?.user?.tenant_id;
    const userId = context?.user?.id;
    if (!tenantId || !userId) throw new Error("Authenticated workspace and user are required");
    if (!input.confirmed) return { content: [{ type: "text" as const, text: "Not saved: the broker has not confirmed yet. Ask them, then call again with confirmed true." }] };
    const token = serviceToken();
    if (!token) throw new Error("Inventory save is not configured");
    await logToolCall(tenantId, "save_inventory", { length: (input.raw_text || "").length, photos: (input.photos || []).length });
    const { raw_text, inventory_id, photos, visibility, visibility_confirmed, confirmed: _c, ...rest } = input;
    if (!inventory_id && (!raw_text || raw_text.length < 4)) return { content: [{ type: "text" as const, text: "Not saved: pass the broker's original words as raw_text." }] };
    const fields: Record<string, string> = {};
    for (const [k, v] of Object.entries(rest)) if (v !== undefined && v !== "") fields[k] = String(v);
    const res = await fetch(`${API_BASE()}/api/internal/crm/inventory-save`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-PropAI-Internal-Token": token },
      body: JSON.stringify({ tenant_id: tenantId, user_id: userId, raw_text, fields, inventory_id, photos, visibility, visibility_confirmed }),
    });
    const data: any = await res.json().catch(() => ({}));
    if (!res.ok) return { content: [{ type: "text" as const, text: `Not saved: ${String(data?.detail || res.status)}` }] };
    const ph = data.photos_added ? ` ${data.photos_added} photo(s) attached.` : "";
    const text = data.status === "photos_added"
      ? `Added ${data.photos_added} photo(s) to card ${data.id} in your PropAI Inventory.`
      : data.saved
      ? `Saved to your PropAI Inventory (card ${data.id}, stage New) at app.propai.live/crm. Nothing was sent to anyone.${ph}`
      : `Already in your PropAI Inventory (card ${data.id}). Nothing new was saved.${ph}`;
    return { content: [{ type: "text" as const, text }], structuredContent: data as Record<string, unknown> };
  });
}
