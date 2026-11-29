import assert from "node:assert/strict";
import test from "node:test";

process.env.SUPABASE_URL ||= "http://localhost:54321";
process.env.SUPABASE_SERVICE_ROLE_KEY ||= "test";
const { padVector, tokenUpperBound, isSarvam, semanticSearch, validUsage } = await import("./embedding.ts");

test("padVector normalises and zero-pads, rejects bad input", () => {
  assert.deepEqual(padVector([3, 4], 4), [0.6, 0.8, 0, 0]);
  assert.equal(padVector([1, 1, 1], 2), null);
  assert.equal(padVector([0, 0], 4), null);
  assert.equal(padVector([], 4), null);
  assert.equal(padVector([Number.NaN, 1], 4), null);
});

test("token bound is byte based so multi-byte scripts never undercount", () => {
  const text = "३ बीएचके बांद्रा 🏠";
  assert.equal(tokenUpperBound(text, "search_query"), Buffer.byteLength("task: search result | query: " + text, "utf8") + 4);
  assert.ok(tokenUpperBound(text, "search_document") > Buffer.byteLength(text, "utf8"));
});

test("provider detection", () => {
  assert.equal(isSarvam("https://api.sarvam.ai/v2"), true);
  assert.equal(isSarvam("https://openrouter.ai/api/v1"), false);
});

test("semanticSearch without tenant never reaches the provider or the all-tenant RPC form", async () => {
  assert.deepEqual(await semanticSearch({ query: "x", entityTypes: ["raw_message"], tenantId: null }), []);
});

test("usage validation: missing is not zero, bad values rejected", () => {
  for (const bad of [undefined, null, -1, 1.5, Number.NaN, Number.POSITIVE_INFINITY, "5", true]) assert.equal(validUsage(bad), false);
  assert.equal(validUsage(0), true);
  assert.equal(validUsage(33), true);
});
