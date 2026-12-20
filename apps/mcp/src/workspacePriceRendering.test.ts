import assert from "node:assert/strict";
import { mock, test } from "node:test";

let rows: Record<string, any>[] = [];

const supabaseMock = {
  from: () => {
    const query: any = {
      select: () => query,
      eq: () => query,
      order: () => query,
      limit: () => query,
      maybeSingle: async () => ({ data: rows[0] ?? null, error: null }),
      then: (resolve: (value: { data: Record<string, any>[]; error: null }) => unknown, reject: (error: unknown) => unknown) =>
        Promise.resolve({ data: rows, error: null }).then(resolve, reject),
    };
    return query;
  },
};

mock.module("./supabase.js", { namedExports: { supabase: supabaseMock } });

const { getWorkspaceListingById, getWorkspaceListings } = await import("./data.js");

const expectedPrices = [
  [400000000, "₹40 Cr"],
  [245000000, "₹24.5 Cr"],
  [31500000, "₹3.15 Cr"],
] as const;

function makeRow(price: number) {
  return {
    id: "301:0",
    intent: "sale",
    transaction_type: "sale",
    property_type: "residential",
    bhk: "3",
    price,
    price_unit: "abs",
    area_sqft: 1200,
    furnishing: null,
    location_label: "Nariman Point",
    micro_market: "Nariman Point",
    building_name: "NCPA flat",
    broker_name: null,
    broker_phone: null,
    created_at: "2026-12-20",
    last_seen: "2026-12-20",
  };
}

test("workspace inventory and single-listing outputs format absolute rupee prices consistently", async () => {
  for (const [amount, expected] of expectedPrices) {
    rows = [makeRow(amount)];

    const [workspaceListing] = await getWorkspaceListings({ brokerId: "tenant-1" });
    assert.equal(workspaceListing.structured_data?.price, expected);
    assert.ok(workspaceListing.raw_text?.includes(expected));
    assert.ok(!workspaceListing.raw_text?.includes(`₹${amount} Cr`));

    const listing = await getWorkspaceListingById({ brokerId: "tenant-1", listingId: "301:0" });
    assert.equal(listing?.price, expected);
    assert.ok(!String(listing?.price).includes(`₹${amount} Cr`));
    assert.ok(!String(listing?.price).includes("abs"));
  }
});
