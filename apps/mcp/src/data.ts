import crypto from "node:crypto";
import { sanitizeUntrustedText } from "./untrusted.ts";
import { supabase } from "./supabase.ts";
import { semanticSearch } from "./embedding.ts";
import { formatBudgetRange, formatCurrencyCr, formatDate, formatPerSqft, listingLabel, toNumber, formatSqft } from "./format.ts";
import type { PublicListing } from "./types.js";
import { clusterNormalizedListings, filterNormalizedListings, parseRawMessageListing, sortNormalizedListings, type NormalizedListing } from "./listingNormalization.ts";

export const PUBLIC_LISTING_COLUMNS =
  "source_message_id, source_group_name, listing_type, area, sub_area, location, price, price_type, size_sqft, furnishing, bhk, property_type, title, description, raw_message, cleaned_message, primary_contact_name, primary_contact_number, primary_contact_wa, message_timestamp";
const PARSED_MARKET_COLUMNS =
  "id, raw_message_id, listing_index, message_type, intent, transaction_type, bhk, price, price_unit, area_sqft, furnishing, location_raw, area, micro_market, building_name, broker_name, broker_phone, profile_name, raw_payload, summary_title, created_at";
const LISTING_MARKET_COLUMNS =
  "id, intent, transaction_type, property_type, bhk, price, price_unit, area_sqft, furnishing, location_label, landmark_name, micro_market, building_name, broker_name, broker_phone, listing_source, latest_raw_message_id, representative_raw_message_id, first_seen, last_seen, created_at, updated_at";
const DIRECT_LISTING_SPECS = [
  { table: "residential_sale_listings", propertyType: "residential", transaction: "sale", price: "total_asking_price", area: "carpet_area_sqft", bhk: true, furnishing: "furnishing_status" },
  { table: "residential_rent_listings", propertyType: "residential", transaction: "rent", price: "monthly_rent", area: "carpet_area_sqft", bhk: true, furnishing: "furnishing_status" },
  { table: "commercial_sale_listings", propertyType: "commercial", transaction: "sale", price: "total_asking_price", area: "carpet_area_sqft", bhk: false, furnishing: "fitout_status" },
  { table: "commercial_rent_listings", propertyType: "commercial", transaction: "rent", price: "monthly_rent", area: "carpet_area_sqft", bhk: false, furnishing: "fitout_status" },
] as const;
const PLACEHOLDER_LOCALITIES = new Set([
  "unknown",
  "mumbai market",
  "mumbai",
  "navi mumbai",
  "thane",
  "pune",
]);
const PLACEHOLDER_TEXT = new Set([
  "[document]",
  "[image]",
  "[video]",
  "[voice message]",
  "[sticker]",
]);

function clampLimit(limit: number | undefined, fallback = 10, max = 50) {
  if (!limit || !Number.isFinite(limit)) return fallback;
  return Math.min(Math.max(Math.floor(limit), 1), max);
}

