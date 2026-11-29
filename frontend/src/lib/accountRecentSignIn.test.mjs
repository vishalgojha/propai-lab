import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";

// Extract the pure helper from the component source so the test runs without a TS toolchain.
const src = fs.readFileSync(new URL("../components/AccountDangerZone.tsx", import.meta.url), "utf8");
const m = src.match(/export function hasRecentSignIn[\s\S]*?\n}\n/);
const body = m[0].replace("export function", "function").replace(/\(accessToken\?: string \| null, nowMs: number = Date\.now\(\), maxAgeS = 240\): boolean/, "(accessToken, nowMs = Date.now(), maxAgeS = 240)").replace(/\(a: \{ timestamp\?: unknown \}\)/, "(a)");
const hasRecentSignIn = new Function(`${body}; return hasRecentSignIn;`)();
const tok = (amr) => "h." + Buffer.from(JSON.stringify({ amr })).toString("base64url") + ".s";
const now = 1_800_000_000_000;

test("recent amr timestamp counts", () => assert.equal(hasRecentSignIn(tok([{ method: "otp", timestamp: now / 1000 - 30 }]), now), true));
test("old amr does not count (a refreshed token keeps the old timestamp)", () => assert.equal(hasRecentSignIn(tok([{ method: "password", timestamp: now / 1000 - 4000 }]), now), false));
test("missing/garbage token fails closed", () => { assert.equal(hasRecentSignIn(null, now), false); assert.equal(hasRecentSignIn("x.y.z", now), false); assert.equal(hasRecentSignIn(tok([]), now), false); });
