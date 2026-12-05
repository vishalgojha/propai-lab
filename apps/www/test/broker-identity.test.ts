// Run: npx tsx test/broker-identity.test.ts
import assert from "node:assert/strict";
import { toListingCardViewModel } from "../src/lib/listing-card";

const row: any = { id: 1, bhk: "2 BHK", intent: "rent", price: 50000, price_unit: "abs", micro_market: "Bandra West",
  building_name: "Sample Tower", broker_name: "Test Broker", broker_phone: "9876543210", broker_id: 7 };

delete process.env.PUBLIC_SHOW_BROKER_IDENTITY;
delete process.env.PUBLIC_CONTACT_ENABLED;
let c: any = toListingCardViewModel(row, false);
assert.equal(c.brokerName, null, "name hidden by default");
assert.equal(c.waLink, null, "no contact link by default");
assert.equal(c.waAvailable, false);
assert.ok(!JSON.stringify(c).includes("9876543210") && !JSON.stringify(c).includes("Test Broker"));

process.env.PUBLIC_SHOW_BROKER_IDENTITY = "1";
c = toListingCardViewModel(row, false);
assert.equal(c.brokerName, "Test Broker", "opt-in shows name");
assert.equal(c.waAvailable, false, "contact still off without its own flag");
console.log("broker identity tests passed");
