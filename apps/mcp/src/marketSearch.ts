import { findBrokers as findBrokersData, searchPublicListings, getMarketSummary, getBuildingIntel } from "./data.ts";
import { formatCurrencyCr, formatSqft, formatPerSqft, formatDate } from "./format.ts";
import type { PublicListing } from "./types.js";
import { semanticSearch, type SemanticResult } from "./embedding.ts";

type Intent =
  | "listing_search"
  | "requirement_search"
  | "broker_search"
  | "market_insights"
  | "fresh_stream"
  | "building_intel"
  | "general";

type ExtractedParams = {
  locality?: string;
  city?: string;
  bhk?: number;
  propertyType?: "sale" | "rent" | "lease" | "all";
  minPriceCr?: number;
  maxPriceCr?: number;
  buildingName?: string;
  keyword?: string;
  days?: number;
  limit?: number;
};

type MarketSearchResult = {
  intent: Intent;
  query: string;
  params: ExtractedParams;
  explanation: string;
  results: unknown[];
  totalResults: number;
  suggestedFollowUps: string[];
  search_scope?: {
    returned: number;
    requested_limit: number;
    exhaustive: false;
    note: string;
  };
};

const LOCALITY_PATTERN = /(?:in|at|near|around)\s+([A-Za-z][A-Za-z\s]*?)(?=\s+(?:between|from|under|below|upto|up\s+to|above|over|within|for\s+(?:sale|rent|lease)|(?:sale|rent|lease)\b)|\s*(?:,|\||$|\d|bhd|bhk))/i;
const CITY_PATTERN = /\b(mumbai|pune|thane|navi\s*mumbai|delhi|bangalore|hyderabad|chennai|kolkata|ahmedabad|surat|jaipur|lucknow|noida|gurgaon|goa)\b/i;
const BHK_PATTERN = /(\d+(?:\.\d+)?)\s*(bhd|bhk|rk|bed(?:room)?s?)\b/i;
const BETWEEN_PRICE_PATTERN = /\bbetween\s*(?:₹?\s*)?(\d+(?:\.\d+)?)\s*(cr|crore|crores|lakh|lakhs|lac|lacs|k|thousand)?\s*(?:to|-|–)\s*(?:₹?\s*)?(\d+(?:\.\d+)?)\s*(cr|crore|crores|lakh|lakhs|lac|lacs|k|thousand)?/i;
const PRICE_RANGE_PATTERN = /(?:under|below|upto|less\s*than|within|max)\s*(?:₹?\s*)?(\d+(?:\.\d+)?)\s*(cr|crore|crores|lakh|lakhs|k|thousand)?|(?:above|over|more\s*than|min|from)\s*(?:₹?\s*)?(\d+(?:\.\d+)?)\s*(cr|crore|crores|lakh|lakhs|k|thousand)?|(?:₹?\s*)?(\d+(?:\.\d+)?)\s*(cr|crore|crores|lakh|lakhs|k|thousand)?\s*(?:to|-|–)\s*(?:₹?\s*)?(\d+(?:\.\d+)?)\s*(cr|crore|crores|lakh|lakhs|k|thousand)?/gi;
const DEAL_TYPE_PATTERN = /\b(for\s*)?(sale|rent|lease|rental|outright|purchase)\b/i;
const REQUIREMENT_PATTERN = /\b(looking\s*for|want\s*to\s*buy|need|requirement|buyer\s*(looking|wants)|tenant\s*(looking|wants)|searching\s*for|in\s*need\s*of)\b/i;
const BROKER_PATTERN = /\b(broker|agent|dealer|who\s*deals|specializes?|expert)\b/i;
const MARKET_PATTERN = /\b(market|trend|rate|price\s*tren|demand|supply|comparison|vs|average|cheapest|costly|hot|best)\b/i;
const FRESH_PATTERN = /\b(new|fresh|latest|recent|today|this\s*week|just\s*posted)\b/i;
const BUILDING_PATTERN = /\b(in|at|for)\s+([A-Z][A-Za-z\s]+?)\s+(?:building|tower|complex|heights|park|residency|chambers)\b/i;

const CITIES = new Set(["mumbai", "pune", "thane", "navi mumbai", "delhi", "bangalore", "hyderabad", "chennai", "kolkata", "ahmedabad", "surat", "jaipur", "lucknow", "noida", "gurgaon", "goa"]);

function normalizedText(value: unknown) {
  return String(value || "").toLowerCase().replace(/\s+/g, " ").trim();
}

