import { NextResponse } from "next/server";

// Server-side proxy for the connect gate's sample preview. The public site's
// latest-listings endpoint carries no CORS headers, so the locked connect
// screen fetches through this route instead of cross-origin from the browser.
// Returns a slim, truthful sample of what is currently listed on PropAI.
export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const response = await fetch("https://www.propai.live/api/latest-listings?limit=3", {
      cache: "no-store",
      signal: AbortSignal.timeout(6000),
    });
    if (!response.ok) throw new Error(`upstream ${response.status}`);
    const data = await response.json();
    const listings = (Array.isArray(data?.listings) ? data.listings : []).slice(0, 3).map((row: any) => ({
      title: row?.summary_title || row?.title || null,
      location: row?.location_label || row?.micro_market || row?.locality_resolved || null,
      bhk: row?.bhk ?? null,
      price: row?.price ?? null,
      price_unit: row?.price_unit || null,
      intent: row?.intent || null,
      listed_on: row?.first_seen || null,
    }));
    return NextResponse.json({ listings }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    // The gate works without the sample; fail quiet and let it hide.
    return NextResponse.json({ listings: [] });
  }
}