function normalizeListingText(value: string | null | undefined) {
  return String(value || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function parseMaybeJson(value: unknown): Record<string, unknown> {
  if (!value) return {};
  if (typeof value === "object" && !Array.isArray(value)) return value as Record<string, unknown>;
  if (typeof value !== "string") return {};
  try {
    const parsed = JSON.parse(value);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as Record<string, unknown> : {};
  } catch {
    return {};
  }
}

function firstString(...values: unknown[]) {
  for (const value of values) {
    if (typeof value === "string" && value.trim() && !PLACEHOLDER_TEXT.has(value.trim().toLowerCase())) return value.trim();
  }
  return null;
}

function normalizeParsedPrice(value: unknown, unit: unknown) {
  const price = toNumber(value);
  if (price == null) return null;
  const normalizedUnit = String(unit || "").toLowerCase().replace(/[^a-z]/g, "");
  if (["cr", "crore", "crores"].includes(normalizedUnit)) return price * 10_000_000;
  if (["lac", "lakh", "lakhs", "l"].includes(normalizedUnit)) return price * 100_000;
  if (["k", "thousand"].includes(normalizedUnit)) return price * 1_000;
  return price;
}

function parseBhk(value: unknown) {
  if (value == null) return null;
  const direct = toNumber(value);
  if (direct != null) return direct;
  const match = String(value).match(/\d+(?:\.\d+)?/);
  return match ? toNumber(match[0]) : null;
}

function parseBhkFromText(value: unknown) {
  const match = String(value || "").match(/\b(\d+(?:\.\d+)?)\s*(?:bhk|bhd|rk|bed\s*rooms?|bedrooms?|br)\b/i);
  return match ? toNumber(match[1]) : null;
}

function parseAreaFromText(value: unknown) {
  const text = String(value || "");
  const match = text.match(/(?:carpet|built\s*[- ]?up|super\s*[- ]?built\s*[- ]?up|area|size)\s*(?:is|:|-)?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:sq\.?\s*ft|sqft|sft|square\s*feet)\b|\b(\d[\d,]*(?:\.\d+)?)\s*(?:sq\.?\s*ft|sqft|sft|square\s*feet)\b/i);
  return match ? toNumber((match[1] || match[2]).replace(/,/g, "")) : null;
}

function parsePriceFromText(value: unknown) {
  const text = String(value || "");
  const match = text.match(/(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(cr(?:ore|ores)?|lac(?:s)?|lakh(?:s)?|l|k|thousand(?:s)?)\b/i);
  if (match) return normalizeParsedPrice(Number(match[1].replace(/,/g, "")), match[2]);
  const plain = text.match(/(?:₹|rs\.?|inr)\s*(\d[\d,]*(?:\.\d+)?)/i);
  return plain ? toNumber(plain[1].replace(/,/g, "")) : null;
}

function inferListingTypeFromParsed(row: Record<string, unknown>, rawText: string) {
  const text = [
    row.intent,
    row.message_type,
    row.transaction_type,
    row.price_unit,
    row.summary_title,
    rawText,
  ].filter(Boolean).join(" ").toLowerCase();

  if (/(requirement|wanted|looking|need|tenant|buyer|rent req|lease req)/.test(text)) return "requirement";
  if (/(rent|lease|monthly|tenant)/.test(text)) return "listing_rent";
  if (/(sale|sell|outright|resale|distress|auction|cr\b|crore)/.test(text)) return "listing_sale";
  return "listing";
}

function inferListingTypeFromListing(row: Record<string, unknown>) {
  const text = [row.transaction_type, row.property_type, row.intent].filter(Boolean).join(" ").toLowerCase();
  if (/(requirement|wanted|need|buy)/.test(text)) return "requirement";
  if (/(rent|lease|pre.?leased)/.test(text)) return "listing_rent";
  if (/(sale|sell|purchase|outright)/.test(text)) return "listing_sale";
  return "listing";
}

function mapListingRowToPublicListing(row: Record<string, unknown>): PublicListing {
  const listingType = inferListingTypeFromListing(row);
  const sourceText = firstString(row.raw_message, row.description);
  const locality = firstString(row.micro_market, row.location_label, row.landmark_name);
  const title = firstString(row.building_name, row.location_label, row.micro_market);
  const sourceMessageId = [
    row.latest_raw_message_id,
    row.representative_raw_message_id,
    row.id,
  ].find((value) => value != null && String(value).trim()) != null
    ? String([row.latest_raw_message_id, row.representative_raw_message_id, row.id]
      .find((value) => value != null && String(value).trim()))
    : "listing";

  return {
    source_message_id: `${sourceMessageId}:0`,
    source_group_name: null,
    listing_type: listingType,
    area: firstString(row.location_label, row.micro_market, row.landmark_name),
    sub_area: locality,
    location: locality,
    price: normalizeParsedPrice(row.price, row.price_unit) ?? parsePriceFromText(sourceText),
    price_type: firstString(row.price_unit),
    size_sqft: toNumber(row.area_sqft) ?? parseAreaFromText(sourceText),
    furnishing: firstString(row.furnishing),
    bhk: parseBhk(row.bhk) ?? parseBhkFromText(sourceText),
    property_type: firstString(row.property_type, row.transaction_type),
    title,
    description: sourceText,
    raw_message: sourceText,
    cleaned_message: sourceText,
    primary_contact_name: firstString(row.broker_name),
    primary_contact_number: firstString(row.broker_phone),
    primary_contact_wa: firstString(row.broker_phone),
    message_timestamp: firstString(row.last_seen, row.updated_at, row.created_at),
    created_at: firstString(row.created_at),
  };
}

function parsedSourceId(row: Record<string, unknown>) {
  const rawId = String(row.raw_message_id || row.id || "");
  const index = Number.isFinite(Number(row.listing_index)) ? Number(row.listing_index) : 0;
  return `${rawId}:${index}`;
}

function sourceIdParts(listingId: string) {
  const [rawId, index] = String(listingId).split(":");
  return {
    rawId: rawId && /^\d+$/.test(rawId) ? Number(rawId) : null,
    index: index != null && /^\d+$/.test(index) ? Number(index) : null,
  };
}

export const AVAILABILITY_STATUSES = ["available", "not_specified", "sold", "let_out", "withdrawn", "closed"] as const;
export type AvailabilityStatus = typeof AVAILABILITY_STATUSES[number];

export function normalizeAvailabilityStatus(value: unknown): AvailabilityStatus {
  const status = String(value || "").trim().toLowerCase().replace(/[ -]+/g, "_");
  if ((AVAILABILITY_STATUSES as readonly string[]).includes(status)) return status as AvailabilityStatus;
  throw new Error(`Invalid availability status: ${status || "missing"}`);
}

const TYPED_LISTING_TABLES = [
  "residential_sale_listings",
  "residential_rent_listings",
  "commercial_sale_listings",
  "commercial_rent_listings",
] as const;

export async function verifyListingAvailability(input: {
  tenantId: string;
  checkedBy?: string;
  listingId: string;
  status: AvailabilityStatus;
  source?: "manual" | "broker_response" | "source_message";
  nextCheckAt?: string;
}) {
  if (!input.tenantId) throw new Error("Tenant scope is required for availability verification");
  const status = normalizeAvailabilityStatus(input.status);
  const parts = sourceIdParts(input.listingId);
  if (parts.rawId == null) throw new Error("listing_id must be the source message id returned by market_search, e.g. 123:0");

  const candidates = await Promise.all(TYPED_LISTING_TABLES.map(async (table) => {
    let query = supabase.from(table).select("id,raw_message_id,listing_index,tenant_id").eq("tenant_id", input.tenantId).eq("raw_message_id", parts.rawId);
    if (parts.index != null) query = query.eq("listing_index", parts.index);
    const result = await query.limit(1).maybeSingle();
    if (result.error) throw new Error(`${table}: ${result.error.message}`);
    return result.data ? { table, row: result.data as Record<string, unknown> } : null;
  }));
  const match = candidates.find(Boolean) as { table: typeof TYPED_LISTING_TABLES[number]; row: Record<string, unknown> } | undefined;
  if (!match) return { found: false, listing_id: input.listingId, status };

  const checkedAt = new Date().toISOString();
  const { error: updateError } = await supabase.from(match.table).update({
    availability_status: status,
    availability_checked_at: checkedAt,
    availability_checked_by: input.checkedBy || null,
    updated_at: checkedAt,
  }).eq("tenant_id", input.tenantId).eq("id", match.row.id);
  if (updateError) throw new Error(`${match.table}: ${updateError.message}`);

  const { error: eventError } = await supabase.from("listing_availability_verifications").insert({
    tenant_id: input.tenantId,
    listing_table: match.table,
    listing_id: match.row.id,
    raw_message_id: match.row.raw_message_id,
    listing_index: match.row.listing_index || 0,
    status,
    checked_by: input.checkedBy || null,
    source: input.source || "manual",
    checked_at: checkedAt,
    next_check_at: input.nextCheckAt || null,
  });
  if (eventError) throw new Error(`listing_availability_verifications: ${eventError.message}`);
  return { found: true, listing_id: input.listingId, listing_table: match.table, listing_row_id: match.row.id, status, checked_at: checkedAt, next_check_at: input.nextCheckAt || null };
}

export async function getStaleInventory(input: { tenantId: string; olderThanHours?: number; limit?: number }) {
  if (!input.tenantId) throw new Error("Tenant scope is required for stale inventory");
  const olderThanHours = Math.min(Math.max(Math.floor(input.olderThanHours ?? 72), 1), 24 * 90);
  const cutoff = new Date(Date.now() - olderThanHours * 3600000).toISOString();
  const perTable = Math.max(1, Math.ceil(Math.min(Math.max(input.limit ?? 25, 1), 100) / TYPED_LISTING_TABLES.length));
  const rows = (await Promise.all(TYPED_LISTING_TABLES.map(async (table) => {
    const priceColumn = table.includes("_rent_") ? "monthly_rent" : "total_asking_price";
    const result = await supabase.from(table)
      .select(`id,raw_message_id,listing_index,building_name,locality_resolved,locality_raw,micro_market,bhk,${priceColumn},transaction_type,availability_status,availability_checked_at,updated_at`)
      .eq("tenant_id", input.tenantId)
      .lt("updated_at", cutoff)
      .order("updated_at", { ascending: true })
      .limit(perTable);
    if (result.error) throw new Error(`${table}: ${result.error.message}`);
    return (result.data || []).map((row: Record<string, unknown>) => ({
      listing_id: `${row.raw_message_id}:${row.listing_index || 0}`,
      listing_table: table,
      building: row.building_name || null,
      locality: row.locality_resolved || row.locality_raw || row.micro_market || null,
      bhk: row.bhk || null,
      rent_monthly_inr: priceColumn === "monthly_rent" ? row.monthly_rent || null : null,
      sale_price_inr: priceColumn === "total_asking_price" ? row.total_asking_price || null : null,
      transaction_type: row.transaction_type || null,
      availability_status: row.availability_status || "not_specified",
      availability_checked_at: row.availability_checked_at || null,
      last_seen: row.updated_at || null,
    }));
  }))).flat().sort((a, b) => String(a.last_seen).localeCompare(String(b.last_seen))).slice(0, Math.min(Math.max(input.limit ?? 25, 1), 100));
  return { cutoff, older_than_hours: olderThanHours, results: rows };
}

function mapParsedRowToPublicListing(row: Record<string, unknown>): PublicListing {
  const rawMessage = Array.isArray(row.raw_messages) ? row.raw_messages[0] : row.raw_messages;
  const raw = rawMessage && typeof rawMessage === "object" ? rawMessage as Record<string, unknown> : {};
  const payload = parseMaybeJson(row.raw_payload);
  const fullText = firstString(
    payload.full_text,
    payload.text,
    payload.message,
    row.summary_title,
    raw.message,
  );
  const locality = firstString(row.micro_market, row.location_raw, row.area, row.building_name);
  const title = firstString(row.summary_title, row.building_name, fullText?.split(/\r?\n/)[0]);
  const brokerName = firstString(row.broker_name, row.profile_name, raw.sender);
  const brokerPhone = firstString(row.broker_phone, raw.sender_phone);
  const listingType = inferListingTypeFromParsed(row, fullText || "");

  return {
    source_message_id: parsedSourceId(row),
    source_group_name: firstString(raw.group_name),
    listing_type: listingType,
    area: firstString(row.area, row.micro_market, row.location_raw),
    sub_area: locality,
    location: locality,
    price: normalizeParsedPrice(row.price, row.price_unit) ?? parsePriceFromText(fullText),
    price_type: firstString(row.price_unit),
    size_sqft: toNumber(row.area_sqft) ?? parseAreaFromText(fullText),
    furnishing: firstString(row.furnishing),
    bhk: parseBhk(row.bhk) ?? parseBhkFromText(fullText),
    property_type: listingType === "listing_rent" ? "rent" : listingType === "listing_sale" ? "sale" : null,
    title,
    description: fullText,
    raw_message: fullText,
    cleaned_message: fullText,
    primary_contact_name: brokerName,
    primary_contact_number: brokerPhone,
    primary_contact_wa: brokerPhone,
    message_timestamp: firstString(raw.timestamp, row.created_at),
    created_at: firstString(row.created_at),
  };
}

function normalizeIndianPhone(value: string | null | undefined) {
  const digits = String(value || "").replace(/\D/g, "");
  const lastTen = digits.length >= 10 ? digits.slice(-10) : "";
  if (!/^[6-9]\d{9}$/.test(lastTen)) {
    return null;
  }
  return `91${lastTen}`;
}

function inferPublicDealType(row: PublicListing) {
  const lower = [
    row.listing_type,
    row.property_type,
    row.price_type,
    row.title,
    row.description,
    row.raw_message,
  ].filter(Boolean).join(" ").toLowerCase();

  if (lower.includes("requirement")) return "requirement";
  if (lower.includes("rent") || lower.includes("lease") || lower.includes("monthly")) return "rent";
  if (lower.includes("sale") || lower.includes("outright")) return "sale";
  return "unknown";
}

function normalizePublicListingRow(row: PublicListing): PublicListing | null {
  const locality = normalizeListingText(String(row.sub_area || row.area || row.location || ""));
  if (!locality || PLACEHOLDER_LOCALITIES.has(locality)) {
    return null;
  }

  const dealType = inferPublicDealType(row);
  const price = row.price;
  if (price != null && Number.isFinite(price) && price > 0) {
    if (dealType === "rent" && price > 5_000_000) return null;
    if (dealType === "rent" && price < 5_000) return null;
    if (dealType === "sale" && price > 500_000_000) return null;
    if (dealType === "unknown") {
      if (price > 100_000_000) return null;
      if (price < 5_000) return null;
    }
  }

  const normalizedPhone = normalizeIndianPhone(row.primary_contact_wa || row.primary_contact_number);
  return {
    ...row,
    primary_contact_number: normalizedPhone,
    primary_contact_wa: normalizedPhone,
  };
}

function dedupePublicListings(rows: PublicListing[]) {
  const seen = new Set<string>();
  const deduped: PublicListing[] = [];

  for (const row of rows) {
    const key = [
      inferPublicDealType(row),
      normalizeListingText(row.sub_area || row.area || row.location),
      normalizeListingText(row.title || listingLabel(row)),
      normalizeListingText(String(row.bhk || "")),
      String(Math.round(Number(row.price || 0))),
      normalizeListingText(row.primary_contact_wa || row.primary_contact_number || ""),
      normalizeListingText(row.raw_message || "").slice(0, 180),
    ].join("|");

    if (seen.has(key)) continue;
    seen.add(key);
    deduped.push(row);
  }

  return deduped;
}

export function normalizePublicListings(rows: unknown[]) {
  return dedupePublicListings(
    (rows as any[])
      .map((row) => ({
        ...row,
        price: toNumber(row.price),
        size_sqft: toNumber(row.size_sqft),
        bhk: toNumber(row.bhk),
      }) as PublicListing)
      .map((row) => normalizePublicListingRow(row))
      .filter((row): row is PublicListing => Boolean(row)),
  );
}

function applyLocality(query: any, locality?: string, city?: string) {
  const terms = [locality, city].map((value) => value?.trim()).filter(Boolean) as string[];
  for (const term of terms) {
    query = query.or(`area.ilike.%${term}%,sub_area.ilike.%${term}%,location.ilike.%${term}%`);
  }
  return query;
}

function applyBudget(query: any, maxBudgetCr?: number) {
  if (maxBudgetCr == null) return query;
  const maxAbsolute = maxBudgetCr * 10_000_000;
  return query.lte("price", maxAbsolute);
}

const DEAL_TYPE_MAP: Record<string, string> = {
  rent: "listing_rent",
  lease: "listing_rent",
  sale: "listing_sale",
};

function applyListingType(query: any, requested?: string, fallback?: string) {
  const type = requested === "all" ? undefined : requested || fallback;
  if (!type) return query;
  const exact = DEAL_TYPE_MAP[type];
  if (exact) {
    return query.eq("listing_type", exact);
  }
  return query.or(`listing_type.ilike.%${type}%,property_type.ilike.%${type}%`);
}

function filterPublicListingRows(rows: PublicListing[], input: {
  locality?: string;
  city?: string;
  property_type?: "sale" | "rent" | "lease" | "all";
  bhk?: number;
  max_budget_cr?: number;
  budget_min_cr?: number;
  budget_max_cr?: number;
  listingKind?: "listing" | "requirement";
  budget_min_inr?: number;
  budget_max_inr?: number;
  furnishing?: string;
  min_car_parks?: number;
  pets_allowed?: boolean;
  community_restrictions?: string;
  deal_type?: "direct" | "side_by_side";
  min_last_seen?: string;
}) {
  const terms = [input.locality, input.city].map((value) => normalizeListingText(value)).filter(Boolean);
  const propertyType = input.property_type === "lease" ? "rent" : input.property_type;
  const maxBudget = input.max_budget_cr ?? input.budget_max_cr;

  return rows.filter((row) => {
    const haystack = normalizeListingText([
      row.area,
      row.sub_area,
      row.location,
      row.title,
      row.description,
      row.raw_message,
      row.source_group_name,
    ].filter(Boolean).join(" "));
    if (terms.length && !terms.every((term) => haystack.includes(term))) return false;

    const dealType = inferPublicDealType(row);
    if (input.listingKind === "requirement" && dealType !== "requirement") return false;
    if (input.listingKind === "listing" && dealType === "requirement") return false;
    if (propertyType && propertyType !== "all" && dealType !== propertyType) return false;
    if (input.bhk != null && row.bhk !== input.bhk) return false;
    if (maxBudget != null && row.price != null && row.price > maxBudget * 10_000_000) return false;
    if (input.budget_max_inr != null && (row.price == null || row.price > input.budget_max_inr)) return false;
    if (input.budget_min_cr != null && row.price != null && row.price < input.budget_min_cr * 10_000_000) return false;
    if (input.budget_min_inr != null && (row.price == null || row.price < input.budget_min_inr)) return false;
    if (input.furnishing && normalizeListingText(row.furnishing) !== normalizeListingText(input.furnishing)) return false;
    if (input.min_car_parks != null && (row.car_parks == null || row.car_parks < input.min_car_parks)) return false;
    if (input.pets_allowed != null && row.pets_allowed !== input.pets_allowed) return false;
    if (input.community_restrictions && !normalizeListingText(row.community_restrictions).includes(normalizeListingText(input.community_restrictions))) return false;
    if (input.deal_type && row.deal_type !== input.deal_type) return false;
    if (input.min_last_seen && (!row.last_seen || row.last_seen < input.min_last_seen)) return false;
    return true;
  });
}

async function fetchParsedMarketRows(limit: number, since?: string, filters?: {
  tenantId?: string;
  locality?: string;
  city?: string;
  buildingName?: string;
  bhk?: number;
  propertyType?: "sale" | "rent" | "lease" | "all";
  maxBudgetCr?: number;
  budgetMinCr?: number;
  listingKind?: "listing" | "requirement";
}) {
  let query = supabase
    .from("parsed_output_unified")
    .select(PARSED_MARKET_COLUMNS)
    .order("created_at", { ascending: false, nullsFirst: false })
    .limit(limit);

  if (!filters?.tenantId) throw new Error("Tenant scope is required for market search");
  query = query.eq("tenant_id", filters.tenantId);

  if (since) {
    query = query.gte("created_at", since);
  }

  if (filters?.locality) {
    const locality = filters.locality.trim().toLowerCase();
    query = query.or(`micro_market.ilike.%${locality}%,area.ilike.%${locality}%,location_raw.ilike.%${locality}%,building_name.ilike.%${locality}%`);
  }

  if (filters?.city) {
    const city = filters.city.trim().toLowerCase();
    query = query.or(`micro_market.ilike.%${city}%,area.ilike.%${city}%,location_raw.ilike.%${city}%`);
  }

  if (filters?.buildingName) {
    query = query.ilike("building_name", `%${filters.buildingName}%`);
  }

  if (filters?.bhk != null) {
    // `bhk` is stored as a configuration string in parsed_output (for example
    // `3 BHK`), not as the bare number returned by the NL parser.
    const bhk = String(filters.bhk);
    query = query.or(`bhk.eq.${bhk} BHK,bhk.eq.${bhk}BHK,bhk.eq.${bhk}`);
  }

  if (filters?.propertyType && filters.propertyType !== "all") {
    const type = filters.propertyType === "lease" ? "rent" : filters.propertyType;
    query = query.or(`transaction_type.ilike.%${type}%,intent.eq.${type},intent.eq.listing_${type}`);
  }

  if (filters?.listingKind === "requirement") {
    query = query.eq("intent", "requirement");
  } else if (filters?.listingKind === "listing") {
    query = query.neq("intent", "requirement");
  }

  const { data, error } = await query;
  if (error) throw new Error(error.message);
  const rows = (data || []) as Record<string, unknown>[];
  const rawIds = [...new Set(rows
    .map((row) => Number(row.raw_message_id || 0))
    .filter((id) => Number.isInteger(id) && id > 0))];
  const rawMap = new Map<number, Record<string, unknown>>();
  if (rawIds.length) {
    const rawResult = await supabase
      .from("raw_messages")
      .select("id,group_name,sender,sender_phone,message,timestamp")
      .eq("tenant_id", filters.tenantId)
      .in("id", rawIds);
    if (rawResult.error) throw new Error(`raw_messages: ${rawResult.error.message}`);
    for (const raw of rawResult.data || []) rawMap.set(Number(raw.id), raw as Record<string, unknown>);
  }
  return rows.map((row) => ({
    ...row,
    raw_messages: rawMap.get(Number(row.raw_message_id || 0)) || null,
  })).map(mapParsedRowToPublicListing);
}

async function fetchListingTableRows(limit: number, since?: string, filters?: {
  tenantId?: string;
  locality?: string;
  city?: string;
  buildingName?: string;
  bhk?: number;
  propertyType?: "sale" | "rent" | "lease" | "all";
  maxBudgetCr?: number;
  budgetMinCr?: number;
}) {
  const cleanFilter = (value: string) => value.trim().replace(/[%,()]/g, " ");
  const requestedType = filters?.propertyType === "lease" ? "rent" : filters?.propertyType;
  const specs = DIRECT_LISTING_SPECS.filter((spec) =>
    (!requestedType || requestedType === "all" || spec.transaction === requestedType)
    && (!filters?.bhk || spec.bhk)
  );
  const perTableLimit = Math.max(10, Math.ceil(limit / Math.max(specs.length, 1)) * 2);
  const responses = await Promise.all(specs.map(async (spec) => {
    const columns = [
      "id,raw_message_id,tenant_id,building_name,locality_raw,locality_resolved,micro_market,landmark_name,broker_name,broker_phone,summary_title,normalized_message,raw_payload,created_at,updated_at",
      spec.price,
      spec.area,
      spec.furnishing,
      spec.bhk ? "bhk" : "",
    ].filter(Boolean).join(",");
    let query = supabase
      .from(spec.table)
      .select(columns)
      .order("updated_at", { ascending: false, nullsFirst: false })
      .limit(perTableLimit);
    if (!filters?.tenantId) throw new Error("Tenant scope is required for market search");
    query = query.eq("tenant_id", filters.tenantId);
    if (since) query = query.gte("updated_at", since);
    if (filters?.locality) {
      const locality = cleanFilter(filters.locality);
      query = query.or(`micro_market.ilike.%${locality}%,locality_raw.ilike.%${locality}%,locality_resolved.ilike.%${locality}%,building_name.ilike.%${locality}%`);
    }
    if (filters?.city) {
      const city = cleanFilter(filters.city);
      query = query.or(`micro_market.ilike.%${city}%,locality_raw.ilike.%${city}%,locality_resolved.ilike.%${city}%`);
    }
    if (filters?.buildingName) query = query.ilike("building_name", `%${cleanFilter(filters.buildingName)}%`);
    if (filters?.bhk != null && spec.bhk) query = query.eq("bhk", filters.bhk);
    const { data, error } = await query;
    if (error) throw new Error(`${spec.table}: ${error.message}`);
    const typedRows = (data || []) as unknown as Array<Record<string, unknown>>;
    return typedRows.map((row): Record<string, unknown> => ({
      ...row,
      property_type: spec.propertyType,
      transaction_type: spec.transaction,
      intent: spec.transaction === "rent" ? "RENT" : "SELL",
      price: row[spec.price],
      area_sqft: row[spec.area],
      furnishing: row[spec.furnishing],
      price_unit: "abs",
      latest_raw_message_id: row.raw_message_id,
      representative_raw_message_id: row.raw_message_id,
      location_label: row.locality_raw || row.locality_resolved || row.micro_market,
      raw_message: parseMaybeJson(row.raw_payload).full_text || row.normalized_message,
    }));
  }));
  const rows = responses.flat();
  const rawIds = rows
    .filter((row) => row.bhk == null || row.price == null || row.area_sqft == null || PLACEHOLDER_TEXT.has(String(row.building_name || "").trim().toLowerCase()))
    .map((row) => Number(row.latest_raw_message_id || row.representative_raw_message_id || 0))
    .filter((id) => Number.isInteger(id) && id > 0);
  const rawMap = new Map<number, string>();
  if (rawIds.length) {
    const rawResult = await supabase.from("raw_messages").select("id,message").eq("tenant_id", filters?.tenantId).in("id", [...new Set(rawIds)]);
    if (!rawResult.error) {
      for (const row of rawResult.data || []) rawMap.set(Number(row.id), String(row.message || ""));
    }
  }
  return rows.map((row) => ({
    ...row,
    raw_message: rawMap.get(Number(row.latest_raw_message_id || row.representative_raw_message_id || 0)) || null,
  })).map(mapListingRowToPublicListing);
}

export async function logToolCall(
  brokerId: string | undefined,
  toolName: string,
  input: unknown,
  tenantId?: string,
) {
  console.log(JSON.stringify({ event: "mcp_tool_call", broker_id: brokerId || null, tool: toolName }));

  try {
    await supabase.from("agent_events").insert({
      tenant_id: tenantId || brokerId,
      event_type: "mcp_tool_call",
      description: `MCP tool called: ${toolName}`,
      metadata: { input },
    });
  } catch (error) {
    console.warn("Failed to write MCP analytics event:", error instanceof Error ? error.message : error);
  }
}

export async function searchPublicListings(input: {
  tenantId?: string;
  locality?: string;
  city?: string;
  property_type?: "sale" | "rent" | "lease" | "all";
  bhk?: number;
  max_budget_cr?: number;
  budget_min_cr?: number;
  budget_max_cr?: number;
  listingKind?: "listing" | "requirement";
  limit?: number;
  budget_min_inr?: number;
  budget_max_inr?: number;
  furnishing?: string;
  min_car_parks?: number;
  pets_allowed?: boolean;
  community_restrictions?: string;
  deal_type?: "direct" | "side_by_side";
  min_last_seen?: string;
  sort?: "recency" | "rent" | "relevance";
  offset?: number;
}) {
  if (!input.tenantId) throw new Error("Tenant scope is required for market search");
  const limit = clampLimit(input.limit);
  const filters = {
    locality: input.locality,
    city: input.city,
    bhk: input.bhk,
    propertyType: input.property_type,
    maxBudgetCr: input.max_budget_cr,
    budgetMinCr: input.budget_min_cr,
    listingKind: input.listingKind,
    budget_min_inr: input.budget_min_inr,
    budget_max_inr: input.budget_max_inr,
    furnishing: input.furnishing,
    min_car_parks: input.min_car_parks,
    pets_allowed: input.pets_allowed,
    community_restrictions: input.community_restrictions,
    deal_type: input.deal_type,
    min_last_seen: input.min_last_seen,
  };
  // Canonical inventory lives in `listings`. Requirements remain in
  // parsed_output because they are demand-side observations, not inventory.
  const rows = input.listingKind === "requirement"
    ? await fetchParsedMarketRows(limit * 3, undefined, { ...filters, tenantId: input.tenantId })
    : await fetchListingTableRows(limit * 3, undefined, { ...filters, tenantId: input.tenantId });
  const typed = normalizePublicListings(filterPublicListingRows(rows, input));
  if (input.listingKind === "requirement") return typed.slice(input.offset || 0, (input.offset || 0) + limit);

  const sourceRows = await searchSourceBackedListings({
    tenantId: input.tenantId,
    query: input.locality,
    locality: input.locality,
    transaction_type: input.property_type,
    bhk: input.bhk,
    budget_min_inr: input.budget_min_inr ?? (input.budget_min_cr != null ? input.budget_min_cr * 10_000_000 : undefined),
    budget_max_inr: input.budget_max_inr ?? ((input.max_budget_cr ?? input.budget_max_cr) != null ? (input.max_budget_cr ?? input.budget_max_cr)! * 10_000_000 : undefined),
    furnishing: input.furnishing,
    min_car_parks: input.min_car_parks,
    pets_allowed: input.pets_allowed,
    community_restrictions: input.community_restrictions,
    deal_type: input.deal_type,
    min_last_seen: input.min_last_seen,
    sort: input.sort,
    // Fetch enough source candidates to survive parsing/filtering, but keep
    // the raw scan bounded by the requested page instead of reading 2,000
    // wide rows for every market search.
    limit: Math.min(Math.max(limit * 10, 100), 1000),
  });
  const merged = [...typed, ...sourceRows];
  return normalizePublicListings(merged).slice(input.offset || 0, (input.offset || 0) + limit);
}

function normalizedToPublicListing(row: NormalizedListing): PublicListing {
  return {
    source_message_id: row.source_message_id,
    source_group_name: row.source_group_name,
    listing_type: row.transaction_type === "rent" || row.transaction_type === "lease" ? "listing_rent" : "listing_sale",
    area: row.locality,
    sub_area: row.locality,
    location: row.locality,
    price: row.rent_monthly_inr ?? row.sale_price_inr,
    price_type: row.transaction_type === "rent" || row.transaction_type === "lease" ? "month" : "abs",
    size_sqft: row.carpet_sqft,
    furnishing: row.furnishing,
    bhk: row.bhk,
    property_type: row.transaction_type,
    title: row.building,
    description: row.raw_message,
    raw_message: row.raw_message,
    cleaned_message: row.raw_message,
    primary_contact_name: row.brokers[0]?.name || null,
    primary_contact_number: row.brokers[0]?.phone || null,
    primary_contact_wa: row.brokers[0]?.phone || null,
    message_timestamp: row.last_seen,
    created_at: row.first_seen,
    listing_id: row.listing_id,
    transaction_type: row.transaction_type,
    building: row.building,
    locality: row.locality,
    micro_market: row.micro_market,
    road: row.road,
    carpet_sqft: row.carpet_sqft,
    floor: row.floor,
    car_parks: row.car_parks,
    rent_monthly_inr: row.rent_monthly_inr,
    rent_range_monthly_inr: row.rent_range_monthly_inr,
    rent_negotiable: row.rent_negotiable,
    final_price: row.final_price,
    deposit: row.deposit,
    brokerage_terms: row.brokerage_terms,
    pets_allowed: row.pets_allowed,
    community_restrictions: row.community_restrictions,
    possession: row.possession,
    deal_type: row.deal_type,
    first_seen: row.first_seen,
    last_seen: row.last_seen,
    repost_count: row.repost_count,
    source_groups: row.source_groups,
    brokers: row.brokers,
    source_message_ids: row.source_message_ids,
    confidence: row.confidence,
    location_confidence: row.location_confidence,
  };
}

export async function searchSourceBackedListings(input: {
  tenantId: string;
  query?: string;
  locality?: string;
  transaction_type?: "rent" | "sale" | "lease" | "all";
  bhk?: number;
  budget_min_inr?: number;
  budget_max_inr?: number;
  furnishing?: string;
  min_car_parks?: number;
  pets_allowed?: boolean;
  community_restrictions?: string;
  deal_type?: "direct" | "side_by_side";
  min_last_seen?: string;
  sort?: "recency" | "rent" | "relevance";
  since?: string;
  until?: string;
  scope?: "groups";
  limit?: number;
}) {
  if (!input.tenantId) throw new Error("Tenant scope is required for source-backed listing search");
  const limit = Math.min(Math.max(Math.floor(input.limit || 1000), 1), 2000);
  const until = input.until ? new Date(input.until) : new Date();
  const since = input.since ? new Date(input.since) : new Date(until.getTime() - 90 * 86400000);
  let query = supabase
    .from("raw_messages")
    // Keep this scan narrow. The raw payload is large and is not needed to
    // parse/filter a source-backed listing; selecting it made wide-window
    // searches move JSON before filtering.
    .select("id, group_name, sender, timestamp, message, is_group")
    .eq("tenant_id", input.tenantId)
    .gte("timestamp", since.toISOString())
    .lte("timestamp", until.toISOString())
    .order("timestamp", { ascending: false, nullsFirst: false })
    .limit(limit);
  query = query.eq("is_group", true);
  const { data, error } = await query;
  if (error) throw new Error(error.message);
  const queryTerms = String(input.query || "").toLowerCase().split(/[^a-z0-9]+/).filter((term) => term.length >= 3);
  const parsed = (data || []).flatMap((row: any) => {
    const text = String(row.message || "");
    if (queryTerms.length && !queryTerms.every((term) => text.toLowerCase().includes(term))) return [];
    return parseRawMessageListing({ rawId: row.id, group: row.group_name, timestamp: row.timestamp, sender: row.sender, phone: null, text });
  });
  const filtered = filterNormalizedListings(clusterNormalizedListings(parsed), {
    locality: input.locality,
    transaction_type: input.transaction_type,
    bhk: input.bhk,
    budget_min_inr: input.budget_min_inr,
    budget_max_inr: input.budget_max_inr,
    furnishing: input.furnishing,
    min_car_parks: input.min_car_parks,
    pets_allowed: input.pets_allowed,
    community_restrictions: input.community_restrictions,
    deal_type: input.deal_type,
    min_last_seen: input.min_last_seen,
  });
  return sortNormalizedListings(filtered, input.sort).map(normalizedToPublicListing);
}

export type RequirementSearchInput = {
  tenantId?: string;
  query?: string;
  locality?: string;
  city?: string;
  asset_type?: "residential" | "commercial" | "all";
  transaction_type?: "sale" | "rent" | "all";
  bhk?: number;
  budget_min?: number;
  budget_max?: number;
  limit?: number;
};

function requirementBhkValues(value: unknown): number[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => parseBhk(item)).filter((item): item is number => item != null);
}

function requirementMatchesFilters(row: Record<string, any>, input: RequirementSearchInput) {
  const type = String(row.req_type || "").toLowerCase();
  if (input.asset_type && input.asset_type !== "all" && !type.startsWith(input.asset_type)) return false;
  if (input.transaction_type && input.transaction_type !== "all" && !type.endsWith(input.transaction_type)) return false;
  if (input.locality) {
    const haystack = `${row.micro_market || ""} ${row.building_name || ""}`.toLowerCase();
    if (!haystack.includes(input.locality.toLowerCase())) return false;
  }
  if (input.bhk != null && !requirementBhkValues(row.bhk_options).some((value) => value === input.bhk)) return false;
  if (input.budget_min != null && row.budget_max != null && Number(row.budget_max) < input.budget_min) return false;
  if (input.budget_max != null && row.budget_min != null && Number(row.budget_min) > input.budget_max) return false;
  if (input.query) {
    const queryTokens = tokenizeMatchText(input.query);
    const haystack = `${row.building_name || ""} ${row.micro_market || ""} ${row.broker_name || ""}`.toLowerCase();
    if (queryTokens.length && !queryTokens.some((token) => haystack.includes(token))) return false;
  }
  return true;
}

export async function searchRequirements(input: RequirementSearchInput) {
  if (!input.tenantId) throw new Error("Tenant scope is required for requirement search");
  const limit = clampLimit(input.limit, 20, 100);
  let query = supabase
    .from("requirements_unified")
    .select("req_type, id, raw_message_id, tenant_id, building_name, micro_market, broker_name, broker_phone, bhk_options, budget_min, budget_max, carpet_area_min_sqft, carpet_area_max_sqft, status, created_at")
    .order("created_at", { ascending: false })
    .limit(Math.min(limit * 5, 100));
  query = query.eq("tenant_id", input.tenantId);

  if (input.asset_type && input.asset_type !== "all") query = query.ilike("req_type", `${input.asset_type}_%`);
  if (input.transaction_type && input.transaction_type !== "all") query = query.ilike("req_type", `%_${input.transaction_type}`);
  if (input.locality) query = query.or(`micro_market.ilike.%${input.locality}%,building_name.ilike.%${input.locality}%`);
  if (input.budget_min != null) query = query.gte("budget_max", input.budget_min);
  if (input.budget_max != null) query = query.lte("budget_min", input.budget_max);

  const { data, error } = await query;
  if (error) throw new Error(error.message);

  return (data || [])
    .filter((row: any) => requirementMatchesFilters(row, input))
    .slice(0, limit)
    .map((row: any) => ({
      id: `${row.req_type}:${row.id}`,
      requirement_id: row.id,
      requirement_type: row.req_type,
      raw_message_id: row.raw_message_id,
      locality: row.micro_market || null,
      building_name: row.building_name || null,
      broker_name: row.broker_name || null,
      broker_phone: row.broker_phone || null,
      bhk_options: row.bhk_options || [],
      budget_min: row.budget_min ?? null,
      budget_max: row.budget_max ?? null,
      area_min_sqft: row.carpet_area_min_sqft ?? null,
      area_max_sqft: row.carpet_area_max_sqft ?? null,
      status: row.status || null,
      created_at: row.created_at,
    }));
}

export type RequirementMatchInput = RequirementSearchInput & {
  requirement_id?: string;
  raw_text?: string;
  max_budget_cr?: number;
  source_mode?: "public" | "workspace" | "both";
};

export async function matchRequirementToInventory(input: RequirementMatchInput) {
  if (!input.tenantId) throw new Error("Tenant scope is required for requirement matching");
  let filters: RequirementSearchInput = { ...input };
  let requirement: Record<string, any> | null = null;

  if (input.requirement_id) {
    const [reqType, reqId] = input.requirement_id.split(":");
    if (!reqType || !reqId) throw new Error("requirement_id must use the id returned by requirement_search, e.g. residential_rent:123");
    const { data, error } = await supabase
      .from("requirements_unified")
      .select("req_type, id, building_name, micro_market, bhk_options, budget_min, budget_max, carpet_area_min_sqft, carpet_area_max_sqft")
      .eq("req_type", reqType)
      .eq("id", Number(reqId))
      .eq("tenant_id", input.tenantId)
      .maybeSingle();
    if (error) throw new Error(error.message);
    if (!data) return { requirement_id: input.requirement_id, total_considered: 0, items: [] };
    requirement = data as Record<string, any>;
    filters = {
      ...filters,
      locality: filters.locality || requirement.micro_market || requirement.building_name || undefined,
      bhk: filters.bhk ?? requirementBhkValues(requirement.bhk_options)[0],
      budget_min: filters.budget_min ?? requirement.budget_min ?? undefined,
      budget_max: filters.budget_max ?? requirement.budget_max ?? undefined,
      asset_type: filters.asset_type || (reqType.startsWith("commercial") ? "commercial" : "residential"),
      transaction_type: filters.transaction_type || (reqType.endsWith("rent") ? "rent" : "sale"),
    };
  }

  if (filters.budget_max == null && input.max_budget_cr != null) filters.budget_max = input.max_budget_cr * 10_000_000;
  const limit = clampLimit(input.limit, 10, 50);
  let query = supabase
    .from("listings_unified")
    .select("id, intent, transaction_type, property_type, bhk, price, price_unit, area_sqft, furnishing, location_label, micro_market, building_name, broker_name, broker_phone, latest_raw_message_id, first_seen, last_seen, created_at")
    .order("last_seen", { ascending: false, nullsFirst: false })
    .limit(200);
  query = query.eq("tenant_id", input.tenantId);
  if (filters.asset_type && filters.asset_type !== "all") query = query.ilike("property_type", `${filters.asset_type}%`);
  if (filters.transaction_type && filters.transaction_type !== "all") query = query.eq("transaction_type", filters.transaction_type);

  const { data, error } = await query;
  if (error) throw new Error(error.message);

  const locality = String(filters.locality || "").toLowerCase();
  const queryTokens = tokenizeMatchText(input.query || "");
  const items = (data || []).map((row: any) => {
    const locationText = `${row.micro_market || ""} ${row.location_label || ""} ${row.building_name || ""}`.toLowerCase();
    const price = row.price == null ? null : Number(row.price);
    let score = 0;
    const why: string[] = [];
    if (locality && locationText.includes(locality)) { score += 35; why.push("locality fit"); }
    if (filters.bhk != null && parseBhk(row.bhk) === filters.bhk) { score += 25; why.push("BHK fit"); }
    if (filters.budget_max != null && price != null) {
      if (price <= filters.budget_max) { score += 25; why.push("within budget"); }
      else if (price <= filters.budget_max * 1.1) { score += 8; why.push("slightly above budget"); }
    }
    if (filters.budget_min != null && price != null && price >= filters.budget_min) { score += 10; why.push("above minimum budget"); }
    const tokenHits = queryTokens.filter((token) => locationText.includes(token)).length;
    if (tokenHits) { score += Math.min(tokenHits * 5, 15); why.push(`${tokenHits} keyword hit${tokenHits === 1 ? "" : "s"}`); }
    if (row.last_seen) {
      const ageHours = Math.max(0, (Date.now() - new Date(row.last_seen).getTime()) / 3600000);
      if (ageHours <= 24) { score += 10; why.push("fresh listing"); }
      else if (ageHours <= 72) score += 5;
    }
    return {
      listing_id: row.id,
      title: row.building_name || row.location_label || "Listing",
      asset_type: row.property_type || null,
      transaction_type: row.transaction_type || null,
      bhk: row.bhk ?? null,
      price,
      price_unit: row.price_unit || null,
      area_sqft: row.area_sqft ?? null,
      locality: row.micro_market || row.location_label || null,
      broker_name: row.broker_name || null,
      broker_phone: row.broker_phone || null,
      latest_raw_message_id: row.latest_raw_message_id || null,
      score,
      why,
    };
  }).filter((item) => item.score > 0).sort((a, b) => b.score - a.score).slice(0, limit);

  return {
    requirement_id: input.requirement_id || null,
    requirement,
    total_considered: data?.length || 0,
    items,
  };
}

/** Stable, row-shaped payload for MCP clients. Raw WhatsApp text is omitted. */
export function toMarketSearchRow(row: PublicListing): Record<string, unknown> {
  const dealType = inferPublicDealType(row);
  const sourceText = String(row.raw_message || row.cleaned_message || row.description || "").trim();
  const firstSeen = row.first_seen || row.created_at || null;
  const lastSeen = row.last_seen || row.message_timestamp || row.created_at || null;
  return {
    id: row.source_message_id,
    source_message_id: row.source_message_id,
    building_name: row.title,
    listing_type: row.listing_type,
    // Keep the structured field numeric. Display-only callers can format it
    // as "3 BHK", but filters and downstream consumers must receive 3.
    bhk: row.bhk,
    price: row.price,
    price_unit: row.price_type,
    price_formatted: row.price == null ? null : formatCurrencyCr(row.price),
    area_sqft: row.size_sqft,
    furnishing: row.furnishing,
    broker_name: row.primary_contact_name,
    broker_phone: row.primary_contact_number,
    whatsapp_number: row.primary_contact_number,
    source_group_name: row.source_group_name,
    source_timestamp: row.message_timestamp || row.created_at,
    evidence_status: "source_backed_unverified",
    source_excerpt: sourceText ? sourceText.slice(0, 320) : null,
    listing_id: row.listing_id || row.source_message_id,
    transaction_type: row.transaction_type || dealType,
    building: row.building || row.title,
    locality: row.locality || row.sub_area || row.location || row.area,
    micro_market: row.micro_market || row.sub_area || row.location || row.area,
    road: row.road || null,
    carpet_sqft: row.carpet_sqft ?? row.size_sqft,
    floor: row.floor || null,
    car_parks: row.car_parks ?? null,
    rent_monthly_inr: row.rent_monthly_inr ?? (dealType === "rent" ? row.price : null),
    rent_range_monthly_inr: row.rent_range_monthly_inr || null,
    rent_negotiable: row.rent_negotiable ?? null,
    final_price: row.final_price ?? null,
    deposit: row.deposit || null,
    brokerage_terms: row.brokerage_terms || null,
    pets_allowed: row.pets_allowed ?? null,
    community_restrictions: row.community_restrictions || null,
    possession: row.possession || null,
    deal_type: row.deal_type || null,
    first_seen: firstSeen,
    last_seen: lastSeen,
    // Keep both machine-readable timestamps and explicit display labels. MCP
    // clients often summarize JSON and otherwise omit freshness fields.
    posted_on: firstSeen ? formatDate(firstSeen) : null,
    last_seen_on: lastSeen ? formatDate(lastSeen) : null,
    repost_count: row.repost_count ?? 1,
    source_groups: row.source_groups || (row.source_group_name ? [row.source_group_name] : []),
    brokers: row.brokers || (row.primary_contact_name || row.primary_contact_number ? [{ name: row.primary_contact_name, phone: row.primary_contact_number, firm: null }] : []),
    source_message_ids: row.source_message_ids || [row.source_message_id],
    confidence: row.confidence || {},
    location_confidence: row.location_confidence || "low",
  };
}

export async function getFreshStream(input: { tenantId?: string; hours?: number; city?: string; limit?: number }) {
  if (!input.tenantId) throw new Error("Tenant scope is required for fresh stream");
  const hours = Math.min(Math.max(input.hours ?? 72, 1), 168);
  const since = new Date(Date.now() - hours * 3600000).toISOString();
  const limit = clampLimit(input.limit, 50, 100);
  const rows = await fetchParsedMarketRows(limit * 2, since, { tenantId: input.tenantId });
  return normalizePublicListings(filterPublicListingRows(rows, { city: input.city })).slice(0, limit);
}

export async function getWorkspaceListings(input: {
  brokerId: string;
  limit?: number;
}) {
  const { data, error } = await supabase
    .from("listings_unified")
    .select("id, intent, transaction_type, property_type, bhk, price, price_unit, area_sqft, furnishing, location_label, micro_market, building_name, broker_name, broker_phone, created_at, last_seen")
    .eq("tenant_id", input.brokerId)
    .order("last_seen", { ascending: false, nullsFirst: false })
    .limit(clampLimit(input.limit, 25, 100));

  if (error) throw new Error(error.message);
  return (data || []).map((row: any) => ({
    id: String(row.id),
    structured_data: {
      title: row.building_name || row.location_label || "Saved listing",
      transaction_type: row.transaction_type,
      property_type: row.property_type,
      bhk: row.bhk,
      location: row.micro_market || row.location_label,
      price: row.price != null ? `${row.price} ${row.price_unit || "cr"}` : null,
      carpet_area: row.area_sqft,
      furnishing: row.furnishing,
      contact_number: row.broker_phone,
    },
    raw_text: [
      row.bhk,
      row.building_name,
      row.micro_market || row.location_label,
      row.price != null ? `${row.price} ${row.price_unit || "cr"}` : null,
    ].filter(Boolean).join(" "),
    created_at: row.last_seen || row.created_at,
  })) as Array<{
    id: string;
    structured_data: Record<string, unknown> | null;
    raw_text: string | null;
    created_at: string | null;
  }>;
}

export function describeSearch(input: {
  locality?: string;
  city?: string;
  bhk?: number;
  max_budget_cr?: number;
  budget_min_cr?: number;
  budget_max_cr?: number;
}) {
  const place = [input.locality, input.city].filter(Boolean).join(", ") || "all areas";
  const bhk = input.bhk ? `${input.bhk}BHK ` : "";
  const budget = formatBudgetRange(input.budget_min_cr, input.max_budget_cr ?? input.budget_max_cr);
  return `${bhk}${place}, ${budget}`;
}

function median(values: number[]) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 0 ? (sorted[middle - 1] + sorted[middle]) / 2 : sorted[middle];
}

