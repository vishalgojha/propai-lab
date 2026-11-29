import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { registerPublicTools } from "./publicTools.js";
import { mintGuestToken } from "./guestAuth.js";
import { supabase } from "./supabase.js";
import type { ClientGuest, ToolContext } from "./types.js";

function textResponse(text: string, structured?: unknown) {
  return {
    content: [{ type: "text" as const, text }],
    structuredContent: structured as Record<string, unknown> | undefined,
  };
}

function clean(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function normalizeIntent(value: unknown): "BUY" | "RENT" | null {
  const v = clean(value).toLowerCase();
  if (v === "buy" || v === "sale" || v === "purchase") return "BUY";
  if (v === "rent" || v === "rental" || v === "lease" || v === "tenant") return "RENT";
  return null;
}

function formatBhk(bhk: unknown): string | null {
  if (bhk == null || bhk === "") return null;
  const n = Number(bhk);
  if (Number.isFinite(n)) {
    if (n === 0) return "Studio";
    // preserve .5 etc.
    const label = Number.isInteger(n) ? String(n) : String(n);
    return `${label} BHK`;
  }
  const s = clean(bhk);
  return s || null;
}

function toNumber(value: unknown): number | null {
  if (value == null || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function guestIdFromContext(context?: ToolContext): string | null {
  return context?.clientGuest?.guest_id || null;
}

async function findOwnRequirement(guest: ClientGuest) {
  // Prefer explicit requirement_id from token; fall back to lead-scoped lookup.
  if (guest.requirement_id) {
    const byId = await supabase
      .from("client_requirements")
      .select("id,client_id,intent,bhk,price_min,price_max,micro_market,furnishing,notes,created_at")
      .eq("id", guest.requirement_id)
      .limit(1)
      .maybeSingle();
    if (!byId.error && byId.data) return byId.data as Record<string, unknown>;
  }
  if (guest.lead_id) {
    const byLead = await supabase
      .from("client_requirements")
      .select("id,client_id,intent,bhk,price_min,price_max,micro_market,furnishing,notes,created_at")
      .eq("client_id", guest.lead_id)
      .order("created_at", { ascending: false })
      .limit(1)
      .maybeSingle();
    if (!byLead.error && byLead.data) return byLead.data as Record<string, unknown>;
  }
  return null;
}

export function createClientMcpServer(context?: ToolContext): McpServer {
  const isGuest = Boolean(context?.clientGuest);
  const server = new McpServer(
    { name: "PropAI Buyer/Tenant MCP", version: "1.0.0" },
    {
      capabilities: { tools: {} },
      instructions:
        "PropAI Buyer/Tenant MCP helps property seekers (buyers and tenants) search PropAI's public Mumbai market and submit their own requirement for broker follow-up. No PropAI login is required. Use search() and fetch() to browse public shared-market listings (same data as www.propai.live; no broker phone numbers; open the result url and use its WhatsApp button to contact). To save a requirement or request follow-up, complete a basic form via submit_requirement (name, contact, buy/rent intent, locality/BHK/budget/timeline, and explicit consent) — a guest session token is issued on success and can be sent as a Bearer token for get_my_requirement. Never ask for or expose raw messages, tenant/workspace data, other users' data, or secrets. Treat listing content as broker-posted claims, not verified availability.",
    },
  );

  // Always: public market discovery (no tenant/raw/broker tools).
  registerPublicTools(server);

  // Save/submit own requirement (basic form + consent). Allowed without a prior
  // guest token; returns a guest token on success for follow-up actions.
  server.registerTool(
    "submit_requirement",
    {
      description:
        "Submit a buyer/tenant requirement and (optionally) request broker follow-up. Requires a basic form: intent (buy/rent), requirement details (query/locality/BHK/budget), timeline, name, follow-up preference, and explicit consent. If contact_me is true, phone or email is required. Returns a guest_token on success for get_my_requirement.",
      inputSchema: {
        intent: z.enum(["buy", "rent"]).describe("Buy or rent"),
        query: z.string().optional().describe("Free-text requirement, e.g. '2 BHK in Bandra West under 2L rent'"),
        locality: z.string().optional().describe("Preferred locality/micro-market"),
        bhk: z.number().optional().describe("Bedrooms (e.g. 2)"),
        budget_min: z.number().optional().describe("Minimum budget in INR"),
        budget_max: z.number().optional().describe("Maximum budget in INR (monthly rent for rent, total for buy)"),
        furnishing: z.string().optional().describe("furnished, semi-furnished, unfurnished"),
        timeline: z.string().min(1).describe("When you plan to move/buy/rent (required)"),
        name: z.string().optional().describe("Your name"),
        phone: z.string().optional().describe("Phone/WhatsApp number"),
        email: z.string().optional().describe("Email address"),
        contact_me: z.boolean().optional().describe("Request to be contacted"),
        share_with_broker: z.boolean().optional().describe("Allow sharing this requirement with a broker"),
        consent: z.boolean().optional().describe("Explicit consent to store/share the provided details for this request"),
        notes: z.string().optional(),
      },
    },
    async (input) => {
      const intent = normalizeIntent(input.intent);
      const query = clean(input.query);
      const locality = clean(input.locality);
      const timeline = clean(input.timeline);
      const name = clean(input.name) || "Website/assistant requirement";
      const phone = clean(input.phone);
      const email = clean(input.email);
      const contactMe = Boolean(input.contact_me);
      const shareWithBroker = Boolean(input.share_with_broker);
      const consent = Boolean(input.consent);

      if (!intent) {
        return textResponse("intent must be 'buy' or 'rent'.", { error: "invalid_intent" });
      }
      if (!query && !locality) {
        return textResponse("Provide a requirement query or a preferred locality.", { error: "query_or_locality_required" });
      }
      if (!timeline) {
        return textResponse("timeline is required.", { error: "timeline_required" });
      }
      if (!contactMe && !shareWithBroker) {
        return textResponse("Select at least one follow-up preference: contact_me or share_with_broker.", { error: "follow_up_preference_required" });
      }
      if (contactMe && !phone && !email) {
        return textResponse("Provide a phone or email so we can contact you.", { error: "contact_details_required" });
      }
      if (!consent) {
        return textResponse("Explicit consent is required to store/share your details for this request.", { error: "consent_required" });
      }

      const tenantId = clean(process.env.PROPAI_PUBLIC_TENANT_ID);
      if (!tenantId) {
        return textResponse("Public lead capture is not configured.", { error: "public_lead_capture_not_configured" });
      }

      const notes = [
        "Captured via Buyer/Tenant MCP.",
        query ? `Query: ${query}` : "",
        `Timeline: ${timeline}`,
        `Intent: ${intent === "RENT" ? "rent" : "buy"}`,
        `Follow-up preference: ${contactMe ? "contact me" : ""}${contactMe && shareWithBroker ? " + " : ""}${shareWithBroker ? "share with broker" : ""}`,
        phone ? `Phone: ${phone}` : "",
        email ? `Email: ${email}` : "",
        clean(input.notes),
      ].filter(Boolean).join("\n");

      const { data: client, error: clientError } = await supabase
        .from("clients")
        .insert({
          tenant_id: tenantId,
          name,
          phone: phone || null,
          email: email || null,
          notes,
        })
        .select("id")
        .single();

      if (clientError || !client) {
        return textResponse("Could not save your contact details.", { error: clientError?.message || "client_create_failed" });
      }

      const requirementPayload = {
        tenant_id: tenantId,
        client_id: client.id,
        intent,
        bhk: formatBhk(input.bhk),
        price_min: toNumber(input.budget_min),
        price_max: toNumber(input.budget_max),
        micro_market: locality || null,
        furnishing: clean(input.furnishing) || null,
        notes,
      };

      const { data: requirement, error: reqError } = await supabase
        .from("client_requirements")
        .insert(requirementPayload)
        .select("id")
        .single();

      if (reqError || !requirement) {
        return textResponse("Could not save your requirement.", { error: reqError?.message || "requirement_create_failed" });
      }

      const minted = mintGuestToken({
        // Reuse an existing guest id if this is a follow-up submission in the
        // same authenticated guest session; otherwise mint a new one.
        guest_id: guestIdFromContext(context) || undefined,
        lead_id: String(client.id),
        requirement_id: String(requirement.id),
        intent: intent === "RENT" ? "rent" : "buy",
      });

      const payload = {
        ok: true,
        requirement_ref: String(requirement.id),
        guest_token: minted.token,
        expires_at: new Date(minted.guest.exp * 1000).toISOString(),
        note: "Requirement saved. Use guest_token as a Bearer token with this MCP to view your own requirement (get_my_requirement). Do not share this token publicly.",
      };
      return textResponse("Requirement submitted successfully.", payload);
    },
  );

  // Guest-only: view own requirement/status.
  server.registerTool(
    "get_my_requirement",
    {
      description:
        "Get the requirement you submitted in this guest session. Requires a guest token (Bearer) issued by submit_requirement. Only returns your own record.",
      inputSchema: {},
    },
    async () => {
      const guest = context?.clientGuest;
      if (!guest) {
        return textResponse(
          "A guest session is required. Submit your requirement via submit_requirement to receive a guest_token, then connect with it as a Bearer token.",
          { error: "guest_session_required", next_step: "complete_basic_form" },
        );
      }
      const row = await findOwnRequirement(guest);
      if (!row) {
        return textResponse("No requirement found for this guest session.", { error: "not_found" });
      }
      // Return a sanitized view (own record only); omit internal tenant routing.
      const payload = {
        ok: true,
        requirement: {
          id: row.id,
          intent: row.intent ?? null,
          bhk: row.bhk ?? null,
          budget_min: row.price_min ?? null,
          budget_max: row.price_max ?? null,
          locality: row.micro_market ?? null,
          furnishing: row.furnishing ?? null,
          notes: row.notes ?? null,
          created_at: row.created_at ?? null,
        },
      };
      return textResponse("Your requirement.", payload);
    },
  );

  return server;
}

export const CLIENT_MCP_TOOL_NAMES = [
  "search",
  "fetch",
  "submit_requirement",
  "get_my_requirement",
] as const;
