// Regression check for the visible Confirm bar on /whatsapp?tab=groups (fixture data only, API fully intercepted).
// Run: NEXT_PUBLIC_SUPABASE_URL=https://example.supabase.co NEXT_PUBLIC_SUPABASE_ANON_KEY=dummy npx next dev -p 3100 & node confirm-bar-verify.mjs
import puppeteer from "puppeteer-core";
const APP = "http://localhost:3100";
const CAP = Number(process.env.CAP || 0) || null;
const access = { authenticated: true, whatsapp_connected: true, market_groups_confirmed: false, trial_active: true, paid_active: false, market_unlocked: false, trial_state: "active", trial_started_at: null, trial_ends_at: null, trial_first_search: null };
const phone = { id: 7, organization_id: "o1", phone_number: "+910000000000", instance_name: "zz-qa", broker_id: "b1", is_active: true, self_chat_enabled: false, extraction_status: "stopped", connected_at: "2026-11-29T00:00:00Z", created_at: "2026-11-29T00:00:00Z", connected: true, live_status_available: true, connection_state: "open", phone_number_live: "+910000000000", display_name: "ZZ-QA", connected_since: "2026-11-29T00:00:00Z", last_message_at: "2026-11-30T00:00:00Z", qr_available: false };
const groups = ["ZZ-QA Group A","ZZ-QA Group B","ZZ-QA Group C"].map((n,i)=>({ group_jid: `zz${i}@g.us`, group_name: n, participants: 20, last_message_at: "2026-11-30T00:00:00Z", connected: false, membership_status: "present", opted_out: false, selectable: true }));
const SHARE = !!process.env.SHARE;
const classes = ["property","unclear","non_property"];
groups.forEach((g,i)=>{ if (SHARE) g.connected = true; });
const gstate = { tier: "free", cap: CAP, opted_out_count: 0, selected_count: 0, remaining: CAP, overridden: false, soft_warning_at_cap: false, groups, extraction_status: "stopped", capture_consent_active: SHARE, ...(SHARE ? { selected_count: 3, selection_confirmation: { complete: true, request_id: "r1", selected_group_jids: groups.map(g=>g.group_jid) } } : {}) };
const browser = await puppeteer.launch({ executablePath: "/usr/bin/google-chrome", headless: "new", args: ["--no-sandbox","--disable-dev-shm-usage","--hide-scrollbars"] });
const page = await browser.newPage();
await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
await page.evaluateOnNewDocument(() => { window.localStorage.setItem("sb-jsoiuzfwohtfkctlkozw-auth-token", JSON.stringify({ access_token:"t", refresh_token:"r", token_type:"bearer", expires_in:86400, expires_at: Math.floor(Date.now()/1000)+86400, user:{ id:"u", aud:"authenticated", role:"authenticated", email:"owner@example.com" } })); });
const writes = [];
await page.setRequestInterception(true);
page.on("request", (req) => {
  const url = req.url(); const m = req.method();
  if (url.includes(".supabase.co/")) { const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" }; if (m === "OPTIONS") return req.respond({ status: 204, headers: cors }); return req.respond({ status:200, headers: cors, contentType:"application/json", body: JSON.stringify({ id:"u", aud:"authenticated", role:"authenticated", email:"owner@example.com" }) }); }
  if (!url.startsWith(APP + "/api/")) return req.continue();
  if (m !== "GET") writes.push(m + " " + url.replace(APP,"") + " " + (req.postData()||"").slice(0,300));
  const reply = (b) => req.respond({ status:200, contentType:"application/json", body: JSON.stringify(b) });
  if (url.includes("/api/market/access")) return reply(access);
  if (url.includes("/phone-directory")) return reply({ entries: [], cap: 3, used: 0 });
  if (url.includes("/api/phones/") ) return reply(phone);
  if (url.includes("/api/phones")) return reply({ phones: [phone] });
  if (url.includes("/api/onboarding/groups")) return reply(gstate);
  if (url.includes("/api/org")) return reply({ org: { id:"o1", name:"Fixture Org" }, id:"o1", name:"Fixture Org" });
  if (url.includes("/raw-sources")) { if (m === "PUT") return reply({ enabled: true, changed: 1 }); return reply({ groups: groups.map((g,i)=>({ group_jid: g.group_jid, group_name: g.group_name, share_class: classes[i] })), active_sources: [], revoked_sources: [], consent_version: "v1", consent_text: "fixture consent" }); }
  reply({});
});
await page.goto(APP + "/whatsapp?tab=groups", { waitUntil: "domcontentloaded", timeout: 120000 });
await new Promise(r => setTimeout(r, 12000));
const info = await page.evaluate(() => ({
  checkboxes: Array.from(document.querySelectorAll('input[type=checkbox]')).length,
  hasGroupNames: /ZZ-QA Group A/.test(document.body.innerText),
  detailsOpen: Array.from(document.querySelectorAll('details')).map(d=>d.open),
}));
console.log("pre", JSON.stringify(info));
await page.screenshot({ path: "/tmp/cb-0.png", fullPage: true });
if (SHARE) {
  const bar = await page.$('[data-testid=share-property-groups]');
  console.log("shareBar", bar ? (await bar.evaluate(b=>b.innerText.replace(/\s+/g," "))) : null);
  if (bar) { await bar.evaluate(b=>b.scrollIntoView({block:"center"})); await page.screenshot({ path: "/tmp/cb-share.png" }); await (await bar.$('button')).click(); await new Promise(r=>setTimeout(r,1200)); }
  console.log("writes", JSON.stringify(writes));
  await browser.close(); process.exit(0);
}
const boxes = await page.$$('input[type=checkbox]');
const pick = Math.min(boxes.length, CAP ? CAP + 1 : 2);
for (let i = 0; i < pick; i++) { await boxes[i].evaluate(b => b.scrollIntoView()); await boxes[i].click(); }
await new Promise(r => setTimeout(r, 800));
const st = await page.evaluate(() => {
  const bar = document.querySelector('[data-testid=visible-confirm-selection]');
  const btn = bar && bar.querySelector('button');
  const insideDetails = bar ? !!bar.closest('details') : null;
  return { barPresent: !!bar, insideDetails, btnText: btn && btn.textContent.trim(), btnDisabled: btn && btn.disabled, barText: bar && bar.innerText.replace(/\s+/g,' ') };
});
console.log("after-check", JSON.stringify(st));
const bar = await page.$('[data-testid=visible-confirm-selection]');
if (bar) { await bar.evaluate(b=>b.scrollIntoView({block:'center'})); await page.screenshot({ path: `/tmp/cb-1${CAP?"-cap":""}.png` }); }
if (bar && !CAP) {
  await (await bar.$('button')).click();
  await new Promise(r => setTimeout(r, 800));
  const dlg = await page.evaluate(() => { const d = document.querySelector('[aria-labelledby=confirm-selection-title]'); return d ? d.innerText.replace(/\s+/g,' ').slice(0,200) : null; });
  console.log("dialog", JSON.stringify(dlg));
  await page.screenshot({ path: "/tmp/cb-2.png" });
}
const vis = await page.evaluate(() => Array.from(document.querySelectorAll('button')).filter(b=>/^Confirm \d+ group/.test(b.textContent.trim())).map(b=>({inClosedDetails: !!(b.closest('details') && !b.closest('details').open), visible: b.offsetParent!==null && b.getClientRects().length>0})));
console.log("confirmButtons", JSON.stringify(vis));
console.log("writes", JSON.stringify(writes));
await browser.close();
