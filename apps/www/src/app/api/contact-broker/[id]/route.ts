import { createHash } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { publicContactEnabled } from "@/lib/broker-identity";
import { getServerSupabase } from "@/lib/supabase";
import { getSiteUrl } from "@/lib/site";
import { buildListingSlug, inferBhkFromText } from "@/lib/listing-card";

// Resolves the broker phone server-side from the listing id and 302-redirects
// to the wa.me deep link with a pre-filled recall message. The raw phone number
// is NEVER placed in public HTML (DPDP Act 2023 — phone is sensitive personal
// data), so it is not crawlable.
//
// When broker_phone is missing or malformed we return 410 Gone with a
// structured JSON body instead of silently 302-ing back to the listing page
// (the old behaviour looked like a broken CTA). The frontend reads the
// listing-card VM (waAvailable) to decide whether to render the button at all.
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Basic abuse protection: per-IP sliding windows, in memory (one www instance).
const hits = new Map<string, number[]>();
function rateLimited(ip: string): boolean {
  const now = Date.now();
  const recent = (hits.get(ip) ?? []).filter((t) => now - t < 3_600_000);
  const lastMinute = recent.filter((t) => now - t < 60_000).length;
  if (lastMinute >= 6 || recent.length >= 30) {
    hits.set(ip, recent);
    return true;
  }
  recent.push(now);
  hits.set(ip, recent);
  if (hits.size > 5000) {
    for (const [k, v] of hits) if (!v.some((t) => now - t < 3_600_000)) hits.delete(k);
  }
  return false;
}

