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
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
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

  async function post(path: string, payload: Record<string, unknown>) {
    const tenantId = context?.user?.tenant_id;
    const userId = context?.user?.id;
    if (!tenantId || !userId) throw new Error("Authenticated workspace and user are required");
    const token = serviceToken();
    if (!token) throw new Error("Not configured");
    const res = await fetch(`${API_BASE()}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-PropAI-Internal-Token": token },
      body: JSON.stringify({ tenant_id: tenantId, user_id: userId, ...payload }),
    });
    const data: any = await res.json().catch(() => ({}));
    return { ok: res.ok, data };
  }
  const reply = (text: string, data?: Record<string, unknown>) => ({ content: [{ type: "text" as const, text }], ...(data ? { structuredContent: data } : {}) });

  server.registerTool("list_my_inventory", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "List the broker's OWN saved property cards (the Inventory page): their original text, stage, follow-up date and whether each is private or shared. Use it to find a card before editing it. Read only.",
    inputSchema: {
      q: z.string().max(120).optional().describe("Words to look for in the card text, building or location"),
      stage: z.enum(["New", "In talks", "Visit", "Closed", "Follow up", "Viewing", "Negotiation"]).describe("New, In talks, Visit, Closed. Old names Follow up, Viewing, Negotiation still work and map to In talks / Visit").optional(),
      visibility: z.enum(["private", "shared"]).optional(),
      limit: z.number().int().min(1).max(100).optional(),
      offset: z.number().int().min(0).optional(),
    },
  }, async (input) => {
    const { ok, data } = await post("/api/internal/crm/cards-list", input);
    if (!ok) return reply(`Could not list cards: ${String(data?.detail || "error")}`);
    return reply(`${data.count} card(s).`, data);
  });

  server.registerTool("update_inventory", {
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: true },
    description: "Edit one of the broker's OWN cards: change its text or details, stage, next follow-up date, or make it private/shared. Update only: never deletes. Find the card id with list_my_inventory. Sharing puts the card in the shared PropAI broker pool with the broker's chosen contact, so set visibility shared and visibility_confirmed true ONLY after the broker clearly said yes to sharing. Making it private again needs no extra yes and removes it from the pool. Ask the broker before changing anything they did not ask to change.",
    inputSchema: {
      inventory_id: z.number().int().positive(),
      raw_text: z.string().min(1).max(20000).optional().describe("New full text for the card, in the broker's own words"),
      stage: z.enum(["New", "In talks", "Visit", "Closed", "Follow up", "Viewing", "Negotiation"]).describe("New, In talks, Visit, Closed. Old names Follow up, Viewing, Negotiation still work and map to In talks / Visit").optional(),
      follow_up_date: z.string().max(10).optional().describe("YYYY-MM-DD, or empty to clear"),
      visibility: z.enum(["private", "shared"]).optional(),
      visibility_confirmed: z.boolean().optional().describe("True only if the broker explicitly said yes to sharing"),
      building_name: z.string().max(200).optional(), location: z.string().max(200).optional(), tower: z.string().max(100).optional(),
      bhk: z.string().max(40).optional(), floor: z.string().max(60).optional(), area_sqft: z.string().max(40).optional(),
      quote: z.string().max(100).optional(), furnishing: z.string().max(100).optional(), amenities: z.string().max(500).optional(),
      availability: z.string().max(200).optional(), pets_okay: z.string().max(40).optional(),
      owner_name: z.string().max(200).optional(), contact_name: z.string().max(200).optional(), contact_number: z.string().max(64).optional(),
    },
  }, async (input) => {
    const { inventory_id, ...changes } = input;
    await logToolCall(context?.user?.tenant_id, "update_inventory", { id: inventory_id, keys: Object.keys(changes) });
    const { ok, data } = await post("/api/internal/crm/card-update", { inventory_id, changes });
    if (!ok) return reply(`Not changed: ${String(data?.detail || "error")}`);
    const note = data.share_error ? ` ${data.share_error}` : data.card?.visibility === "shared" ? " It is shared with PropAI brokers." : "";
    return reply(`Updated card ${inventory_id}.${note} Nothing was sent to anyone.`, data);
  });

  server.registerTool("update_requirement", {
    annotations: { readOnlyHint: false, destructiveHint: true, openWorldHint: false },
    description: "Edit one of the broker's OWN saved requirements: text, budget, BHK, area or location. Update only. Find the id with saved_requirements.",
    inputSchema: {
      requirement_id: z.number().int().positive(),
      raw_text: z.string().min(1).max(20000).optional(),
      bhk: z.string().max(100).optional(),
      budget_min: z.number().optional(), budget_max: z.number().optional(),
      micro_market: z.string().max(200).optional(),
      area_min_sqft: z.number().optional(), area_max_sqft: z.number().optional(),
    },
  }, async (input) => {
    const { requirement_id, ...changes } = input;
    const { ok, data } = await post("/api/internal/crm/requirement-update", { requirement_id, changes });
    if (!ok) return reply(`Not changed: ${String(data?.detail || "error")}`);
    return reply(`Updated requirement ${requirement_id}.`, data);
  });

  server.registerTool("update_follow_up", {
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
    description: "Mark one of the broker's own follow-ups done, or move its date. Update only. Nothing is sent to anyone.",
    inputSchema: {
      followup_id: z.number().int().positive(),
      status: z.enum(["pending", "done"]).optional(),
      due_date: z.string().max(10).optional().describe("YYYY-MM-DD"),
      notes: z.string().max(2000).optional(),
    },
  }, async (input) => {
    const { followup_id, ...changes } = input;
    const { ok, data } = await post("/api/internal/crm/followup-update", { followup_id, changes });
    if (!ok) return reply(`Not changed: ${String(data?.detail || "error")}`);
    return reply(`Updated follow-up ${followup_id}.`, data);
  });

  server.registerTool("card_matches", {
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
    description: "Show matches between the broker's OWN saved cards and requirements in their own workspace (requirements from their groups and ones they saved). strict = same BHK, rent or sale, price inside the budget, and the area or building named on the card; possible = same but the card does not name the area. The reason is on each match. Only the broker sees this: nothing is sent to anyone. Call it when the broker asks about matches, after saving a card or requirement, and at the start of a session.",
    inputSchema: {
      status: z.enum(["new", "seen", "dismissed"]).optional(),
      tier: z.enum(["strict", "possible"]).optional(),
      limit: z.number().int().min(1).max(50).optional(),
    },
  }, async (input) => {
    const { ok, data } = await post("/api/internal/crm/card-matches", input);
    if (!ok) return reply(`Could not read matches: ${String(data?.detail || "error")}`);
    return reply(`${data.count} match(es).`, data);
  });

  server.registerTool("card_match_update", {
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
    description: "Mark a card match seen or dismissed after the broker has been told about it. Update only.",
    inputSchema: { match_id: z.number().int().positive(), status: z.enum(["seen", "dismissed", "new"]) },
  }, async (input) => {
    const { ok, data } = await post("/api/internal/crm/card-match-status", input);
    if (!ok) return reply(`Not changed: ${String(data?.detail || "error")}`);
    return reply(`Match ${input.match_id} marked ${input.status}.`, data);
  });
}