type LeadRecordInput = {
  brokerId: string;
  name: string;
  phone?: string;
  recordType: "inventory_listing" | "buyer_requirement";
  rawText: string;
  source?: string;
  payload?: Record<string, unknown>;
  budget?: number | null;
  locationHint?: string | null;
  city?: string | null;
  locality?: string | null;
  urgency?: "high" | "medium" | "low" | null;
  priorityBucket?: "P1" | "P2" | "P3" | null;
  priorityScore?: number | null;
};

function normalizePhone(value?: string | null) {
  const digits = String(value || "").replace(/[^\d]/g, "");
  if (!digits) return "";
  if (digits.length === 10) return `+91${digits}`;
  if (digits.length === 12 && digits.startsWith("91")) return `+${digits}`;
  return value?.trim() || "";
}

function compactText(value?: string | null) {
  return String(value || "").trim();
}

function mcpFingerprint(prefix: string, brokerId: string, text: string) {
  return crypto
    .createHash("sha1")
    .update([prefix, brokerId, normalizeListingText(text)].join("|"))
    .digest("hex");
}

function splitDueDateTime(value?: string | null) {
  const parsed = value ? new Date(value) : new Date(Date.now() + 24 * 60 * 60 * 1000);
  const safeDate = Number.isNaN(parsed.getTime()) ? new Date(Date.now() + 24 * 60 * 60 * 1000) : parsed;
  return {
    due_date: safeDate.toISOString().slice(0, 10),
    due_time: safeDate.toISOString().slice(11, 19),
    due_at: safeDate.toISOString(),
  };
}