function toCr(amount: number, unit?: string): number {
  const u = (unit || "cr").toLowerCase();
  if (["cr", "crore", "crores"].includes(u)) return amount;
  if (["lakh", "lakhs", "lac", "lacs"].includes(u)) return amount / 100;
  if (["k", "thousand"].includes(u)) return amount / 10000;
  return amount;
}

export function classifyMarketIntent(query: string): Intent {
  const lower = query.toLowerCase();

  if (BUILDING_PATTERN.test(query) || lower.includes("building")) {
    return "building_intel";
  }

  if (BROKER_PATTERN.test(lower)) {
    return "broker_search";
  }

  if (MARKET_PATTERN.test(lower) && !DEAL_TYPE_PATTERN.test(lower)) {
    return "market_insights";
  }

  if (FRESH_PATTERN.test(lower)) {
    return "fresh_stream";
  }

  if (REQUIREMENT_PATTERN.test(lower)) {
    return "requirement_search";
  }

  if (DEAL_TYPE_PATTERN.test(lower)) {
    return "listing_search";
  }

  const listingKeywords = /\b(flat|apartment|property|house|villa|office|shop|space|plot|land|studio|penthouse)\b/i;
  if (listingKeywords.test(lower)) {
    return "listing_search";
  }

  return "general";
}

export function extractMarketParams(query: string): ExtractedParams {
  const params: ExtractedParams = {};
  const lower = query.toLowerCase();

  const localityMatch = query.match(LOCALITY_PATTERN);
  if (localityMatch) {
    const raw = localityMatch[1].trim().replace(/\s+/g, " ");
    if (!CITIES.has(raw.toLowerCase())) {
      params.locality = raw;
    }
  }

  const cityMatch = query.match(CITY_PATTERN);
  if (cityMatch) {
    params.city = cityMatch[1].trim();
  }

  const bhkMatch = query.match(BHK_PATTERN);
  if (bhkMatch) {
    params.bhk = Math.round(Number(bhkMatch[1]));
  }

  const priceMatches = [...query.matchAll(PRICE_RANGE_PATTERN)];
  const betweenMatch = query.match(BETWEEN_PRICE_PATTERN);
  if (betweenMatch) {
    const firstUnit = betweenMatch[2] || betweenMatch[4] || "cr";
    const secondUnit = betweenMatch[4] || betweenMatch[2] || "cr";
    params.minPriceCr = toCr(Number(betweenMatch[1]), firstUnit);
    params.maxPriceCr = toCr(Number(betweenMatch[3]), secondUnit);
  }
  for (const m of priceMatches) {
    if (m[1] && m[2]) {
      const val = toCr(Number(m[1]), m[2]);
      if (!params.maxPriceCr || val < params.maxPriceCr) {
        params.maxPriceCr = val;
      }
    }
    if (m[3] && m[4]) {
      const val = toCr(Number(m[3]), m[4]);
      if (!params.minPriceCr || val > params.minPriceCr) {
        params.minPriceCr = val;
      }
    }
    if (m[5] && m[6] && m[7] && m[8]) {
      params.minPriceCr = toCr(Number(m[5]), m[6]);
      params.maxPriceCr = toCr(Number(m[7]), m[8]);
    }
  }

  const dealMatch = query.match(DEAL_TYPE_PATTERN);
  if (dealMatch) {
    const type = dealMatch[2]?.toLowerCase();
    if (type === "sale" || type === "purchase" || type === "outright") {
      params.propertyType = "sale";
    } else if (type === "rent" || type === "rental" || type === "lease") {
      params.propertyType = "rent";
    }
  }

  const freshMatch = query.match(/\b(\d+)\s*(hours?|days?)\b/i);
  if (freshMatch) {
    const num = Number(freshMatch[1]);
    const unit = freshMatch[2].toLowerCase();
    params.days = unit.startsWith("hour") ? Math.max(1, Math.round(num / 24)) : num;
  }

  const limitMatch = query.match(/\b(?:top|limit|show)\s*(\d+)\b/i);
  if (limitMatch) {
    params.limit = Math.min(Number(limitMatch[1]), 50);
  }

  return params;
}

