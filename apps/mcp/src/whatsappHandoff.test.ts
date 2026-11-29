import assert from "node:assert/strict";
import test from "node:test";
import { EXCERPT_NOTE, buildLink, candidateNumbers, handoffFor } from "./whatsappHandoff.ts";

const dec = (o: any) => decodeURIComponent(o.whatsapp_link.split("?text=")[1]);

test("single number: quoted original then reply, nothing sent", () => {
  const o: any = handoffFor("Urgent requirement\nBar and restaurant\nCall 93261 88289", "919326188289", "Is this still active?");
  assert.equal(dec(o), "> Urgent requirement\n> Bar and restaurant\n> Call 93261 88289\n\nIs this still active?");
  assert.equal(o.sent, false);
  assert.ok(o.whatsapp_link.startsWith("https://wa.me/919326188289?text="));
});

test("several numbers need a choice and give no link", () => {
  const o: any = handoffFor("Call 9326188289 or 9000000002", "919000000001", "Hi");
  assert.equal(o.needs_choice, true);
  assert.equal(o.whatsapp_link, null);
  assert.equal(o.number_choices.length, 3);
  assert.equal((handoffFor("Call 9326188289 or 9000000002", null, "Hi", 2) as any).to, "+919000000002");
  assert.throws(() => handoffFor("Call 9326188289", null, "Hi", 2));
});

test("no hardcoded +91 for a foreign sender", () => {
  assert.equal(candidateNumbers("x", "+14155550123")[0].phone, "+14155550123");
});

test("long original is a labelled excerpt within the link limit", () => {
  const o = buildLink("919326188289", "Need space\n" + "details here. ".repeat(300), "Still active?");
  const t = dec(o);
  assert.equal(o.original_truncated, true);
  assert.ok(t.startsWith("> " + EXCERPT_NOTE));
  assert.ok(t.endsWith("Still active?"));
  assert.ok(t.length <= 1800);
  assert.equal(buildLink("919326188289", "short", "ok").original_truncated, false);
});