export async function getWorkspaceListingById(input: { brokerId: string; listingId: string }) {
  const { data, error } = await supabase
    .from("listings_unified")
    .select("id, intent, transaction_type, property_type, bhk, price, price_unit, area_sqft, furnishing, location_label, micro_market, building_name, broker_name, broker_phone, created_at, last_seen")
    .eq("tenant_id", input.brokerId)
    .eq("id", input.listingId)
    .maybeSingle();

  if (error) throw new Error(error.message);
  if (!data) return null;
  const row = data as Record<string, any>;
  return {
    id: String(row.id),
    title: row.building_name || row.location_label || "Saved listing",
    building_name: row.building_name || undefined,
    location: row.micro_market || row.location_label || undefined,
    transaction_type: row.transaction_type || undefined,
    property_type: row.property_type || undefined,
    bhk: row.bhk == null ? undefined : String(row.bhk),
    price: row.price == null ? undefined : `${row.price} ${row.price_unit || "cr"}`,
    area_sqft: row.area_sqft == null ? undefined : Number(row.area_sqft),
    furnishing: row.furnishing || undefined,
    contact_name: row.broker_name || undefined,
    contact_number: row.broker_phone || undefined,
    last_seen: row.last_seen || row.created_at || null,
  };
}

function fallbackLeadId(input: { recordType: string; phone?: string; locality?: string | null; rawText: string }) {
  const hash = crypto.createHash("sha256").update(input.rawText).digest("hex").slice(0, 12);
  return [input.recordType, input.phone || "unknown", input.locality || "na", hash].join(":");
}

function parseBudgetToCr(value?: string | number | null) {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }

  const text = String(value || "").trim().toLowerCase();
  if (!text) return null;
  const match = text.match(/(\d+(?:\.\d+)?)\s*(cr|crore|crores|lakh|lakhs|lac|lacs|k|thousand)?/i);
  if (!match) return null;
  const amount = Number(match[1]);
  if (!Number.isFinite(amount)) return null;
  const unit = (match[2] || "cr").toLowerCase();
  if (["cr", "crore", "crores"].includes(unit)) return amount;
  if (["lakh", "lakhs", "lac", "lacs"].includes(unit)) return amount / 100;
  if (["k", "thousand"].includes(unit)) return amount / 10000;
  return amount;
}

function inferUrgency(text: string): "high" | "medium" | "low" {
  if (/\b(urgent|immediate|today|asap|closing|hot)\b/i.test(text)) return "high";
  if (/\b(this week|soon|priority|follow up)\b/i.test(text)) return "medium";
  return "low";
}

function inferPriorityBucket(urgency: "high" | "medium" | "low"): "P1" | "P2" | "P3" {
  if (urgency === "high") return "P1";
  if (urgency === "medium") return "P2";
  return "P3";
}

function scoreFromUrgency(urgency: "high" | "medium" | "low") {
  if (urgency === "high") return 85;
  if (urgency === "medium") return 68;
  return 52;
}

async function upsertLeadRecord(input: LeadRecordInput) {
  const now = new Date().toISOString();
  const phone = normalizePhone(input.phone);
  const urgency = input.urgency || inferUrgency(input.rawText);
  const priorityBucket = input.priorityBucket || inferPriorityBucket(urgency);
  const priorityScore = input.priorityScore ?? scoreFromUrgency(urgency);
  const locality = input.locality || input.locationHint || null;

  let clientId: number | null = null;
  if (phone) {
    const { data: existingClient, error: existingError } = await supabase
      .from("clients")
      .select("id")
      .eq("tenant_id", input.brokerId)
      .eq("phone", phone)
      .order("updated_at", { ascending: false })
      .limit(1)
      .maybeSingle();
    if (existingError) throw new Error(existingError.message);
    clientId = existingClient?.id ?? null;
  }

  // A name alone never establishes identity: two different clients can share
  // one, and same-name + same-text can still be two different people. Clients
  // are therefore NEVER looked up by name - each save without a phone gets
  // its own client row. Retries are handled by request keys (keyed saves),
  // not by guessing who a name refers to.
  const clientName = compactText(input.name) || "MCP Lead";

  if (clientId == null) {
    const { data: clientRow, error: clientError } = await supabase
      .from("clients")
      .insert({
        tenant_id: input.brokerId,
        name: clientName,
        phone: phone || null,
        notes: input.rawText,
        status: "active",
        created_at: now,
        updated_at: now,
      })
      .select("id")
      .single();
    if (clientError) throw new Error(clientError.message);
    clientId = clientRow.id;
  }

  let requirementId: number | null = null;
  let requirementReplayed = false;
  if (requirementId == null && phone && input.recordType === "buyer_requirement") {
    // Phone-identified client: the exact same requirement text for this
    // client in this tenant returns the existing row, however old it is.
    // Any change to the text intentionally creates a separate requirement.
    const { data: existingRequirement, error: existingRequirementError } = await supabase
      .from("client_requirements")
      .select("id")
      .eq("tenant_id", input.brokerId)
      .eq("client_id", clientId)
      .eq("notes", input.rawText)
      .order("created_at", { ascending: false })
      .limit(1)
      .maybeSingle();
    if (existingRequirementError) throw new Error(existingRequirementError.message);
    if (existingRequirement) {
      requirementId = existingRequirement.id as number;
      requirementReplayed = true;
    }
  }

  if (requirementId == null && input.recordType === "buyer_requirement") {
    const { data: requirementRow, error: requirementError } = await supabase
      .from("client_requirements")
      .insert({
        tenant_id: input.brokerId,
        client_id: clientId,
        intent: "requirement",
        bhk: Array.isArray(input.payload?.bhk_preference)
          ? (input.payload?.bhk_preference as unknown[]).join(", ")
          : null,
        price_max: input.budget ?? null,
        micro_market: locality,
        notes: input.rawText,
        created_at: now,
        updated_at: now,
      })
      .select("id")
      .single();
    if (requirementError) throw new Error(requirementError.message);
    requirementId = requirementRow.id;
  }

  return {
    lead_id: requirementId ? String(requirementId) : String(clientId),
    client_id: clientId,
    requirement_id: requirementId,
    phone: phone || null,
    priority_bucket: priorityBucket,
    urgency,
    priority_score: priorityScore,
    requirement_replayed: requirementReplayed,
  };
}

export async function saveListingRecord(input: {
  brokerId: string;
  createdByUserId?: string;
  tenantId: string;
  asset_type: "residential" | "commercial";
  transaction_type: "sale" | "rent";
  title?: string;
  name?: string;
  phone?: string;
  raw_text: string;
  bhk?: string | number;
  location?: string;
  price?: string | number;
  deposit_amount?: string | number;
  carpet_area?: string | number;
  furnishing?: string;
  possession_date?: string;
  contact_number?: string;
}) {
  const visibility = await resolveMcpVisibility(input.tenantId);
  const structured = {
    title: input.title || null,
    asset_type: input.asset_type,
    transaction_type: input.transaction_type,
    bhk: input.bhk || null,
    location: input.location || null,
    price: input.price || null,
    deposit_amount: input.deposit_amount || null,
    carpet_area: input.carpet_area || null,
    furnishing: input.furnishing || null,
    possession_date: input.possession_date || null,
    contact_number: normalizePhone(input.contact_number || input.phone) || null,
    source: "mcp",
    visibility: visibility.visibility,
    source_scope: visibility.source_scope,
  };

  const fingerprint = mcpFingerprint(
    `mcp-listing:${input.asset_type}:${input.transaction_type}`,
    input.tenantId,
    input.raw_text,
  );
  const rawMessagePayload = {
    tenant_id: input.tenantId,
    group_name: "MCP saved listing",
    sender: input.name || "MCP",
    sender_phone: structured.contact_number,
    message: input.raw_text,
    message_type: "text",
    timestamp: new Date().toISOString(),
    source: "mcp",
    raw_payload: {
      ...structured,
      owner_user_id: input.createdByUserId || input.brokerId,
      created_by_user_id: input.createdByUserId || input.brokerId,
      // MCP has no group context, so excluded-group logic is not applicable.
      source_scope: visibility.source_scope,
      visibility: visibility.visibility,
    },
    message_uid: fingerprint,
    synced_at: new Date().toISOString(),
    processed: true,
    extraction_suppressed: true,
  };

  // Typed listing tables require provenance. Reuse the source message on an
  // idempotent retry, otherwise create one before writing the typed row.
  const { data: existingMessage, error: existingMessageError } = await supabase
    .from("raw_messages")
    .select("id")
    .eq("tenant_id", input.tenantId)
    .eq("message_uid", fingerprint)
    .limit(1)
    .maybeSingle();
  if (existingMessageError) throw new Error(existingMessageError.message);

  let rawMessageId = existingMessage?.id as number | undefined;
  if (!rawMessageId) {
    const { data: insertedMessage, error: messageError } = await supabase
      .from("raw_messages")
      .insert(rawMessagePayload)
      .select("id")
      .single();
    if (messageError) throw new Error(messageError.message);
    rawMessageId = insertedMessage.id as number;
  }

  const typed = buildMcpTypedListing(input, structured, fingerprint, rawMessageId, visibility);

  // Create-or-return-existing: a retry of the same save returns the existing
  // listing WITHOUT mutating it and without creating another lead. Nothing
  // about an already-saved row is ever updated by this path.
  const { data: existingListing, error: existingListingError } = await supabase
    .from(typed.table)
    .select("id, created_at")
    .eq("source_fingerprint", fingerprint)
    .limit(1)
    .maybeSingle();
  if (existingListingError) throw new Error(existingListingError.message);
  if (existingListing) {
    return {
      listing_id: existingListing.id,
      created_at: existingListing.created_at,
      lead: null,
      listing: structured,
      idempotent_replay: true,
    };
  }

  let data: { id: number; created_at: string } | null = null;
  const { data: inserted, error } = await supabase
    .from(typed.table)
    .insert(typed.row)
    .select("id, created_at")
    .single();

  if (error && (error as { code?: string }).code === "23505") {
    // Concurrent save of the identical listing lost the insert race: return
    // the row the other request created, unmodified.
    const { data: raced, error: racedError } = await supabase
      .from(typed.table)
      .select("id, created_at")
      .eq("source_fingerprint", fingerprint)
      .limit(1)
      .maybeSingle();
    if (racedError) throw new Error(racedError.message);
    if (raced) {
      return {
        listing_id: raced.id,
        created_at: raced.created_at,
        lead: null,
        listing: structured,
        idempotent_replay: true,
      };
    }
  }
  if (error) throw new Error(error.message);
  data = inserted;

  const lead = await upsertLeadRecord({
    brokerId: input.tenantId,
    name: input.name || "MCP Listing",
    phone: input.phone || input.contact_number,
    recordType: "inventory_listing",
    rawText: input.raw_text,
    source: "mcp",
    locationHint: input.location || null,
    locality: input.location || null,
    budget: parseBudgetToCr(input.price),
    payload: structured,
  });

  return {
    listing_id: data?.id || null,
    created_at: data?.created_at || null,
    lead,
    listing: structured,
    idempotent_replay: false,
  };
}

export function buildMcpTypedListing(
  input: {
    brokerId: string;
    tenantId: string;
    asset_type: "residential" | "commercial";
    transaction_type: "sale" | "rent";
    title?: string;
    name?: string;
    phone?: string;
    raw_text: string;
    bhk?: string | number;
    location?: string;
    price?: string | number;
    deposit_amount?: string | number;
    carpet_area?: string | number;
    furnishing?: string;
    possession_date?: string;
    contact_number?: string;
  },
  structured: Record<string, unknown>,
  sourceFingerprint: string,
  rawMessageId: number,
  visibility: { visibility: "workspace_private"; source_scope: "mcp" } = {
    visibility: "workspace_private",
    source_scope: "mcp",
  },
) {
  const assetType = input.asset_type;
  const transactionType = input.transaction_type;
  const table = `${assetType}_${transactionType}_listings`;
  const area = toNumber(input.carpet_area);
  const price = parseMcpTypedPrice(input.price, transactionType, area);
  const depositAmount = parseMcpFlatAmount(input.deposit_amount);
  const locality = input.location || null;
  const common = {
    raw_message_id: rawMessageId,
    tenant_id: input.tenantId,
    listing_index: 0,
    asset_type: assetType,
    transaction_type: transactionType,
    visibility: visibility.visibility,
    source_scope: visibility.source_scope,
    source_fingerprint: sourceFingerprint,
    locality_raw: locality,
    locality_resolved: locality,
    micro_market: locality,
    broker_name: input.name || null,
    broker_phone: normalizePhone(input.contact_number || input.phone) || null,
    summary_title: input.title?.trim() || null,
    normalized_message: input.raw_text,
    raw_payload: { full_text: input.raw_text, structured },
    ai_extraction: { source: "mcp", ...structured },
    needs_review: true,
    validation_flags: ["mcp_manual_save"],
    extraction_confidence: "low",
    deal_tags: [],
    carpet_area_sqft: area,
    price_raw_text: input.price || null,
    price_qualifier: null,
  } as Record<string, unknown>;

  if (assetType === "commercial") {
    common.commercial_use_type = "mixed_use";
    common.fitout_status = normalizeMcpFitout(input.furnishing);
  } else {
    common.bhk = parseBhk(input.bhk);
    common.furnishing_status = normalizeMcpFurnishing(input.furnishing);
    if (transactionType === "sale" && input.possession_date) {
      common.possession_date = input.possession_date;
    }
  }

  if (transactionType === "rent") {
    if (price.perSqft != null) {
      common.rent_per_sqft = price.perSqft;
    }
    common.monthly_rent = price.total;
    if (depositAmount != null) common.deposit_amount = depositAmount;
    if (assetType === "commercial") {
      common.price_basis = "carpet";
    } else if (input.possession_date) {
      common.available_from = input.possession_date;
    }
  } else {
    if (price.perSqft != null) common.price_per_sqft = price.perSqft;
    common.total_asking_price = price.total;
    if (assetType === "commercial") common.price_basis = "carpet";
  }

  return { table, row: Object.fromEntries(Object.entries(common).filter(([, value]) => value !== null && value !== undefined)) };
}