function buildExplanation(intent: Intent, params: ExtractedParams, count: number): string {
  const parts: string[] = [];

  if (intent === "listing_search") parts.push("Find matching listings");
  else if (intent === "requirement_search") parts.push("Find matching requirements");
  else if (intent === "broker_search") parts.push("Search brokers");
  else if (intent === "market_insights") parts.push("Market intelligence");
  else if (intent === "fresh_stream") parts.push("Recent listings");
  else if (intent === "building_intel") parts.push("Building intel");
  else parts.push("Search");

  const filters: string[] = [];
  if (params.propertyType) filters.push(params.propertyType === "sale" ? "for sale" : "for rent");
  if (params.locality) filters.push(`in ${params.locality}`);
  if (params.city) filters.push(params.city);
  if (params.bhk) filters.push(`${params.bhk} BHK`);
  if (params.minPriceCr != null && params.maxPriceCr != null) {
    filters.push(`${formatCurrencyCr(params.minPriceCr * 10000000)}-${formatCurrencyCr(params.maxPriceCr * 10000000)}`);
  } else if (params.maxPriceCr != null) {
    filters.push(`under ${formatCurrencyCr(params.maxPriceCr * 10000000)}`);
  } else if (params.minPriceCr != null) {
    filters.push(`above ${formatCurrencyCr(params.minPriceCr * 10000000)}`);
  }

  if (filters.length) parts.push(`(${filters.join(", ")})`);

  const label = count === 1 ? "result" : "results";
  parts.push(`— ${count} ${label}`);

  return parts.join(" ");
}

function buildFollowUps(intent: Intent, params: ExtractedParams): string[] {
  const suggestions: string[] = [];

  if (intent === "listing_search") {
    if (params.locality) {
      suggestions.push(`Compare prices in nearby localities near ${params.locality}`);
      suggestions.push(`Show requirements from buyers looking in ${params.locality}`);
    }
    if (params.bhk) {
      suggestions.push(`Show ${params.bhk} BHK ${params.propertyType === "rent" ? "rental" : ""} listings with photos`);
    }
    suggestions.push("What is the average price per sqft in this area?");
  } else if (intent === "requirement_search") {
    if (params.locality) {
      suggestions.push(`Match these requirements to available listings in ${params.locality}`);
    }
    suggestions.push("Which brokers are most active with these requirements?");
  } else if (intent === "market_insights") {
    if (params.locality) {
      suggestions.push(`Compare ${params.locality} with nearby areas`);
      suggestions.push("Show price trends for the last 3 months");
    }
    suggestions.push("Which BHK configuration is in highest demand?");
  } else if (intent === "broker_search") {
    suggestions.push("Show this broker's active listings");
    suggestions.push("Find requirements from this broker");
  } else if (intent === "fresh_stream") {
    suggestions.push("Filter these to only sale properties");
    suggestions.push("Filter these to a specific locality");
  }

  suggestions.push("Summarize this data as market insights");

  return suggestions.slice(0, 4);
}

type MarketSearchInput = {
  query: string;
  tenantId?: string;
  locality?: string;
  city?: string;
  limit?: number;
  propertyType?: "sale" | "rent" | "lease" | "all";
  budgetMinInr?: number;
  budgetMaxInr?: number;
  furnishing?: string;
  minCarParks?: number;
  petsAllowed?: boolean;
  communityRestrictions?: string;
  dealType?: "direct" | "side_by_side";
  minLastSeen?: string;
  sort?: "recency" | "rent" | "relevance";
  offset?: number;
};

function semanticRows(rows: SemanticResult[]) {
  return rows.map((row) => ({
    ...(row.metadata || {}),
    semantic_id: `${row.source_table}:${row.source_id}`,
    semantic_entity_type: row.entity_type,
    semantic_similarity: row.similarity,
    description: row.content,
    title: row.metadata?.summary_title || row.metadata?.canonical_name || row.content,
    listing_type: row.entity_type === "requirement" ? "requirement" : row.entity_type,
  }));
}

function filteredSemanticRows(rows: SemanticResult[], params: ExtractedParams) {
  const locality = normalizedText(params.locality || "");
  return rows.filter((row) => {
    const metadata = row.metadata || {};
    const transaction = String(metadata.transaction_type || "").toLowerCase();
    if (params.propertyType && params.propertyType !== "all" && transaction && transaction !== params.propertyType) return false;
    if (params.propertyType && params.propertyType !== "all" && !transaction) return false;
    if (params.bhk != null && Number(metadata.bhk) !== params.bhk) return false;
    if (locality) {
      const haystack = normalizedText([
        metadata.locality,
        metadata.micro_market,
        metadata.location,
        metadata.building_name,
        metadata.summary_title,
        row.content,
      ].filter(Boolean).join(" "));
      if (!haystack.includes(locality)) return false;
    }
    const amount = Number(metadata.total_asking_price || metadata.monthly_rent || metadata.budget_max || metadata.budget_min || 0);
    if (params.minPriceCr != null && (!amount || amount < params.minPriceCr * 10_000_000)) return false;
    if (params.maxPriceCr != null && (!amount || amount > params.maxPriceCr * 10_000_000)) return false;
    return true;
  });
}

