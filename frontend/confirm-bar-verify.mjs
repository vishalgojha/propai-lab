// Regression check for the visible Confirm bar + property-sharing flow on /whatsapp?tab=groups (fixture data only, API fully intercepted).
// Run: NEXT_PUBLIC_SUPABASE_URL=https://example.supabase.co NEXT_PUBLIC_SUPABASE_ANON_KEY=dummy npx next dev -p 3100 & node confirm-bar-verify.mjs
// Modes:
//   (default)   UNCONFIRMED: checked-but-unconfirmed bar renders outside the collapsed details; dialog opens; no writes before consent.
//   SHARE=1     persisted selection with unshared property groups: share bar renders stacked at 390px; click PUTs property jids only.
//   RACE=1      sharing state GET is delayed past the confirm click: sharing PUT must still fire after the awaited fresh load.
//   FAILPUT=1   sharing PUT fails: page must NOT read as shared; honest message + retry notice instead (with SHARE or RACE).
//   CAP=n       cap overflow keeps the confirm button disabled.
import puppeteer from "puppeteer-core";
const APP = "http://localhost:3100";
const CAP = Number(process.env.CAP || 0) || null;
const SHARE = !!process.env.SHARE;
const RACE = !!process.env.RACE;
const FAILPUT = !!process.env.FAILPUT;
const access = { authenticated: true, whatsapp_connected: true, market_groups_confirmed: false, trial_active: true, paid_active: false, market_unlocked: false, trial_state: "active", trial_started_at: null, trial_ends_at: null, trial_first_search: null };
const phone = { id: 7, organization_id: "o1", phone_number: "+910000000000", instance_name: "zz-qa", broker_id: "b1", is_active: true, self_chat_enabled: false, extraction_status: "stopped", connected_at: "2026-11-29T00:00:00Z", created_at: "2026-11-29T00:00:00Z", connected: true, live_status_available: true, connection_state: "open", phone_number_live: "+910000000000", display_name: "ZZ-QA", connected_since: "2026-11-29T00:00:00Z", last_message_at: "2026-11-30T00:00:00Z", qr_available: false };
const groups = ["ZZ-QA Group A","ZZ-QA Group B","ZZ-QA Group C"].map((n,i)=>({ group_jid: `zz${i}@g.us`, group_name: n, participants: 20, last_message_at: "2026-11-30T00:00:00Z", connected: false, membership_status: "present", opted_out: false, selectable: true }));
const classes = ["property","unclear","non_property"];
groups.forEach((g)=>{ if (SHARE) g.connected = true; });
const gstate = { tier: "free", cap: CAP, opted_out_count: 0, selected_count: 0, remaining: CAP, overridden: false, soft_warning_at_cap: false, groups, extraction_status: "stopped", capture_consent_active: SHARE, ...(SHARE ? { selected_count: 3, selection_confirmation: { complete: true, request_id: "r1", selected_group_jids: groups.map(g=>g.group_jid) } } : {}) };
const rawSources = { groups: groups.map((g,i)=>({ group_jid: g.group_jid, group_name: g.group_name, share_class: classes[i] })), active_sources: [], revoked_sources: [], consent_version: "v1", consent_text: "fixture consent" };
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
  if (url.includes("/api/onboarding/groups/capture-consent/revoke")) return reply({ ok: true, capture_consent_active: false });
  if (url.includes("/api/onboarding/groups/select")) {
    let body = {}; try { body = JSON.parse(req.postData() || "{}"); } catch {}
    const jids = body.group_jids || [];
    return reply({ ok: true, selected_group_jids: jids, selected_count: jids.length, selection_confirmation: { complete: true, request_id: body.request_id || "r1", selected_group_jids: jids } });
  }
  if (url.includes("/api/onboarding/groups")) return reply(gstate);
  if (url.includes("/api/org")) return reply({ org: { id:"o1", name:"Fixture Org" }, id:"o1", name:"Fixture Org" });
  if (url.includes("/raw-sources")) {
    if (m === "PUT") {
      if (FAILPUT) return req.respond({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "fixture failure" }) });
      // Stateful mock: a successful PUT actually shares those groups so later GETs reflect it.
      let body = {}; try { body = JSON.parse(req.postData() || "{}"); } catch {}
      const jids = body.group_jids || [];
      for (const g of rawSources.groups) {
        if (jids.includes(g.group_jid) && !rawSources.active_sources.some(s => s.group_jid === g.group_jid)) {
          rawSources.active_sources.push({ group_jid: g.group_jid, group_name: g.group_name, confirmed_at: new Date().toISOString(), share_class: g.share_class });
        }
      }
      return reply({ enabled: true, changed: jids.length });
    }
    // RACE: hold the sharing-state read well past the confirm click so the confirm runs while sharing state is still unloaded.
    if (RACE) { const r = req; return setTimeout(() => r.respond({ status:200, contentType:"application/json", body: JSON.stringify(rawSources) }), 18000); }
    return reply(rawSources);
  }
  reply({});
});
await page.goto(APP + "/whatsapp?tab=groups", { waitUntil: "domcontentloaded", timeout: 120000 });
await new Promise(r => setTimeout(r, RACE ? 6000 : 12000));
const info = await page.evaluate(() => ({
  checkboxes: Array.from(document.querySelectorAll('input[type=checkbox]')).length,
  hasGroupNames: /ZZ-QA Group A/.test(document.body.innerText),
  detailsOpen: Array.from(document.querySelectorAll('details')).map(d=>d.open),
}));
console.log("pre", JSON.stringify(info));
// Stats row must never overlap at 390px (single-column stack below sm).
const statGeo = await page.evaluate(() => {
  const labels = Array.from(document.querySelectorAll('*')).filter(e => e.children.length === 0 && /^(Saved & searchable|Extracted \(optional\)|Awaiting extraction)$/.test(e.textContent.trim()));
  const rects = labels.map(e => { const r = e.getBoundingClientRect(); return { top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left), right: Math.round(r.right) }; });
  let overlap = false;
  for (let i = 0; i < rects.length; i++) for (let j = i + 1; j < rects.length; j++) {
    const a = rects[i], b = rects[j];
    if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) overlap = true;
  }
  return { count: rects.length, overlap, rects };
});
console.log("statsNoOverlap", JSON.stringify(statGeo), statGeo.count === 3 && !statGeo.overlap ? "OK" : "FAIL");