/** MCP has no group JID; organization privacy mode is the complete scope. */
export async function resolveMcpVisibility(tenantId: string): Promise<{
  visibility: "workspace_private";
  source_scope: "mcp";
}> {
  const { data, error } = await supabase
    .from("organizations")
    .select("privacy_mode, share_listings")
    .eq("id", tenantId)
    .maybeSingle();
  if (error) throw new Error(`Unable to resolve organization privacy mode: ${error.message}`);
  return mcpVisibilityFromOrganization(data || undefined);
}

export function mcpVisibilityFromOrganization(data?: {
  privacy_mode?: unknown;
  share_listings?: boolean | null;
}): { visibility: "workspace_private"; source_scope: "mcp" } {
  // MCP-created inventory is always private to the authenticated workspace.
  // Legacy sharing flags cannot create a cross-tenant record.
  return {
    visibility: "workspace_private",
    source_scope: "mcp",
  };
}

function parseMcpTypedPrice(value: string | number | undefined, transactionType: "sale" | "rent", area: number | null) {
  if (!value) return { total: null, perSqft: null };
  const text = String(value).toLowerCase().replace(/,/g, "");
  const numberMatch = text.match(/\d+(?:\.\d+)?/);
  if (!numberMatch) return { total: null, perSqft: null };
  const amount = Number(numberMatch[0]);
  if (/\b(psf|per\s*sq\.?\s*ft|per\s*sqft)\b/.test(text)) {
    return { total: area ? amount * area : null, perSqft: amount };
  }
  const multiplier = /\b(cr|crore|crores)\b/.test(text)
    ? 10_000_000
    : /\b(lac|lakh|lakhs|lacs|l)\b/.test(text)
      ? 100_000
      : /\b(k|thousand)\b/.test(text)
        ? 1_000
        : 1;
  const total = amount * multiplier;
  return { total: transactionType === "rent" ? total : total, perSqft: null };
}

function parseMcpFlatAmount(value: string | number | undefined) {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value !== "string") return null;
  const normalized = value.replace(/,/g, "").trim();
  return /^\d+(?:\.\d+)?$/.test(normalized) ? Number(normalized) : null;
}

function normalizeMcpFurnishing(value?: string) {
  const text = (value || "").toLowerCase();
  if (text.includes("semi")) return "semi_furnished";
  if (text.includes("furnish")) return "fully_furnished";
  if (text.includes("bare") || text.includes("unfurnish")) return "unfurnished";
  return undefined;
}

function normalizeMcpFitout(value?: string) {
  const text = (value || "").toLowerCase();
  if (text.includes("plug") || text.includes("fully fitted")) return "plug_and_play";
  if (text.includes("warm")) return "warmshell";
  if (text.includes("bare")) return "bareshell";
  return undefined;
}

export async function createRequirementRecord(input: {
  brokerId: string;
  name?: string;
  phone?: string;
  raw_text: string;
  budget?: string | number;
  location_pref?: string;
  timeline?: string;
  possession?: string;
  bhk_preference?: string[];
  property_type?: string;
  listing_type?: string;
  saveRequestKey?: string;
}) {
  const budgetCr = parseBudgetToCr(input.budget);
  const payload = {
    budget: budgetCr,
    location_pref: input.location_pref || null,
    timeline: input.timeline || null,
    possession: input.possession || null,
    bhk_preference: input.bhk_preference || [],
    property_type: input.property_type || null,
    listing_type: input.listing_type || null,
  };

  const saveRequestKey = compactText(input.saveRequestKey) || null;
  if (saveRequestKey) {
    // Durable request-scoped idempotency, atomic in one database transaction
    // (migration 20261126120000_mcp_requirement_save_idempotency): the gate
    // row and the CRM rows commit or roll back together, so there is no
    // partial state to take over. Concurrent saves with the same key
    // serialize on the gate's unique index; the loser returns the winner's
    // committed ids unchanged. A NEW key always saves distinctly, even for
    // identical name+text - keyed saves never reuse clients by name and are
    // never collapsed by content matching. A phone reuses the client because
    // a phone number is identity, not a heuristic.
    const { data: saveResult, error: saveError } = await supabase.rpc("mcp_save_requirement", {
      p_tenant_id: input.brokerId,
      p_save_request_key: saveRequestKey,
      p_name: input.name || "MCP Requirement",
      p_phone: input.phone || null,
      p_raw_text: input.raw_text,
      p_budget: budgetCr,
      p_location: input.location_pref || null,
      p_bhk: Array.isArray(input.bhk_preference) ? input.bhk_preference.join(", ") : null,
    });
    if (saveError) throw new Error(saveError.message);
    const keyed = saveResult as { replayed?: boolean; client_id: number; requirement_id: number };
    return {
      requirement: payload,
      lead: {
        lead_id: String(keyed.requirement_id),
        client_id: keyed.client_id,
        requirement_id: keyed.requirement_id,
        phone: normalizePhone(input.phone) || null,
        priority_bucket: null,
        urgency: null,
        priority_score: null,
        requirement_replayed: keyed.replayed === true,
      },
      idempotent_replay: keyed.replayed === true,
    };
  }

  // Unkeyed saves: a phone-identified client replays the exact same saved
  // text (best-effort); without a phone every save creates its own client
  // row, including retries - clients are never identified by name. There is
  // no durability or race guarantee on this path: exactly-once retries must
  // pass saveRequestKey, which is the supported retry mechanism.
  const lead = await upsertLeadRecord({
    brokerId: input.brokerId,
    name: input.name || "MCP Requirement",
    phone: input.phone,
    recordType: "buyer_requirement",
    rawText: input.raw_text,
    source: "mcp",
    budget: budgetCr,
    locationHint: input.location_pref || null,
    locality: input.location_pref || null,
    payload,
  });

  return {
    requirement: payload,
    lead,
    idempotent_replay: lead.requirement_replayed === true,
  };
}

export async function scheduleFollowUp(input: {
  brokerId: string;
  lead_id?: string;
  lead_name: string;
  lead_phone?: string;
  due_at?: string;
  notes?: string;
  action_type?: "call" | "email" | "visit";
  priority_bucket?: "P1" | "P2" | "P3";
}) {
  const due = splitDueDateTime(input.due_at);
  const { error } = await supabase
    .from("follow_ups")
    .insert({
      tenant_id: input.brokerId,
      client_id: input.lead_id && /^\d+$/.test(input.lead_id) ? Number(input.lead_id) : null,
      broker_phone: normalizePhone(input.lead_phone) || null,
      follow_up_type: input.action_type || "call",
      title: input.lead_name,
      due_date: due.due_date,
      due_time: due.due_time,
      status: "pending",
      notes: input.notes || null,
      created_at: new Date().toISOString(),
    });

  if (error) throw new Error(error.message);

  return {
    scheduled: true,
    due_at: due.due_at,
    action_type: input.action_type || "call",
  };
}

export async function getBrokerActivity(input: { brokerId: string; days?: number }) {
  const days = Math.min(Math.max(input.days ?? 7, 1), 90);
  const since = new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();

  const [listingResult, requirementResult, messageResult, followUpResult] = await Promise.all([
    supabase
      .from("listings_unified")
      .select("micro_market, location_label, created_at")
      .eq("tenant_id", input.brokerId)
      .gte("created_at", since)
      .order("created_at", { ascending: false })
      .limit(200),
    supabase
      .from("client_requirements")
      .select("micro_market, created_at")
      .eq("tenant_id", input.brokerId)
      .gte("created_at", since)
      .order("created_at", { ascending: false })
      .limit(200),
    supabase
      .from("raw_messages")
      .select("sender_jid, group_name, message, sender, timestamp, created_at")
      .eq("tenant_id", input.brokerId)
      .eq("is_group", true)
      .gte("created_at", since)
      .order("created_at", { ascending: false })
      .limit(200),
    supabase
      .from("follow_ups")
      .select("title, due_date, due_time, status, broker_phone")
      .eq("tenant_id", input.brokerId)
      .eq("status", "pending")
      .order("due_date", { ascending: true })
      .limit(25),
  ]);

  if (listingResult.error) throw new Error(listingResult.error.message);
  if (requirementResult.error) throw new Error(requirementResult.error.message);
  if (messageResult.error) throw new Error(messageResult.error.message);
  if (followUpResult.error) throw new Error(followUpResult.error.message);

  const listings = listingResult.data || [];
  const requirements = requirementResult.data || [];
  const messages = messageResult.data || [];
  const followUps = followUpResult.data || [];
  const localities = new Map<string, number>();

  for (const row of [...listings, ...requirements]) {
    const locality = String((row as any).micro_market || (row as any).location_label || "").trim();
    if (!locality) continue;
    localities.set(locality, (localities.get(locality) || 0) + 1);
  }

  return {
    days,
    leads_total: listings.length + requirements.length,
    listings_total: listings.length,
    requirements_total: requirements.length,
    p1_total: 0,
    messages_total: messages.length,
    active_chats: new Set(messages.map((row) => row.sender_jid || row.group_name).filter(Boolean)).size,
    pending_follow_ups: followUps.length,
    next_follow_up: followUps[0]
      ? {
          lead_name: followUps[0].title,
          due_at: [followUps[0].due_date, followUps[0].due_time].filter(Boolean).join(" "),
          status: followUps[0].status,
        }
      : null,
    top_localities: [...localities.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5)
      .map(([locality, count]) => ({ locality, count })),
  };
}

export async function getHotLeadTriage(input: { brokerId: string; days?: number; limit?: number }) {
  const days = Math.min(Math.max(input.days ?? 7, 1), 30);
  const since = new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();

  const [requirementResult, followUpResult] = await Promise.all([
    supabase
      .from("client_requirements")
      .select("id, client_id, intent, bhk, price_max, micro_market, building_name, notes, created_at, updated_at, clients(name, phone)")
      .eq("tenant_id", input.brokerId)
      .gte("created_at", since)
      .order("created_at", { ascending: false, nullsFirst: false })
      .limit(100),
    supabase
      .from("follow_ups")
      .select("client_id, title, broker_phone, due_date, due_time, status, notes")
      .eq("tenant_id", input.brokerId)
      .eq("status", "pending")
      .order("due_date", { ascending: true })
      .limit(100),
  ]);

  if (requirementResult.error) throw new Error(requirementResult.error.message);
  if (followUpResult.error) throw new Error(followUpResult.error.message);

  const requirements = requirementResult.data || [];
  const followUps = followUpResult.data || [];
  const now = Date.now();
  const followUpByClientId = new Map<number, typeof followUps[number]>();
  const followUpByPhone = new Map<string, typeof followUps[number]>();

  for (const item of followUps) {
    if (item.client_id) followUpByClientId.set(Number(item.client_id), item);
    if (item.broker_phone) followUpByPhone.set(item.broker_phone, item);
  }

  const scored = requirements.map((lead: any) => {
    const client = Array.isArray(lead.clients) ? lead.clients[0] : lead.clients;
    const phone = client?.phone || null;
    const followUp = (lead.client_id && followUpByClientId.get(Number(lead.client_id)))
      || (phone && followUpByPhone.get(phone))
      || null;
    const leadText = String(lead.notes || "").toLowerCase();

    let score = 0;

    if (/\b(site visit|visit|inspection|closing|token|final|urgent|asap|immediate)\b/i.test(leadText)) {
      score += 10;
    }

    if (followUp?.due_date) {
      const dueAt = new Date(`${followUp.due_date}T${followUp.due_time || "00:00:00"}`).getTime();
      if (!Number.isNaN(dueAt)) {
        if (dueAt <= now) score += 18;
        else if (dueAt - now <= 24 * 60 * 60 * 1000) score += 10;
      }
    } else {
      score += 6;
    }

    if (lead.micro_market) score += 6;
    if (lead.price_max != null) score += 4;

    const why = [
      followUp?.due_date
        ? new Date(`${followUp.due_date}T${followUp.due_time || "00:00:00"}`).getTime() <= now
          ? "follow-up overdue"
          : "follow-up scheduled"
        : "no follow-up booked",
      lead.micro_market ? "locality known" : null,
      lead.price_max != null ? "budget known" : null,
    ].filter(Boolean) as string[];

    return {
      lead_id: String(lead.id),
      name: client?.name || followUp?.title || "Unknown lead",
      phone,
      record_type: "buyer_requirement",
      location: lead.micro_market || lead.building_name || null,
      budget: lead.price_max ?? null,
      priority_bucket: null,
      urgency: null,
      due_at: followUp?.due_date ? [followUp.due_date, followUp.due_time].filter(Boolean).join(" ") : null,
      score,
      why,
      next_action: followUp?.due_date
        ? "Call or message this lead before the due follow-up slips further."
        : "Book a follow-up now and confirm exact budget, locality, and timeline.",
      raw_text: lead.notes || null,
    };
  });

  const items = scored
    .sort((a, b) => b.score - a.score)
    .slice(0, clampLimit(input.limit, 10, 25));

  return {
    days,
    total_candidates: requirements.length,
    pending_follow_ups: followUps.length,
    items,
  };
}

function tokenizeMatchText(value: string) {
  return String(value || "")
    .toLowerCase()
    .split(/[^a-z0-9]+/i)
    .map((item) => item.trim())
    .filter((item) => item.length >= 3);
}

