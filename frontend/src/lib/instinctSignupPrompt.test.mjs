import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("./instinctHandoff.ts", import.meta.url), "utf8");

test("signup prompt has explicit account and credential branches", () => {
  for (const phrase of [
    "check for an existing account and a saved login",
    "ask me before starting password recovery",
    "Do not create a duplicate account",
    "save it in my secure vault before submitting the form",
    "Never put passwords in chat",
    "An empty result is not proof that WhatsApp capture works",
    "Keep them separate from approving the workspace connection",
  ]) assert.ok(src.includes(phrase), phrase);
});

test("signup WhatsApp URL is derived from the prompt, not hand-copied", () => {
  assert.match(src, /text=\$\{encodeURIComponent\(INSTINCT_SIGNUP_PROMPT\)\}/);
});

test("old ambiguous wording is gone", () => {
  assert.ok(!src.includes("never guess. Do not put my password in chat"));
});