export async function executeMarketSearch(input: MarketSearchInput): Promise<MarketSearchResult> {
  if (!input.tenantId) throw new Error("Tenant scope is required for market search");
  const query = input.query.trim();
  const intent = classifyMarketIntent(query);
  const extracted = extractMarketParams(query);

  const locality = input.locality || extracted.locality;
  const city = input.city || extracted.city;
  const limit = input.limit || extracted.limit || 20;

  switch (intent) {
    case "listing_search": {
      const rows = await searchPublicListings({
        tenantId: input.tenantId,
        locality,
        city,
        property_type: input.propertyType || extracted.propertyType || "all",
        bhk: extracted.bhk,
        max_budget_cr: extracted.maxPriceCr,
        budget_min_cr: extracted.minPriceCr,
        budget_min_inr: input.budgetMinInr,
        budget_max_inr: input.budgetMaxInr,
        furnishing: input.furnishing,
        min_car_parks: input.minCarParks,
        pets_allowed: input.petsAllowed,
        community_restrictions: input.communityRestrictions,
        deal_type: input.dealType,
        min_last_seen: input.minLastSeen,
        sort: input.sort,
        offset: input.offset,
        listingKind: "listing",
        limit,
      });
      const semantic = rows.length < limit
        ? await semanticSearch({ query, tenantId: input.tenantId, entityTypes: ["listing"], limit: limit - rows.length })
        : [];
      const combined = [...rows, ...semanticRows(filteredSemanticRows(semantic, { ...extracted, propertyType: input.propertyType || extracted.propertyType }))];

      return {
        intent,
        query,
        params: { ...extracted, locality, city, limit },
        explanation: buildExplanation(intent, { ...extracted, locality, city }, combined.length),
        results: combined,
        totalResults: combined.length,
        search_scope: {
          returned: combined.length,
          requested_limit: limit,
          exhaustive: false,
          note: "This is a bounded, source-backed result page, not a count of every matching WhatsApp message or property. Use offset or a narrower query for another page.",
        },
        suggestedFollowUps: buildFollowUps(intent, { ...extracted, locality, city }),
      };
    }

    case "requirement_search": {
      const rows = await searchPublicListings({
        tenantId: input.tenantId,
        locality,
        city,
        property_type: input.propertyType || "all",
        bhk: extracted.bhk,
        max_budget_cr: extracted.maxPriceCr,
        budget_min_cr: extracted.minPriceCr,
        listingKind: "requirement",
        limit,
      });
      const semantic = rows.length < limit
        ? await semanticSearch({ query, tenantId: input.tenantId, entityTypes: ["requirement"], limit: limit - rows.length })
        : [];
      const combined = [...rows, ...semanticRows(filteredSemanticRows(semantic, extracted))];

      return {
        intent,
        query,
        params: { ...extracted, locality, city, limit },
        explanation: buildExplanation(intent, { ...extracted, locality, city }, combined.length),
        results: combined,
        totalResults: combined.length,
        suggestedFollowUps: buildFollowUps(intent, { ...extracted, locality, city }),
      };
    }

    case "market_insights": {
      const summary = await getMarketSummary({
        tenantId: input.tenantId,
        locality,
        city,
        property_type: extracted.propertyType || "all",
        bhk: extracted.bhk,
        days: extracted.days || 30,
        limit: Math.max(limit, 50),
      });

      const insights = summary.top_localities.length
        ? summary.top_localities.slice(0, 5).map((t: { locality: string; count: number }) =>
            `${t.locality}: ${t.count} listings`
          ).join("\n")
        : "No locality clusters found.";

      const explanation = [
        `Market summary for ${locality || city || "all areas"}:`,
        `${summary.listing_count} listings in the last ${summary.days} days.`,
        summary.avg_price_cr != null ? `Average price: ${formatCurrencyCr(summary.avg_price_cr)}` : null,
        summary.avg_price_per_sqft != null ? `Average ₹${summary.avg_price_per_sqft.toLocaleString("en-IN")}/sqft` : null,
        `\nTop localities:\n${insights}`,
      ].filter(Boolean).join("\n");

      return {
        intent,
        query,
        params: { ...extracted, locality, city },
        explanation,
        results: [summary],
        totalResults: summary.listing_count,
        suggestedFollowUps: buildFollowUps(intent, { ...extracted, locality, city }),
      };
    }

    case "broker_search": {
      const rows = await findBrokersData({ tenantId: input.tenantId, locality, city, limit });
      const semantic = await semanticSearch({ query, tenantId: input.tenantId, entityTypes: ["broker", "broker_alias"], limit });
      const semanticBrokerRows = semanticRows(semantic);

      return {
        intent,
        query,
        params: { ...extracted, locality, city, limit },
        explanation: `Found ${rows.length} broker(s) in ${locality || city || "all areas"}`,
        results: [...rows.map((p: any) => ({
          broker_id: p.id,
          broker_name: p.full_name || "Unknown",
          phone: p.phone || "",
          city: p.city || "",
          agency: p.agency_name || "",
          locations_served: p.locations || [],
          role: p.app_role,
        })), ...semanticBrokerRows],
        totalResults: rows.length + semanticBrokerRows.length,
        suggestedFollowUps: buildFollowUps(intent, { ...extracted, locality, city }),
      };
    }

    case "building_intel": {
      const buildingMatch = query.match(BUILDING_PATTERN);
      const buildingName = buildingMatch?.[2]?.trim() || extracted.buildingName || query.replace(/.*(?:intel|info|about|rates?|price)\s+(?:of|for|at|in)?\s+/, "").trim().split(/\s+/).slice(0, 3).join(" ");

      if (!buildingName || buildingName.length < 3) {
        return {
          intent,
          query,
          params: extracted,
          explanation: "Please specify a building name for intel lookup.",
          results: [],
          totalResults: 0,
          suggestedFollowUps: ["Try 'building intel for Kalpataru Magnus'", "Try 'market rate for Lodha Bellissimo'"],
        };
      }

      const candidates = await semanticSearch({ query: buildingName, tenantId: input.tenantId, entityTypes: ["building", "building_alias"], limit: 5, minSimilarity: 0.45 });
      const result = await getBuildingIntel({
        building_name: buildingName,
        locality,
        days_back: extracted.days || 90,
      });

      return {
        intent,
        query,
        params: { ...extracted, buildingName, locality },
        explanation: `Building intel for ${buildingName}: ${result.price_benchmarks.sale || result.price_benchmarks.rent ? "price benchmarks available" : "no price benchmarks"}`,
        results: [{ ...result, semantic_candidates: semanticRows(candidates) }],
        totalResults: 1,
        suggestedFollowUps: buildFollowUps(intent, { ...extracted, locality }),
      };
    }

    case "fresh_stream": {
      const rows = await searchPublicListings({
        tenantId: input.tenantId,
        locality,
        city,
        listingKind: "listing",
        limit,
      });

      return {
        intent,
        query,
        params: { ...extracted, locality, city, limit },
        explanation: `Latest ${rows.length} listing(s) from ${locality || city || "all areas"}`,
        results: rows,
        totalResults: rows.length,
        suggestedFollowUps: buildFollowUps(intent, { ...extracted, locality, city }),
      };
    }

    default: {
      const [listings, requirements, semantic] = await Promise.all([
        searchPublicListings({ tenantId: input.tenantId, locality, city, listingKind: "listing", limit: Math.min(limit, 10) }).catch(() => []),
        searchPublicListings({ tenantId: input.tenantId, locality, city, listingKind: "requirement", limit: Math.min(limit, 10) }).catch(() => []),
        semanticSearch({ query, tenantId: input.tenantId, entityTypes: ["listing", "requirement", "building", "locality", "broker"], limit }).catch(() => []),
      ]);
      const vectors = semanticRows(semantic);

      return {
        intent: "general",
        query,
        params: { ...extracted, locality, city },
        explanation: `Found ${listings.length} listing(s), ${requirements.length} requirement(s), and ${vectors.length} semantic candidate(s) for "${query}"`,
        results: [...listings, ...requirements, ...vectors],
        totalResults: listings.length + requirements.length + vectors.length,
        suggestedFollowUps: buildFollowUps("general", { ...extracted, locality, city }),
      };
    }
  }
}