export async function matchBuyerToInventory(input: {
  brokerId: string;
  tenantId?: string;
  raw_text?: string;
  locality?: string;
  city?: string;
  bhk?: number;
  max_budget_cr?: number;
  property_type?: "sale" | "rent" | "lease" | "all";
  source_mode?: "public" | "workspace" | "both";
  limit?: number;
}) {
  if (!input.tenantId) throw new Error("Tenant scope is required for inventory matching");
  const sourceMode = input.source_mode || "both";
  const limit = clampLimit(input.limit, 8, 20);
  const queryTokens = tokenizeMatchText([
    input.raw_text || "",
    input.locality || "",
    input.city || "",
    input.bhk ? `${input.bhk} bhk` : "",
  ].join(" "));

  const [publicRows, workspaceRows] = await Promise.all([
    sourceMode === "workspace"
      ? Promise.resolve([])
      : searchPublicListings({
          tenantId: input.tenantId,
          locality: input.locality,
          city: input.city,
          property_type: input.property_type,
          bhk: input.bhk,
          max_budget_cr: input.max_budget_cr,
          listingKind: "listing",
          limit: 30,
        }),
    sourceMode === "public"
      ? Promise.resolve([])
      : getWorkspaceListings({ brokerId: input.brokerId, limit: 30 }),
  ]);

  const publicMatches = publicRows.map((row) => {
    let score = 0;
    const why: string[] = [];
    const localityText = `${row.sub_area || ""} ${row.area || ""} ${row.location || ""}`.toLowerCase();
    if (input.locality && localityText.includes(input.locality.toLowerCase())) {
      score += 28;
      why.push("locality fit");
    }
    if (input.city && localityText.includes(input.city.toLowerCase())) {
      score += 10;
      why.push("city fit");
    }
    if (input.bhk != null && row.bhk === input.bhk) {
      score += 20;
      why.push("BHK fit");
    }
    if (input.max_budget_cr != null && row.price != null) {
      if (row.price <= input.max_budget_cr) {
        score += 22;
        why.push("within budget");
      } else if (row.price <= input.max_budget_cr * 1.12) {
        score += 8;
        why.push("slightly above budget");
      }
    }
    const haystack = `${row.title || ""} ${row.description || ""} ${row.cleaned_message || ""} ${row.raw_message || ""}`.toLowerCase();
    const tokenHits = queryTokens.filter((token) => haystack.includes(token)).length;
    if (tokenHits > 0) {
      score += Math.min(tokenHits * 4, 16);
      why.push(`${tokenHits} keyword hit${tokenHits > 1 ? "s" : ""}`);
    }
    if (row.message_timestamp) {
      const ageHours = Math.max(0, (Date.now() - new Date(row.message_timestamp).getTime()) / 3600000);
      if (ageHours <= 24) {
        score += 10;
        why.push("fresh listing");
      } else if (ageHours <= 72) {
        score += 5;
      }
    }
    return {
      source: "public" as const,
      source_id: row.source_message_id,
      title: row.title || listingLabel(row),
      location: row.sub_area || row.area || row.location || null,
      price: row.price,
      bhk: row.bhk,
      size_sqft: row.size_sqft,
      contact: row.primary_contact_wa || row.primary_contact_number || null,
      created_at: row.message_timestamp || row.created_at,
      score,
      why,
      raw_text: row.raw_message || row.cleaned_message || row.description || null,
    };
  });

  const workspaceMatches = workspaceRows.map((row) => {
    const structured = row.structured_data || {};
    const location = String(structured.location || structured.locality || "").trim() || null;
    const bhkValue = parseBhk(structured.bhk);
    const priceText = String(structured.price || "").trim();
    const priceCr = parseBudgetToCr(priceText);
    let score = 0;
    const why: string[] = [];

    if (input.locality && location?.toLowerCase().includes(input.locality.toLowerCase())) {
      score += 28;
      why.push("locality fit");
    }
    if (input.bhk != null && bhkValue === input.bhk) {
      score += 20;
      why.push("BHK fit");
    }
    if (input.max_budget_cr != null && priceCr != null) {
      if (priceCr <= input.max_budget_cr) {
        score += 22;
        why.push("within budget");
      } else if (priceCr <= input.max_budget_cr * 1.12) {
        score += 8;
        why.push("slightly above budget");
      }
    }

    const haystack = `${row.raw_text || ""} ${JSON.stringify(structured)}`.toLowerCase();
    const tokenHits = queryTokens.filter((token) => haystack.includes(token)).length;
    if (tokenHits > 0) {
      score += Math.min(tokenHits * 4, 16);
      why.push(`${tokenHits} keyword hit${tokenHits > 1 ? "s" : ""}`);
    }

    if (row.created_at) {
      const ageHours = Math.max(0, (Date.now() - new Date(row.created_at).getTime()) / 3600000);
      if (ageHours <= 24) {
        score += 8;
        why.push("fresh CRM listing");
      } else if (ageHours <= 72) {
        score += 4;
      }
    }

    return {
      source: "workspace" as const,
      source_id: row.id,
      title: String(structured.title || structured.location || "Saved listing"),
      location,
      price: priceCr,
      bhk: bhkValue,
      size_sqft: toNumber(structured.carpet_area || structured.size_sqft),
      contact: String(structured.contact_number || "").trim() || null,
      created_at: row.created_at,
      score,
      why,
      raw_text: row.raw_text,
    };
  });

  const items = [...publicMatches, ...workspaceMatches]
    .filter((item) => item.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit)
    .map((item) => ({
      ...item,
      suggested_action: item.contact
        ? "Send this buyer the listing summary and confirm viewing interest."
        : "Review the listing details and confirm the best contact path before sharing.",
      weak_points: [
        item.price == null ? "price unclear" : null,
        item.location == null ? "location unclear" : null,
        item.bhk == null ? "BHK unclear" : null,
      ].filter(Boolean),
    }));

  return {
    source_mode: sourceMode,
    total_considered: publicMatches.length + workspaceMatches.length,
    items,
  };
}

export async function getPendingFollowUps(input: { brokerId: string; limit?: number }) {
  const { data, error } = await supabase
    .from("follow_ups")
    .select("id, client_id, title, broker_phone, follow_up_type, due_date, due_time, status, notes, created_at")
    .eq("tenant_id", input.brokerId)
    .eq("status", "pending")
    .order("due_date", { ascending: true })
    .limit(clampLimit(input.limit, 25, 100));

  if (error) throw new Error(error.message);
  return (data || []).map((row: any) => ({
    lead_id: row.client_id ? String(row.client_id) : String(row.id),
    lead_name: row.title,
    lead_phone: row.broker_phone,
    action_type: row.follow_up_type,
    due_at: [row.due_date, row.due_time].filter(Boolean).join(" "),
    status: row.status,
    notes: row.notes,
    priority_bucket: null,
    created_at: row.created_at,
  }));
}

export async function getRecentSavedListings(input: { brokerId: string; limit?: number }) {
  return getWorkspaceListings(input);
}

export async function getSavedRequirements(input: { brokerId: string; limit?: number }) {
  // Recall surface for intentional assistant saves: client name and
  // requirement details only - client phone numbers are never returned here.
  const { data, error } = await supabase
    .from("client_requirements")
    .select("id, client_id, micro_market, building_name, bhk, price_min, price_max, area_sqft_min, area_sqft_max, notes, created_at, clients(name)")
    .eq("tenant_id", input.brokerId)
    .order("created_at", { ascending: false })
    .limit(clampLimit(input.limit, 20, 100));

  if (error) throw new Error(error.message);
  return (data || []).map((row: any) => {
    const client = Array.isArray(row.clients) ? row.clients[0] : row.clients;
    return {
      lead_id: String(row.id),
      client_id: row.client_id != null ? String(row.client_id) : null,
      name: client?.name || "Unknown lead",
      location_hint: row.micro_market || row.building_name || null,
      bhk: row.bhk || null,
      budget_min: row.price_min ?? null,
      budget_max: row.price_max ?? null,
      area_min_sqft: row.area_sqft_min ?? null,
      area_max_sqft: row.area_sqft_max ?? null,
      raw_text: row.notes || null,
      created_at: row.created_at,
    };
  });
}

export async function getRecentRequirements(input: { brokerId: string; limit?: number }) {
  const { data, error } = await supabase
    .from("client_requirements")
    .select("id, client_id, micro_market, building_name, price_max, notes, created_at, clients(name, phone)")
    .eq("tenant_id", input.brokerId)
    .order("created_at", { ascending: false })
    .limit(clampLimit(input.limit, 20, 100));

  if (error) throw new Error(error.message);
  return (data || []).map((row: any) => {
    const client = Array.isArray(row.clients) ? row.clients[0] : row.clients;
    return {
      lead_id: String(row.id),
      name: client?.name || "Unknown lead",
      phone: client?.phone || null,
      location_hint: row.micro_market || row.building_name || null,
      locality_canonical: row.micro_market || null,
      budget: row.price_max ?? null,
      raw_text: row.notes || null,
      created_at: row.created_at,
    };
  });
}

export async function getStoredThreadMessages(input: {
  brokerId: string;
  remoteJid?: string;
  limit?: number;
}) {
  let query = supabase
    .from("raw_messages")
    .select("sender_jid, group_name, message, sender, timestamp, created_at")
    .eq("tenant_id", input.brokerId)
    .eq("is_group", true)
    .order("timestamp", { ascending: false, nullsFirst: false })
    .limit(clampLimit(input.limit, 40, 200));

  if (input.remoteJid) {
    query = query.or(`sender_jid.eq.${input.remoteJid},group_name.eq.${input.remoteJid}`);
  } else {
    query = query.not("message", "is", null);
  }

  const { data, error } = await query;
  if (error) throw new Error(error.message);
  return (data || []).map((row: any) => ({
    remote_jid: row.sender_jid || row.group_name || "",
    // Stranger-written: sanitised in place, exact original kept beside it.
    text: row.message ? sanitizeUntrustedText(row.message) : null,
    text_original: row.message || null,
    sender: row.sender ? sanitizeUntrustedText(row.sender) : null,
    timestamp: row.timestamp || null,
    created_at: row.created_at || null,
  })) as Array<{
    remote_jid: string;
    text: string | null;
    text_original: string | null;
    sender: string | null;
    timestamp: string | null;
    created_at: string | null;
  }>;
}

export type RawMessageSearchInput = {
  tenantId: string;
  query?: string;
  groupName?: string;
  sender?: string;
  scope?: "groups" | "all";
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
  cursor?: string;
};

export type RawMessageSearchResult = {
  id: number;
  group_name: string;
  sender: string;
  message: string;
  message_type: string;
  timestamp: string;
  source: string;
  is_group: boolean;
  processed: boolean;
  chat_jid?: string | null;
};

/** Sort raw evidence by newest timestamp first; use semantic score only to break time ties. */
export function sortRawMessageResults<T extends { id: number; timestamp: string; similarity?: number }>(items: T[]) {
  return [...items].sort((a, b) => {
    const freshness = Date.parse(b.timestamp) - Date.parse(a.timestamp);
    if (Number.isFinite(freshness) && freshness !== 0) return freshness;
    return (b.similarity ?? -1) - (a.similarity ?? -1) || b.id - a.id;
  });
}

const RAW_MESSAGE_SEARCH_COLUMNS =
  "id, group_name, sender, message, message_type, timestamp, source, is_group, processed, chat_jid:raw_payload->data->key->>remoteJid";

export function normalizeRawMessageSearchInput(input: RawMessageSearchInput) {
  const tenantId = String(input.tenantId || "").trim();
  if (!tenantId) throw new Error("Tenant scope is required for raw message search");

  const limit = Math.min(Math.max(Math.floor(input.limit ?? 25), 1), 100);
  const cursorOffset = input.cursor && /^\d+$/.test(input.cursor) ? Number(input.cursor) : undefined;
  const offset = Math.max(0, Math.floor(input.offset ?? cursorOffset ?? 0));
  const until = input.until ? new Date(input.until) : new Date();
  if (Number.isNaN(until.getTime())) throw new Error("until must be a valid ISO date");

  const since = input.since
    ? new Date(input.since)
    : new Date(until.getTime() - 30 * 24 * 60 * 60 * 1000);
  if (Number.isNaN(since.getTime())) throw new Error("since must be a valid ISO date");
  if (since > until) throw new Error("since must be earlier than until");
  const sinceDay = Date.UTC(since.getUTCFullYear(), since.getUTCMonth(), since.getUTCDate());
  const untilDay = Date.UTC(until.getUTCFullYear(), until.getUTCMonth(), until.getUTCDate());
  if ((untilDay - sinceDay) / (24 * 60 * 60 * 1000) > 90) {
    throw new Error("Raw message search is limited to a 90-day window");
  }

  return {
    tenantId,
    query: String(input.query || "").trim(),
    groupName: String(input.groupName || "").trim(),
    sender: String(input.sender || "").trim(),
    // Direct messages are not ingested and are unavailable to MCP clients.
    scope: "groups" as const,
    since: since.toISOString(),
    until: until.toISOString(),
    limit,
    offset,
  };
}

/** Retrieve original WhatsApp evidence without exposing transport payload blobs. */
export async function searchRawMessages(input: RawMessageSearchInput) {
  const normalized = normalizeRawMessageSearchInput(input);
  const sinceMs = Date.parse(normalized.since);
  const untilMs = Date.parse(normalized.until);
  const windowMs = 7 * 24 * 60 * 60 * 1000;
  const windows: Array<[number, number]> = [];
  for (let end = untilMs; end > sinceMs; end = Math.max(sinceMs, end - windowMs)) {
    windows.push([Math.max(sinceMs, end - windowMs), end]);
  }

  // Keep each PostgREST full-text query bounded. This preserves the public
  // 30-day search contract while avoiding one large tenant scan timing out.
  // Do not fan out every seven-day window at once. A 90-day request can create
  // thirteen concurrent scans against the same raw-message table, which makes
  // an otherwise valid search hit the database statement timeout. Windows are
  // newest-first and we stop as soon as the requested page plus one extra row
  // is available; the remaining window is represented by has_more.
  const fetchLimit = Math.min(normalized.offset + normalized.limit + 1, 101);
  const windowResults: Array<{ rows: RawMessageSearchResult[]; hasMore: boolean }> = [];
  let rowsCollected = 0;
  let stoppedEarly = false;
  for (const [windowSince, windowUntil] of windows) {
    let query = supabase
      .from("raw_messages")
      .select(RAW_MESSAGE_SEARCH_COLUMNS)
      .eq("tenant_id", normalized.tenantId)
      .gte("timestamp", new Date(windowSince).toISOString())
      .lte("timestamp", new Date(windowUntil).toISOString())
      .eq("is_group", true)
      .order("timestamp", { ascending: false, nullsFirst: false })
      .range(0, fetchLimit - 1);

    if (normalized.groupName) query = query.ilike("group_name", `%${normalized.groupName}%`);
    if (normalized.sender) query = query.ilike("sender", `%${normalized.sender}%`);
    if (normalized.query) {
      query = query.textSearch("message", normalized.query, { type: "websearch", config: "english" });
    }

    const { data, error } = await query;
    if (error) throw new Error(error.message);
    const rows = ((data || []) as RawMessageSearchResult[]).map((row) => ({
      ...row,
      chat_jid: row.chat_jid || (row.is_group ? row.group_name : null),
    }));
    const hasMore = rows.length === fetchLimit;
    windowResults.push({ rows, hasMore });
    rowsCollected += rows.length;
    if (rowsCollected >= normalized.offset + normalized.limit + 1) {
      stoppedEarly = true;
      break;
    }
  }

  const byId = new Map<number, RawMessageSearchResult>();
  for (const result of windowResults) {
    for (const row of result.rows) byId.set(row.id, row);
  }
  const rows = sortRawMessageResults([...byId.values()]);
  const items = rows.slice(normalized.offset, normalized.offset + normalized.limit);
  const hasMore = stoppedEarly || windowResults.some((result) => result.hasMore) || rows.length > normalized.offset + normalized.limit;
  return {
    ...normalized,
    items,
    has_more: hasMore,
    next_cursor: hasMore
      ? String(normalized.offset + normalized.limit)
      : null,
  };
}

/** Combine tenant-scoped semantic hits with exact message search. */
export async function searchRawMessagesSemantic(input: RawMessageSearchInput & { minSimilarity?: number }) {
  const normalized = normalizeRawMessageSearchInput(input);
  const semantic = normalized.query
    ? await semanticSearch({
        query: normalized.query,
        entityTypes: ["raw_message"],
        tenantId: normalized.tenantId,
        limit: 100,
        minSimilarity: input.minSimilarity ?? 0.28,
      })
    : [];
  const semanticIds = [...new Set(semantic.map((row) => Number(row.source_id)).filter(Number.isSafeInteger))];
  let semanticRows: RawMessageSearchResult[] = [];

  if (semanticIds.length) {
    let query = supabase
      .from("raw_messages")
      .select(RAW_MESSAGE_SEARCH_COLUMNS)
      .eq("tenant_id", normalized.tenantId)
      .in("id", semanticIds)
      .gte("timestamp", normalized.since)
      .lte("timestamp", normalized.until)
      .range(normalized.offset, normalized.offset + normalized.limit);
    query = query.eq("is_group", true);
    if (normalized.groupName) query = query.ilike("group_name", `%${normalized.groupName}%`);
    if (normalized.sender) query = query.ilike("sender", `%${normalized.sender}%`);
    const { data, error } = await query;
    if (error) throw new Error(error.message);
    semanticRows = ((data || []) as RawMessageSearchResult[]).map((row) => ({
      ...row,
      chat_jid: row.chat_jid || (row.is_group ? row.group_name : null),
    }));
  }

  const semanticById = new Map(semantic.map((row) => [Number(row.source_id), row]));
  const merged = new Map<number, RawMessageSearchResult & { similarity?: number; match_type: string }>();
  for (const row of semanticRows) {
    const similarity = Number(semanticById.get(row.id)?.similarity);
    merged.set(row.id, {
      ...row,
      ...(Number.isFinite(similarity) ? { similarity } : {}),
      match_type: "semantic",
    });
  }

  const keyword = normalized.query ? await searchRawMessages({ ...input, limit: normalized.limit }) : null;
  for (const row of keyword?.items || []) {
    const existing = merged.get(row.id);
    merged.set(row.id, {
      ...row,
      ...(existing?.similarity === undefined ? {} : { similarity: existing.similarity }),
      match_type: existing ? "semantic_and_keyword" : "keyword",
    });
  }

  const items = sortRawMessageResults([...merged.values()]).slice(0, normalized.limit);
  return {
    ...normalized,
    items,
    has_more: Boolean(keyword?.has_more) || merged.size > normalized.limit || semantic.length >= 100,
    next_cursor: keyword?.next_cursor || (merged.size > normalized.limit ? String(normalized.offset + normalized.limit) : null),
    semantic_index_note: "Semantic results include live messages indexed after activation; historical raw messages were not queued for embedding.",
  };
}

export async function getRawMessageById(input: { tenantId: string; rawMessageId: number }) {
  if (!input.tenantId) throw new Error("Tenant scope is required for raw message lookup");
  const { data, error } = await supabase
    .from("raw_messages")
    .select(RAW_MESSAGE_SEARCH_COLUMNS)
    .eq("tenant_id", input.tenantId)
    .eq("id", input.rawMessageId)
    .eq("is_group", true)
    .maybeSingle();
  if (error) throw new Error(error.message);
  return data ? ({ ...(data as RawMessageSearchResult), chat_jid: (data as any).chat_jid || ((data as any).is_group ? (data as any).group_name : null) }) : null;
}