function buildRecallMessage(
  row: {
    property_type?: string | null;
    asset_type?: string | null;
    micro_market?: string | null;
    building_name?: string | null;
    bhk?: string | null;
    source_message?: string | null;
  },
  listingId: number,
  canonicalPath: string,
): string {
  const parts: string[] = [];
  const ptype = (row.property_type || row.asset_type || "").trim();
  const locality = (row.micro_market || "").trim();
  const building = (row.building_name || "").trim();
  const bhk = (row.bhk || "").trim();

  let subject = "your listing";
  if (ptype) subject = ptype.charAt(0).toUpperCase() + ptype.slice(1);
  if (bhk) subject = `${bhk} ${subject}`;
  if (building && !/^(sq\.?\s*ft|multiple options|carpet|na\b)/i.test(building)) {
    subject += ` at ${building}`;
  } else if (locality) {
    subject += ` in ${locality}`;
  }

  const listingUrl = `https://www.propai.live${canonicalPath}`;
  parts.push(`Hi, I came across this listing on PropAI — ${listingUrl} — and I'm interested.`);
  // This route is for one listing, so preserve its normalized single-item
  // source slice as the recall context. It contains the broker's actual facts
  // (BHK, locality, rent, furnishing, etc.) instead of a lossy generic prompt.
  // Bulk broadcasts are not passed here: parsed_output_unified is scoped by
  // representative listing_index below.
  const source = String(row.source_message || "").trim();
  if (source) parts.push(`Listing details:\n${source}`);
  parts.push("Please confirm availability and share any updated price or photos.");
  return parts.join(" ");
}

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  // Anonymous callers never get a broker contact. Off unless explicitly enabled.
  if (!publicContactEnabled()) {
    return NextResponse.json({ available: false, reason: "contact_disabled" }, { status: 410, headers: { "Cache-Control": "no-store" } });
  }
  const ip = (req.headers.get("cf-connecting-ip") || req.headers.get("x-forwarded-for") || "unknown").split(",")[0].trim();
  if (rateLimited(ip)) {
    return NextResponse.json({ available: false, reason: "rate_limited" }, { status: 429, headers: { "Retry-After": "60", "Cache-Control": "no-store" } });
  }
  const { id } = await params;
  const listingId = Number.parseInt(id, 10);
  const siteUrl = getSiteUrl();
  if (!Number.isFinite(listingId)) {
    return NextResponse.json({ available: false, reason: "bad_id" }, { status: 410 });
  }

  const db = getServerSupabase();
  if (!db) {
    // Treat no-DB as a configuration error rather than a missing phone — the
    // caller should retry / report rather than assume the broker has no phone.
    return NextResponse.json({ available: false, reason: "no_db" }, { status: 503 });
  }

  const requestedSlug = req.nextUrl.searchParams.get("slug");
  const requestedCardType = req.nextUrl.searchParams.get("card_type");
  const { data: candidates, error } = await db
    .from("listings_unified_public")
    .select("id, card_type, bhk, micro_market, building_name, property_type, intent, opportunity_key")
    .eq("id", listingId)
    .limit(25);

  if (error || !candidates?.length) {
    return NextResponse.json({ available: false, reason: "not_found" }, { status: 404 });
  }
  const typedCandidates = requestedCardType
    ? candidates.filter((candidate) => candidate.card_type === requestedCardType)
    : candidates;
  const matching = requestedSlug
    ? typedCandidates.filter((candidate) => buildListingSlug({
        id: Number(candidate.id),
        bhk: candidate.bhk,
        micro_market: candidate.micro_market,
        building_name: candidate.building_name,
        property_type: candidate.property_type,
        intent: candidate.intent,
      }) === requestedSlug)
    : typedCandidates;
  // Numeric IDs are not globally unique across the UNION view's typed-table
  // sequences. Never contact an arbitrary broker when the URL did not carry
  // enough identity to select exactly one listing.
  if (matching.length !== 1) {
    return NextResponse.json({ available: false, reason: "ambiguous_listing" }, { status: 409 });
  }
  const data = matching[0];
  const typedTableByCard: Record<string, string> = {
    residential_sale: "residential_sale_listings",
    residential_rent: "residential_rent_listings",
    commercial_sale: "commercial_sale_listings",
    commercial_rent: "commercial_rent_listings",
  };
  const typedTable = typedTableByCard[String(data.card_type || "")];
  if (!typedTable) {
    return NextResponse.json({ available: false, reason: "unknown_listing_type" }, { status: 410 });
  }
  const { data: privateRow } = await db
    .from(typedTable)
    .select("raw_message_id, listing_index")
    .eq("id", listingId)
    .maybeSingle();
  // Public enquiries belong to this brokerage, not to the source broker who
  // originally broadcast the listing. Keep that source phone in the typed row
  // for provenance/reference, but route every public CTA to the configured
  // brokerage number. Fail closed if the owner destination is not configured;
  // never leak or route a public enquiry to the source broker as a fallback.
  const brokeragePhone = String(process.env.PROPAI_BROKERAGE_WHATSAPP_PHONE || "").trim();
  if (!brokeragePhone) {
    return NextResponse.json({ available: false, reason: "no_brokerage_phone" }, { status: 503 });
  }

  const digits = brokeragePhone.replace(/\D/g, "");
  const local = digits.length > 10 ? digits.slice(-10) : digits;
  if (local.length !== 10) {
    return NextResponse.json({ available: false, reason: "bad_phone" }, { status: 410 });
  }

  let sourceMessage: string | null = null;
  const sourceId = privateRow?.raw_message_id;
  if (sourceId != null) {
    const { data: parsed } = await db
      .from("parsed_output_unified")
      .select("normalized_message")
      .eq("raw_message_id", sourceId)
      .eq("listing_index", privateRow?.listing_index ?? 0)
      .maybeSingle();
    sourceMessage = parsed?.normalized_message ?? null;
  }

  // Build the canonical public URL (with SEO slug) so the WhatsApp recall
  // message contains the same URL Google has indexed.
  const slug = buildListingSlug({
    id: data.id,
    bhk: data.bhk,
    micro_market: data.micro_market,
    building_name: data.building_name,
    property_type: data.property_type,
  });
  const canonicalPath = `/listings/${slug ?? "listing"}/${data.id}`;

  // Private enquiry log: listing id + card type + hashed IP only. Never blocks the redirect.
  try {
    const ipHash = createHash("sha256").update(`propai-contact:${ip}`).digest("hex").slice(0, 16);
    await db.from("contact_clicks").insert({ listing_id: data.id, card_type: data.card_type, ip_hash: ipHash });
  } catch {
    /* logging is best effort */
  }

  const target = new URL(`https://wa.me/91${local}`);
  target.searchParams.set("text", buildRecallMessage(data, listingId, canonicalPath));
  return NextResponse.redirect(target, { status: 302 });
}
