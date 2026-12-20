import assert from "node:assert/strict";
import { mock, test } from "node:test";

let listing: Record<string, any>;

mock.module("./data.js", {
  namedExports: {
    fetchListingById: async () => listing,
    getStaleInventory: async () => ({ results: [] }),
    logToolCall: async () => {},
    normalizeAvailabilityStatus: (status: string) => status,
    verifyListingAvailability: async () => ({ found: false }),
  },
});

const { registerListingTools } = await import("./tools/listing.js");
const { formatCurrencyCr } = await import("./format.js");

const expectedPrices = [
  [400000000, "₹40 Cr"],
  [245000000, "₹24.5 Cr"],
  [31500000, "₹3.15 Cr"],
] as const;

function makeListing(price: number) {
  return {
    title: "NCPA flat",
    price,
    bhk: "3",
    sub_area: "Nariman Point",
    area: null,
    location: "Mumbai",
    primary_contact_name: null,
    first_seen: "2026-12-20",
    created_at: "2026-12-20",
    last_seen: "2026-12-20",
  };
}

function makeHandlers() {
  const handlers = new Map<string, (input: { listing_id: string }) => Promise<any>>();
  const server = {
    registerTool: (name: string, _metadata: unknown, handler: (input: { listing_id: string }) => Promise<any>) => {
      handlers.set(name, handler);
    },
  };
  registerListingTools(server as any, { user: { id: "user-1", broker_id: "broker-1", tenant_id: "tenant-1" } } as any);
  return handlers;
}

test("shared formatter renders known rupee amounts in crore correctly", () => {
  for (const [amount, expected] of expectedPrices) {
    assert.equal(formatCurrencyCr(amount), expected);
  }
});

test("listing detail and timeline tools use the shared price formatter, never raw price plus Cr", async () => {
  const handlers = makeHandlers();
  const toolNames = ["listing_get", "get_listing", "listing_timeline"];

  for (const [amount, expected] of expectedPrices) {
    listing = makeListing(amount);
    for (const toolName of toolNames) {
      const handler = handlers.get(toolName);
      assert.ok(handler, `${toolName} was registered`);
      const result = await handler({ listing_id: "301:0" });
      const text = result.content[0].text as string;
      assert.ok(text.includes(expected), `${toolName} should render ${amount} as ${expected}`);
      assert.ok(!text.includes(`₹${amount} Cr`), `${toolName} must not append Cr to raw rupee amount ${amount}`);
    }
  }
});