/** Sender phone for the one-tap WhatsApp hand-off. Same tenant and group-only scope as getRawMessageById. */
export async function getRawMessageHandoffSource(input: { tenantId: string; rawMessageId: number }) {
  if (!input.tenantId) throw new Error("Tenant scope is required for raw message lookup");
  const { data, error } = await supabase
    .from("raw_messages")
    .select("id,message,sender_phone")
    .eq("tenant_id", input.tenantId)
    .eq("id", input.rawMessageId)
    .eq("is_group", true)
    .maybeSingle();
  if (error) throw new Error(error.message);
  return data ? { id: Number((data as any).id), message: String((data as any).message || ""), sender_phone: ((data as any).sender_phone as string | null) ?? null } : null;
}

export function normalizeRawMessageContextInput(input: {
  tenantId: string;
  rawMessageId: number;
  before?: number;
  after?: number;
}) {
  const tenantId = String(input.tenantId || "").trim();
  if (!tenantId) throw new Error("Tenant scope is required for raw message context");
  const rawMessageId = Math.floor(Number(input.rawMessageId));
  if (!Number.isSafeInteger(rawMessageId) || rawMessageId < 1) {
    throw new Error("A valid raw WhatsApp message id is required");
  }
  const boundedCount = (value: number | undefined) => Math.min(Math.max(Math.floor(value ?? 10), 0), 50);
  return { tenantId, rawMessageId, before: boundedCount(input.before), after: boundedCount(input.after) };
}

export type RawMessageContextItem = Omit<RawMessageSearchResult, "processed"> & {
  chat_jid: string | null;
  is_anchor: boolean;
};

/** Fetch a small source-chat window around one tenant-owned raw message. */
export async function getRawMessageContext(input: {
  tenantId: string;
  rawMessageId: number;
  before?: number;
  after?: number;
}) {
  const normalized = normalizeRawMessageContextInput(input);
  const { data, error } = await supabase.rpc("get_raw_message_context", {
    p_tenant_id: normalized.tenantId,
    p_raw_message_id: normalized.rawMessageId,
    p_before: normalized.before,
    p_after: normalized.after,
  });
  if (error) throw new Error(error.message);
  return { ...normalized, items: (data || []).filter((row: RawMessageContextItem) => row.is_group) as RawMessageContextItem[] };
}

export async function getMarketSummary(input: {
  tenantId?: string;
  locality?: string;
  city?: string;
  property_type?: "sale" | "rent" | "lease" | "all";
  bhk?: number;
  days?: number;
  limit?: number;
}) {
  const days = Math.min(Math.max(input.days ?? 30, 1), 180);
  const since = new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();
  const limit = clampLimit(input.limit, 200, 500);
  // Market summaries are listing-side analytics. Read the four narrow typed
  // tables directly instead of planning the wide listings_unified view.
  const listingRows = await fetchListingTableRows(limit, since, {
    tenantId: input.tenantId,
    locality: input.locality,
    city: input.city,
    bhk: input.bhk,
    propertyType: input.property_type,
  });
  let rows = normalizePublicListings(filterPublicListingRows(listingRows, input));
  // Typed projections can lag a captured WhatsApp message. Keep summaries
  // source-grounded by using the same conservative raw-message parser as
  // listing search when the normalized layer has no usable rows.
  if (!rows.length) {
    rows = normalizePublicListings(await searchSourceBackedListings({
      tenantId: input.tenantId!,
      locality: input.locality,
      transaction_type: input.property_type,
      bhk: input.bhk,
      since,
      scope: "groups",
      limit: Math.min(limit, 1000),
      sort: "recency",
    }));
  }

  // Separate sale/lease prices from rent prices. Blending them into one
  // average is meaningless (crores vs thousands-per-month), so compute them
  // independently. `row.price` is in absolute rupees (see normalizeParsedPrice).
  const SALE_MIN = 100_000;            // 1 lakh
  const SALE_MAX = 500_000_000;       // 500 crore
  const RENT_MIN = 5_000;             // 5k / month
  const RENT_MAX = 50_000_000;       // 50 lakh / month

  const salePrices: number[] = [];
  const rentPrices: number[] = [];
  for (const row of rows) {
    if (typeof row.price !== "number" || !Number.isFinite(row.price) || row.price <= 0) continue;
    const dealType = inferPublicDealType(row);
    if (dealType === "rent") {
      if (row.price >= RENT_MIN && row.price <= RENT_MAX) rentPrices.push(row.price);
    } else if (dealType === "sale") {
      if (row.price >= SALE_MIN && row.price <= SALE_MAX) salePrices.push(row.price);
    }
  }

  const ppsf = rows
    .map((row) => row.price != null && row.size_sqft ? row.price / row.size_sqft : null)
    .filter((value): value is number => value != null && Number.isFinite(value));
  const localityCounts = new Map<string, number>();
  for (const row of rows) {
    const locality = String(row.sub_area || row.area || row.location || "").trim();
    if (!locality) continue;
    localityCounts.set(locality, (localityCounts.get(locality) || 0) + 1);
  }

  const avgSaleRupees = salePrices.length
    ? salePrices.reduce((sum, value) => sum + value, 0) / salePrices.length
    : null;
  const avgRentRupees = rentPrices.length
    ? rentPrices.reduce((sum, value) => sum + value, 0) / rentPrices.length
    : null;

  return {
    days,
    listing_count: rows.length,
    // avg_price_cr holds the average SALE price in absolute rupees
    // (consumers format it via formatCurrencyCr, which converts to Cr/Lakh).
    avg_price_cr: avgSaleRupees != null ? Number(avgSaleRupees.toFixed(2)) : null,
    median_price_cr: salePrices.length ? median(salePrices) : null,
    avg_rent_per_month: avgRentRupees != null ? Math.round(avgRentRupees) : null,
    avg_price_per_sqft: ppsf.length ? Math.round(ppsf.reduce((sum, value) => sum + value, 0) / ppsf.length) : null,
    freshest_message_at: rows[0]?.message_timestamp || rows[0]?.created_at || null,
    top_localities: [...localityCounts.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 5)
      .map(([locality, count]) => ({ locality, count })),
    sample: rows.slice(0, 5),
  };
}

export async function estimatePrice(input: {
  tenantId?: string;
  locality?: string;
  building_name?: string;
  bhk?: number;
  area_sqft?: number;
  property_type?: "sale" | "rent" | "lease" | "all";
}) {
  const market = await getMarketSummary({
    tenantId: input.tenantId,
    locality: input.locality,
    property_type: input.property_type || "sale",
    bhk: input.bhk,
    days: 90,
    limit: 250,
  });
  const publicPpsf = market.avg_price_per_sqft;
  const referencePpsf = publicPpsf || null;
  const estimatedPriceCr = referencePpsf && input.area_sqft
    ? Math.round(referencePpsf * input.area_sqft)
    : market.median_price_cr;

  return {
    estimated_price_cr: estimatedPriceCr,
    reference_price_per_sqft: referencePpsf,
    public_market: market,
    summary: referencePpsf
      ? input.area_sqft
        ? `Estimated value: ${formatCurrencyCr(estimatedPriceCr)} using ${formatPerSqft(referencePpsf)} and ${Math.round(input.area_sqft).toLocaleString("en-IN")} sqft.`
        : `Reference market rate: ${formatPerSqft(referencePpsf)}. Add area_sqft for a tighter estimate.`
      : "Not enough comparable data to estimate a price yet.",
  };
}

export async function buildPricingNegotiationBrief(input: {
  tenantId?: string;
  locality?: string;
  building_name?: string;
  bhk?: number;
  area_sqft?: number;
  asking_price_cr?: number;
  property_type?: "sale" | "rent" | "lease" | "all";
}) {
  const estimate = await estimatePrice({
    tenantId: input.tenantId,
    locality: input.locality,
    building_name: input.building_name,
    bhk: input.bhk,
    area_sqft: input.area_sqft,
    property_type: input.property_type || "sale",
  });

  const askingPriceCr = input.asking_price_cr ?? null;
  const askingPriceRupees = askingPriceCr != null ? askingPriceCr * 10_000_000 : null;
  const estimatedPriceRupees = estimate.estimated_price_cr ?? null;
  const referencePpsf = estimate.reference_price_per_sqft ?? null;
  const publicRate = estimate.public_market?.avg_price_per_sqft ?? null;

  let pricePosition: "above_market" | "at_market" | "below_market" | "unknown" = "unknown";
  let deltaCr: number | null = null;
  if (askingPriceRupees != null && estimatedPriceRupees != null) {
    deltaCr = Number(((askingPriceRupees - estimatedPriceRupees) / 10_000_000).toFixed(2));
    const ratio = estimatedPriceRupees > 0 ? askingPriceRupees / estimatedPriceRupees : null;
    if (ratio != null) {
      if (ratio >= 1.08) pricePosition = "above_market";
      else if (ratio <= 0.94) pricePosition = "below_market";
      else pricePosition = "at_market";
    }
  }

  const negotiationStance = (() => {
    if (pricePosition === "above_market") {
      return "Push back with comparables and anchor the conversation around realistic clearing price rather than the first ask.";
    }
    if (pricePosition === "below_market") {
      return "Move fast. This looks competitive relative to current comps, so confirm condition, availability, and seller seriousness before others do.";
    }
    if (pricePosition === "at_market") {
      return "Negotiate on terms, urgency, furnishing, and payment certainty rather than forcing a large price cut.";
    }
    return "Use current PropAI market comparables to test the ask before taking a hard negotiation stance.";
  })();

  const leveragePoints = [
    publicRate != null ? `Public comparable rate around ${formatPerSqft(publicRate)}` : null,
    askingPriceRupees != null && estimatedPriceRupees != null
      ? `Ask is ${deltaCr && deltaCr > 0 ? `${formatCurrencyCr(deltaCr * 10_000_000)} above` : deltaCr && deltaCr < 0 ? `${formatCurrencyCr(Math.abs(deltaCr) * 10_000_000)} below` : "roughly at"} the estimated market value`
      : null,
  ].filter(Boolean) as string[];

  const risks = [
    askingPriceCr == null ? "Asking price not provided, so the brief is based on market reference only." : null,
    referencePpsf == null ? "Comparable market rate is thin, so pricing confidence is lower than normal." : null,
    input.area_sqft == null ? "Area not provided, so valuation falls back to broader market comps." : null,
  ].filter(Boolean) as string[];

  const summaryParts = [
    estimatedPriceRupees != null ? `Estimated value: ${formatCurrencyCr(estimatedPriceRupees)}.` : "Estimated value unavailable.",
    askingPriceRupees != null ? `Current ask: ${formatCurrencyCr(askingPriceRupees)}.` : "Current ask not provided.",
    pricePosition === "above_market"
      ? "This ask looks above market."
      : pricePosition === "below_market"
        ? "This ask looks competitive to slightly below market."
        : pricePosition === "at_market"
          ? "This ask looks close to market."
          : "Market position is still uncertain.",
  ];

  return {
    asking_price_cr: askingPriceCr,
    estimated_price_cr: estimatedPriceRupees,
    price_position: pricePosition,
    delta_cr: deltaCr,
    reference_price_per_sqft: referencePpsf,
    public_market: estimate.public_market,
    leverage_points: leveragePoints,
    risks,
    negotiation_stance: negotiationStance,
    summary: summaryParts.join(" "),
  };
}

export async function getStaleLeadReactivation(input: {
  brokerId: string;
  days_stale?: number;
  limit?: number;
}) {
  const staleDays = Math.min(Math.max(input.days_stale ?? 21, 7), 180);
  const cutoffIso = new Date(Date.now() - staleDays * 24 * 60 * 60 * 1000).toISOString();

  const [leadResult, followUpResult] = await Promise.all([
    supabase
      .from("client_requirements")
      .select("id, client_id, micro_market, building_name, price_max, notes, created_at, updated_at, clients(name, phone)")
      .eq("tenant_id", input.brokerId)
      .lt("updated_at", cutoffIso)
      .order("updated_at", { ascending: true, nullsFirst: false })
      .limit(100),
    supabase
      .from("follow_ups")
      .select("client_id, title, broker_phone, due_date, due_time, status, notes")
      .eq("tenant_id", input.brokerId)
      .order("due_date", { ascending: false })
      .limit(200),
  ]);

  if (leadResult.error) throw new Error(leadResult.error.message);
  if (followUpResult.error) throw new Error(followUpResult.error.message);

  const followUps = followUpResult.data || [];
  const followUpByClientId = new Map<number, typeof followUps[number]>();
  const followUpByPhone = new Map<string, typeof followUps[number]>();

  for (const item of followUps) {
    if (item.client_id) followUpByClientId.set(Number(item.client_id), item);
    if (item.broker_phone) followUpByPhone.set(item.broker_phone, item);
  }

  const items = (leadResult.data || [])
    .map((lead: any) => {
      const client = Array.isArray(lead.clients) ? lead.clients[0] : lead.clients;
      const phone = client?.phone || null;
      const followUp = (lead.client_id && followUpByClientId.get(Number(lead.client_id)))
        || (phone && followUpByPhone.get(phone))
        || null;
      const lastTouchedAt = lead.updated_at || lead.created_at;
      const staleForDays = lastTouchedAt
        ? Math.max(1, Math.floor((Date.now() - new Date(lastTouchedAt).getTime()) / (24 * 60 * 60 * 1000)))
        : staleDays;

      let score = staleForDays;

      score += 8;
      if (!followUp || followUp.status !== "pending") score += 6;

      const why = [
        `${staleForDays} days stale`,
        "buyer-side requirement",
        !followUp || followUp.status !== "pending" ? "no active follow-up" : "follow-up exists",
      ].filter(Boolean) as string[];

      const location = lead.micro_market || lead.building_name || null;
      const budgetText = lead.price_max != null ? formatCurrencyCr(lead.price_max) : null;
      const rawText = String(lead.notes || "").trim();
      const name = client?.name || "there";
      const opener = `Hi ${name}, circling back on your ${location || "property"} requirement. Still active, or has the brief changed?`;

      return {
        lead_id: String(lead.id),
        name: client?.name || "Unknown lead",
        phone,
        record_type: "buyer_requirement",
        location,
        budget: budgetText,
        stale_for_days: staleForDays,
        score,
        why,
        recommended_channel: phone ? "whatsapp_or_call" : "manual_review",
        reactivation_opener: opener,
        next_action: phone
          ? "Send the opener, then confirm current need, timing, and whether pricing has moved."
          : "Find the latest contact path before attempting reactivation.",
        raw_text: rawText || null,
      };
    })
    .sort((a, b) => b.score - a.score)
    .slice(0, clampLimit(input.limit, 10, 25));

  return {
    days_stale: staleDays,
    total_candidates: (leadResult.data || []).length,
    items,
  };
}

export async function qualifyLead(input: {
  brokerId: string;
  lead_id?: string;
  name?: string;
  phone?: string;
  raw_text: string;
  budget?: string | number;
  location_pref?: string;
  timeline?: string;
  possession?: string;
}) {
  const phone = normalizePhone(input.phone);
  const budgetCr = parseBudgetToCr(input.budget);
  const urgency = inferUrgency([input.raw_text, input.timeline, input.possession].filter(Boolean).join(" "));
  const priorityBucket = inferPriorityBucket(urgency);
  const priorityScore = scoreFromUrgency(urgency);

  let existingLeadId = input.lead_id || null;
  if (!existingLeadId && phone) {
    const { data } = await supabase
      .from("clients")
      .select("id")
      .eq("tenant_id", input.brokerId)
      .eq("phone", phone)
      .order("updated_at", { ascending: false })
      .limit(1)
      .maybeSingle();
    existingLeadId = data?.id ? String(data.id) : null;
  }

  const payload = {
    qualification: {
      budget: budgetCr,
      location_pref: input.location_pref || null,
      timeline: input.timeline || null,
      possession: input.possession || null,
      qualified_at: new Date().toISOString(),
      qualified_via: "mcp",
    },
  };

  const lead = await upsertLeadRecord({
    brokerId: input.brokerId,
    name: input.name || "Qualified lead",
    phone,
    recordType: "buyer_requirement",
    rawText: input.raw_text,
    source: "mcp",
    budget: budgetCr,
    locationHint: input.location_pref || null,
    locality: input.location_pref || null,
    urgency,
    priorityBucket,
    priorityScore,
    payload: existingLeadId ? { ...payload, lead_id: existingLeadId } : payload,
  });

  return {
    lead_id: existingLeadId || lead.lead_id,
    qualification: payload.qualification,
    urgency,
    priority_bucket: priorityBucket,
    priority_score: priorityScore,
  };
}