await page.screenshot({ path: "/tmp/cb-0.png", fullPage: true });
const msgText = () => page.evaluate(() => document.body.innerText.replace(/\s+/g," "));
if (SHARE) {
  const bar = await page.$('[data-testid=share-property-groups]');
  console.log("shareBar", bar ? (await bar.evaluate(b=>b.innerText.replace(/\s+/g," "))) : null);
  if (bar) {
    const geo = await bar.evaluate(b => { const s = b.querySelector('span').getBoundingClientRect(); const btn = b.querySelector('button').getBoundingClientRect(); const outer = b.getBoundingClientRect(); return { spanBottom: Math.round(s.bottom), buttonTop: Math.round(btn.top), spanWidth: Math.round(s.width), barWidth: Math.round(outer.width), barHeight: Math.round(outer.height) }; });
    // Stacked at 390px: the button starts at or below the text bottom, and the text spans the bar width.
    console.log("stacked", JSON.stringify(geo), geo.buttonTop >= geo.spanBottom - 1 && geo.spanWidth > geo.barWidth * 0.8 ? "OK" : "FAIL");
    await bar.evaluate(b=>b.scrollIntoView({block:"center"})); await page.screenshot({ path: "/tmp/cb-share.png" });
    await (await bar.$('button')).click(); await new Promise(r=>setTimeout(r,1500));
    if (!FAILPUT) {
      // After a successful share the bar must clear and the notices must not contradict.
      let t = await msgText();
      for (let i = 0; i < 8; i++) { if (/Sharing is on for|sharing could not/i.test(t)) break; await new Promise(r=>setTimeout(r,1500)); t = await msgText(); }
      console.log("sharedOutcome", /[Ss]har/.test(t) ? t.slice(0,300) : "NO MESSAGE");
      const barGone = !(await page.$('[data-testid=share-property-groups]'));
      console.log("shareBarCleared", barGone ? "OK" : "FAIL");
      console.log("noContradictoryNotices", /Sharing is on for/.test(t) && /not shared yet/.test(t) ? "FAIL" : "OK");
    }
    if (FAILPUT) {
      const t = await msgText();
      console.log("shareErrorShown", /sharing could not be enabled/i.test(t) && /Retry sharing confirmation/.test(t) ? "OK" : "FAIL");
      console.log("noFalseSuccess", /Sharing is on for/.test(t) ? "FAIL" : "OK");
    }
  }
  console.log("writes", JSON.stringify(writes));
  const off = await page.$('[data-testid=turn-saving-off]');
  if (off) {
    const offInfo = await off.evaluate(b => ({ inClosedDetails: !!(b.closest('details') && !b.closest('details').open), visible: b.offsetParent !== null && b.getClientRects().length > 0, text: b.textContent.trim() }));
    console.log("turnOff", JSON.stringify(offInfo), !offInfo.inClosedDetails && offInfo.visible ? "OK" : "FAIL");
    const cs = await off.evaluate(b => { const c = getComputedStyle(b); return {cls: b.className, borderTop: c.borderTop, bg: c.backgroundColor, pad: c.padding, radius: c.borderRadius, fs: c.fontSize}; });
    console.log("turnOffStyle", JSON.stringify(cs));
    await off.evaluate(b => b.scrollIntoView({block:"center"})); await page.screenshot({ path: "/tmp/cb-turnoff.png" });
    await off.click(); await new Promise(r=>setTimeout(r,1200));
    const revoke = writes.find(w => w.includes("capture-consent/revoke"));
    console.log("revokeWrite", revoke ? "OK " + revoke : "FAIL");
    const afterOff = await msgText();
    console.log("savingOffMsg", /Saving is off/.test(afterOff) ? "OK" : "FAIL");
    // Full reversal: after off, a visible Turn on must route through the informed confirm dialog.
    const on = await page.$('[data-testid=turn-saving-on]');
    if (!on) { console.log("turnOn", "MISSING FAIL"); } else {
      const onInfo = await on.evaluate(b => ({ inClosedDetails: !!(b.closest('details') && !b.closest('details').open), visible: b.offsetParent !== null && b.getClientRects().length > 0 }));
      console.log("turnOn", JSON.stringify(onInfo), !onInfo.inClosedDetails && onInfo.visible ? "OK" : "FAIL");
      const cs2 = await on.evaluate(b => { const c = getComputedStyle(b); return {borderTop: c.borderTop, bg: c.backgroundColor}; });
      console.log("turnOnStyle", JSON.stringify(cs2));
      const writesBefore = writes.length;
      await on.click(); await new Promise(r=>setTimeout(r,800));
      const dlg2 = await page.evaluate(() => { const d = document.querySelector('[aria-labelledby=confirm-selection-title]'); return d ? d.innerText.replace(/\s+/g,' ').slice(0,80) : null; });
      console.log("turnOnDialog", dlg2 ? "OK " + dlg2 : "FAIL");
      console.log("noWriteBeforeConsent", writes.length === writesBefore ? "OK" : "FAIL");
      const allowBtn2 = (await page.evaluateHandle(() => Array.from(document.querySelectorAll('button')).find(b => /^Allow saving for /.test(b.textContent.trim())))).asElement();
      if (allowBtn2) await allowBtn2.click();
      await new Promise(r=>setTimeout(r,4000));
      const reselect = writes.find(w => w.includes("/onboarding/groups/select") && w.includes('"capture_consent_confirmed":true'));
      console.log("reselectWrite", reselect ? "OK" : "FAIL");
      const t3 = await msgText();
      console.log("backOn", /Saving group messages: On/.test(t3) ? "OK" : "FAIL");
      await page.screenshot({ path: "/tmp/cb-backon.png" });
    }
  } else { console.log("turnOff", "MISSING FAIL"); }
  await browser.close(); process.exit(0);
}
const pick = CAP ? CAP + 1 : (RACE ? 1 : 2);
const clickGroup = async (name) => { const handle = await page.evaluateHandle((n) => { const rows = Array.from(document.querySelectorAll('input[type=checkbox]')); const box = rows.find(b => b.closest('div[class*="rounded"]').textContent.includes(n)); return box || null; }, name); const el = handle.asElement(); if (!el) throw new Error('checkbox not found for ' + name); await el.evaluate(b => b.scrollIntoView()); await el.click(); await new Promise(r => setTimeout(r, 400)); };
// Fresh workspaces start with the all-eligible draft (all 3 checked). RACE keeps only Group A (property-class): untick B and C.
if (RACE) { await clickGroup('ZZ-QA Group B'); await clickGroup('ZZ-QA Group C'); } else { for (let i = 0; i < pick; i++) { await clickGroup('ZZ-QA Group ' + 'ABC'[i]); } }
await new Promise(r => setTimeout(r, 800));
console.log("checkedRows", JSON.stringify(await page.evaluate(() => Array.from(document.querySelectorAll('input[type=checkbox]')).filter(b => b.checked).map(b => b.closest('label')?.textContent?.trim().slice(0, 40) || '?'))));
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
  if (RACE) {
    const allowBtn = await page.evaluateHandle(() => Array.from(document.querySelectorAll('button')).find(b => /^Allow saving for /.test(b.textContent.trim())));
    const asEl = allowBtn.asElement();
    if (asEl) await asEl.click();
    // The awaited fresh sharing-state load takes ~25s under RACE; poll for the PUT.
    let put = null;
    for (let i = 0; i < 25 && !put; i++) { await new Promise(r => setTimeout(r, 2000)); put = writes.find(w => w.startsWith("PUT ") && w.includes("/raw-sources")); }
    // The PUT is logged at request time; the failure path then does a best-effort
    // refresh (also delayed under RACE) before the honest message + retry render.
    let t = await msgText();
    for (let i = 0; i < 15; i++) { if (/Sharing is NOT on yet|Shared|shared with/.test(t) && !/Confirming\.\.\./.test(t)) break; await new Promise(r => setTimeout(r, 2000)); t = await msgText(); }
    console.log("racePut", put || null);
    console.log("racePutPropertyOnly", put && put.includes("zz0@g.us") && !put.includes("zz1@g.us") && !put.includes("zz2@g.us") ? "OK" : "FAIL");
    if (FAILPUT) {
      console.log("honestFailure", /Sharing is NOT on yet/.test(t) && /Retry sharing confirmation/.test(t) ? "OK" : "FAIL");
    } else {
      console.log("sharedOutcome", /[Ss]har/.test(t) ? t.slice(0, 400) : "NO MESSAGE");
      // After a successful share the bar must clear and the two notices must not contradict.
      const barGone = !(await page.$('[data-testid=share-property-groups]'));
      console.log("shareBarCleared", barGone ? "OK" : "FAIL");
      const bothNotices = /Sharing is on for/.test(t) && /not shared yet/.test(t);
      console.log("noContradictoryNotices", bothNotices ? "FAIL" : "OK");
    }
    await page.screenshot({ path: "/tmp/cb-race.png" });
  }
}
const vis = await page.evaluate(() => Array.from(document.querySelectorAll('button')).filter(b=>/^Confirm \d+ group/.test(b.textContent.trim())).map(b=>({inClosedDetails: !!(b.closest('details') && !b.closest('details').open), visible: b.offsetParent!==null && b.getClientRects().length>0})));
console.log("confirmButtons", JSON.stringify(vis));
console.log("writes", JSON.stringify(writes));
await browser.close();