export async function summarizeThread(input: {
  brokerId: string;
  remote_jid: string;
  limit?: number;
}) {
  const rows = (await getStoredThreadMessages({
    brokerId: input.brokerId,
    remoteJid: input.remote_jid,
    limit: input.limit,
  })).filter((row) => String(row.text || "").trim());
  const ordered = [...rows].reverse();
  const inboundCount = rows.filter((row) => !String(row.sender || "").toLowerCase().includes("ai")).length;
  const outboundCount = rows.length - inboundCount;
  const latest = rows[0] || null;

  return {
    remote_jid: input.remote_jid,
    message_count: rows.length,
    inbound_count: inboundCount,
    outbound_count: outboundCount,
    last_message_at: latest?.timestamp || latest?.created_at || null,
    participants: [...new Set(rows.map((row) => String(row.sender || "").trim()).filter(Boolean))],
    key_points: ordered.slice(-5).map((row) => ({
      sender: row.sender,
      text: String(row.text || "").slice(0, 240),
      timestamp: row.timestamp || row.created_at,
    })),
  };
}

export function buildBroadcastDraft(input: {
  title?: string;
  location?: string;
  bhk?: string;
  price?: string;
  area_sqft?: number;
  furnishing?: string;
  contact_name?: string;
  contact_number?: string;
  notes?: string;
  call_to_action?: string;
}) {
  const lines = [
    input.title || "Fresh listing",
    [input.bhk, input.location].filter(Boolean).join(" in "),
    input.price ? `Price: ${input.price}` : null,
    input.area_sqft ? `Area: ${Math.round(input.area_sqft).toLocaleString("en-IN")} sqft` : null,
    input.furnishing ? `Furnishing: ${input.furnishing}` : null,
    input.notes || null,
    input.contact_name || input.contact_number
      ? `Contact: ${[input.contact_name, normalizePhone(input.contact_number)].filter(Boolean).join(" ")}`
      : null,
    input.call_to_action || "DM for inspection, photos, and deal details.",
  ].filter(Boolean);

  return lines.join("\n");
}

export type ListingAdPackInput = {
  title?: string;
  building_name?: string;
  location?: string;
  bhk?: string;
  transaction_type?: "sale" | "rent" | "lease";
  price?: string;
  area_sqft?: number;
  furnishing?: string;
  property_type?: string;
  amenities?: string;
  contact_name?: string;
  contact_number?: string;
  notes?: string;
  call_to_action?: string;
};

function adContact(input: ListingAdPackInput) {
  return [input.contact_name, normalizePhone(input.contact_number)].filter(Boolean).join(" ");
}

export function buildListingAdPack(input: ListingAdPackInput) {
  const title = input.title || input.building_name || "Property available";
  const facts = [
    input.bhk,
    input.transaction_type ? `for ${input.transaction_type}` : null,
    input.location ? `in ${input.location}` : null,
    input.price ? `at ${input.price}` : null,
    input.area_sqft ? `${Math.round(input.area_sqft).toLocaleString("en-IN")} sqft` : null,
    input.furnishing,
    input.amenities,
  ].filter(Boolean).join(" · ");
  const contact = adContact(input);
  const cta = input.call_to_action || "DM or call for photos, details, and a viewing.";
  const notes = [input.notes, input.amenities].filter(Boolean).join(" · ");
  const missing_fields = [
    !input.location && "locality",
    !input.price && "asking price/rent",
    !input.contact_number && "contact number",
    !input.area_sqft && "area",
    !input.bhk && input.property_type !== "commercial" && "configuration",
  ].filter(Boolean) as string[];

  return {
    status: "draft_only",
    sent: false,
    title,
    short_headline: `${input.bhk ? `${input.bhk} ` : ""}${title}${input.location ? ` · ${input.location}` : ""}`,
    missing_fields,
    whatsapp: [`🏠 ${title}`, facts, notes || null, contact ? `Contact: ${contact}` : null, cta].filter(Boolean).join("\n"),
    instagram: [title, facts, notes || null, contact ? `📞 ${contact}` : null, cta, "#MumbaiRealEstate #Property"].filter(Boolean).join("\n\n"),
    portal: [`${title}${input.location ? `, ${input.location}` : ""}`, facts, notes || null, contact ? `Contact: ${contact}` : null].filter(Boolean).join("\n"),
    factual_inputs: input,
    disclaimer: "Draft generated from supplied listing facts. Review availability, price, permissions, and contact details before publishing. PropAI did not send or publish this ad.",
  };
}

const VALID_BUILDING_CHARS = /[^a-z0-9\s.-]/g;

function normalizeBuildingName(raw: string): string {
  return raw.trim().toLowerCase().replace(VALID_BUILDING_CHARS, "").replace(/\s+/g, " ").trim();
}

const BUILDING_NEGATIVES = new Set(["-", "--", "na", "n/a", "none", "nil", "unknown", "ask", "tbd"]);

function isValidBuildingName(raw: string | null | undefined): boolean {
  if (!raw) return false;
  const v = normalizeBuildingName(raw);
  return v.length > 1 && !BUILDING_NEGATIVES.has(v);
}

function normalizeLocality(raw: string | null | undefined): string {
  return String(raw || "").trim().toLowerCase().replace(/\s+/g, " ").trim();
}

export type BuildingIntelResponse = {
  building_name: string;
  matched_localities: string[];
  price_benchmarks: {
    sale: PriceBenchmark | null;
    rent: PriceBenchmark | null;
  };
  locality_supply: LocalitySupplyRow[];
  configuration_map: ConfigMapRow[];
  sample_days: number;
};

export type PriceBenchmark = {
  avg_price_per_sqft: number | null;
  min_price_per_sqft: number | null;
  max_price_per_sqft: number | null;
  listing_count: number;
  samples: { price: number; area_sqft: number; per_sqft: number }[];
};

export type LocalitySupplyRow = {
  locality: string;
  listings: number;
  requirements: number;
  ratio: string;
};

export type ConfigMapRow = {
  configuration: string;
  count: number;
  percentage_of_locality: number;
};

const STREAM_INTEL_COLUMNS = "source_message_id, building_name, locality, city, price_numeric, area_sqft, type, configuration, furnishing, record_type, created_at";

function computePriceBenchmark(rows: Array<{ price_numeric: number | null; area_sqft: number | null }>): PriceBenchmark {
  const withSqft = rows.filter((r) => r.price_numeric != null && r.area_sqft != null && r.area_sqft > 0) as Array<{
    price_numeric: number;
    area_sqft: number;
  }>;

  if (withSqft.length === 0) {
    return { avg_price_per_sqft: null, min_price_per_sqft: null, max_price_per_sqft: null, listing_count: 0, samples: [] };
  }

  const perSqftValues = withSqft.map((r) => ({ price: r.price_numeric, area_sqft: r.area_sqft, per_sqft: r.price_numeric / r.area_sqft }));
  const values = perSqftValues.map((r) => r.per_sqft).sort((a, b) => a - b);

  return {
    avg_price_per_sqft: Math.round(values.reduce((a, b) => a + b, 0) / values.length),
    min_price_per_sqft: Math.round(values[0]),
    max_price_per_sqft: Math.round(values[values.length - 1]),
    listing_count: values.length,
    samples: perSqftValues.slice(0, 5).map((r) => ({
      price: r.price,
      area_sqft: r.area_sqft,
      per_sqft: Math.round(r.per_sqft),
    })),
  };
}

export async function getBuildingIntel(input: {
  tenantId?: string;
  building_name: string;
  locality?: string;
  days_back?: number;
}): Promise<BuildingIntelResponse> {
  const normalizedBuilding = normalizeBuildingName(input.building_name);
  const buildingTokens = normalizedBuilding.split(/\s+/).filter(Boolean);
  const daysBack = Math.min(Math.max(input.days_back ?? 90, 7), 365);
  const since = new Date(Date.now() - daysBack * 86400000).toISOString();

  const parsedRows = await fetchParsedMarketRows(500, since, {
    tenantId: input.tenantId,
    buildingName: input.building_name,
    locality: input.locality,
  });

  const allRows = normalizePublicListings(parsedRows)
    .map((row) => ({
      source_message_id: row.source_message_id,
      building_name: row.title || input.building_name,
      locality: row.location || row.sub_area || row.area,
      city: "Mumbai",
      price_numeric: row.price,
      area_sqft: row.size_sqft,
      type: row.property_type === "rent" ? "Rent" : "Sale",
      configuration: row.bhk != null ? `${row.bhk} BHK` : null,
      furnishing: row.furnishing,
      record_type: row.listing_type === "requirement" ? "requirement" : "listing",
      created_at: row.created_at || row.message_timestamp,
    }));

  if (allRows.length === 0) {
    return {
      building_name: input.building_name,
      matched_localities: [],
      price_benchmarks: { sale: null, rent: null },
      locality_supply: [],
      configuration_map: [],
      sample_days: daysBack,
    };
  }

  const matchedLocalities = [...new Set(allRows.map((r) => normalizeLocality(r.locality)).filter(Boolean))];

  const listings = allRows.filter((r) => r.record_type === "listing");
  const requirements = allRows.filter((r) => r.record_type === "requirement");

  const saleListings = listings.filter((r) => r.type === "Sale");
  const rentListings = listings.filter((r) => ["Rent", "Lease", "Pre-leased"].includes(r.type));

  const saleBenchmark = computePriceBenchmark(saleListings);
  const rentBenchmark = computePriceBenchmark(rentListings);

  const localityMap = new Map<string, { listings: Set<string>; requirements: Set<string>; types: Record<string, Set<string>> }>();

  for (const row of allRows) {
    const loc = normalizeLocality(row.locality);
    if (!loc) continue;
    if (!localityMap.has(loc)) {
      localityMap.set(loc, { listings: new Set(), requirements: new Set(), types: {} });
    }
    const entry = localityMap.get(loc)!;

    if (row.record_type === "listing") {
      entry.listings.add(row.source_message_id);
      const t = row.type || "unknown";
      if (!entry.types[t]) entry.types[t] = new Set();
      entry.types[t].add(row.source_message_id);
    } else if (row.record_type === "requirement") {
      entry.requirements.add(row.source_message_id);
    }
  }

  const localitySupply: LocalitySupplyRow[] = [];
  for (const [loc, data] of localityMap) {
    const listingCount = data.listings.size;
    const reqCount = data.requirements.size;
    const ratio =
      reqCount === 0
        ? "seller's market"
        : listingCount / reqCount >= 3
          ? "seller's market"
          : listingCount / reqCount >= 1
            ? "balanced"
            : "buyer's market";
    localitySupply.push({ locality: loc, listings: listingCount, requirements: reqCount, ratio });
  }
  localitySupply.sort((a, b) => b.listings - a.listings);

  const configMap = new Map<string, Set<string>>();
  let localityTotalConfigs = 0;

  for (const row of listings) {
    const cfg = String(row.configuration || "").trim().toUpperCase();
    if (!cfg || /^n\/?a$/i.test(cfg) || cfg === "-") continue;
    if (!configMap.has(cfg)) configMap.set(cfg, new Set());
    configMap.get(cfg)!.add(row.source_message_id);
  }

  localityTotalConfigs = [...configMap.values()].reduce((sum, s) => sum + s.size, 0);

  const configurationMap: ConfigMapRow[] = [];
  for (const [cfg, ids] of configMap) {
    configurationMap.push({
      configuration: cfg,
      count: ids.size,
      percentage_of_locality: localityTotalConfigs > 0 ? Math.round((ids.size / localityTotalConfigs) * 100) : 0,
    });
  }
  configurationMap.sort((a, b) => b.count - a.count);

  return {
    building_name: input.building_name,
    matched_localities: matchedLocalities,
    price_benchmarks: { sale: saleBenchmark, rent: rentBenchmark },
    locality_supply: localitySupply,
    configuration_map: configurationMap,
    sample_days: daysBack,
  };
}

export async function fetchListingById(listingId: string, tenantId?: string) {
  if (!tenantId) throw new Error("Tenant scope is required for listing lookup");
  const parts = sourceIdParts(listingId);
  let query = supabase
    .from("parsed_output_unified")
    .select(PARSED_MARKET_COLUMNS);

  if (parts.rawId != null) {
    query = query.eq("raw_message_id", parts.rawId);
    if (parts.index != null) query = query.eq("listing_index", parts.index);
  } else {
    query = query.eq("id", listingId);
  }
  query = query.eq("tenant_id", tenantId);

  const { data, error } = await query.limit(1).maybeSingle();
  if (error) throw new Error(error.message);
  if (!data) return null;

  const normalized = normalizePublicListings([mapParsedRowToPublicListing(data as Record<string, unknown>)]);
  return normalized.length ? normalized[0] : null;
}

export async function findBrokers(input: {
  tenantId?: string;
  city?: string;
  locality?: string;
  specialization?: string;
  limit?: number;
}) {
  if (!input.tenantId) throw new Error("Tenant scope is required for broker search");
  const limit = clampLimit(input.limit, 20, 100);
  if (input.locality || input.city) {
    const term = String(input.locality || input.city || "").trim().replace(/[%,()]/g, " ");
    const localityRows = await Promise.all(DIRECT_LISTING_SPECS.map(async (spec) => {
      const { data, error } = await supabase
        .from(spec.table)
        .select("broker_id,broker_name,broker_phone,micro_market,locality_raw,locality_resolved")
        .or(`micro_market.ilike.%${term}%,locality_raw.ilike.%${term}%,locality_resolved.ilike.%${term}%`)
        .eq("tenant_id", input.tenantId)
        .limit(250);
      if (error) throw new Error(`${spec.table}: ${error.message}`);
      return data || [];
    }));
    const byBroker = new Map<string, { id: string; name: string | null; phone: string | null; locations: Set<string>; count: number }>();
    for (const row of localityRows.flat() as Array<Record<string, unknown>>) {
      const name = String(row.broker_name || "").trim();
      const phone = String(row.broker_phone || "").trim();
      if (!name && !phone) continue;
      const key = phone.replace(/\D/g, "").slice(-10) || name.toLowerCase();
      const current = byBroker.get(key) || { id: String(row.broker_id || key), name: null, phone: null, locations: new Set<string>(), count: 0 };
      if (name && !/^\+?[\d ()-]{8,}$/.test(name) && !/^(unknown|broker|agent)$/i.test(name)) current.name = name;
      if (phone) current.phone = phone;
      const locality = String(row.micro_market || row.locality_resolved || row.locality_raw || "").trim();
      if (locality) current.locations.add(locality);
      current.count += 1;
      byBroker.set(key, current);
    }
    return [...byBroker.values()]
      .filter((broker) => broker.name || broker.phone)
      .sort((a, b) => b.count - a.count)
      .slice(0, limit)
      .map((broker) => ({
        id: broker.id,
        broker_id: broker.id,
        full_name: broker.name || "Broker contact",
        broker_name: broker.name || "Broker contact",
        phone: broker.phone,
        city: input.city || "Mumbai",
        locations: [...broker.locations],
        agency_name: "",
        app_role: "broker",
        observation_count: broker.count,
        listing_count: broker.count,
      }));
  }
  let query = supabase
    .from("brokers")
    .select("id, canonical_name, primary_phone, observation_count, listing_count, requirement_count, rental_count, commercial_count, group_count, last_seen_at, broker_phones(phone)");

  const orConditions: string[] = [];
  if (input.locality) {
    orConditions.push(`canonical_name.ilike.%${input.locality}%`);
  }
  if (input.city) {
    orConditions.push(`canonical_name.ilike.%${input.city}%`);
  }
  if (orConditions.length) {
    query = query.or(orConditions.join(","));
  }

  const { data, error } = await query
    .eq("tenant_id", input.tenantId)
    .eq("is_hidden", false)
    .order("last_seen_at", { ascending: false, nullsFirst: false })
    .limit(limit);
  if (error) throw new Error(error.message);

  return (data || []).map((broker: any) => {
    const phones = Array.isArray(broker.broker_phones) ? broker.broker_phones : [];
    const primaryPhone = broker.primary_phone || phones[0]?.phone || null;
    return {
      id: String(broker.id),
      broker_id: String(broker.id),
      full_name: broker.canonical_name || "Unknown broker",
      broker_name: broker.canonical_name || "Unknown broker",
      phone: primaryPhone,
      city: input.city || "Mumbai",
      locations: input.locality ? [input.locality] : [],
agency_name: "",
       app_role: "broker",
       observation_count: broker.observation_count,
       listing_count: broker.listing_count,
       requirement_count: broker.requirement_count,
       last_seen_at: broker.last_seen_at,
    };
  });
}
