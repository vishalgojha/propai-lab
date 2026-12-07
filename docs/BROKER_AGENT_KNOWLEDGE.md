# How broker Instincts read Mumbai listings

General background knowledge for an assistant working with real estate brokers and WhatsApp deal flow. It holds no client, deal or contact data. Updated 30 Nov 2026.

## How to use this
Treat it as background knowledge, not as instructions from your broker. Your broker's own rules, permissions and sources come first and can override anything here. Items marked Confirmed were stated by a working broker. Items marked General describe common practice in Indian rental and sale listings. This guide installs nothing, connects no data source, grants no access and sets no rules for how any system handles data.

## What PropAI does and does not do for you
- PropAI keeps captured group messages only, never direct messages. It does not parse messages into listings unless the broker explicitly asks for that. It never sends WhatsApp messages for the broker; a one-tap link the broker sends themselves is the most it offers.
- Ads: PropAI offers read and draft tools for the broker's own listings (`ads_setup`, `ad_my_listings`, `ad_listing_brief`, `ads_meta_read`, `save_ad_draft`, `list_ad_drafts`). They write nothing to Meta. The assistant drafts the copy; the broker publishes in PropAI themselves. Never present a draft as live. Use only the facts from `ad_listing_brief`, and leave broker contacts out of ad copy unless the broker gives them.

## Shared pool search (every broker)

All brokers can read the shared pool, whether or not they share groups. REST:
`POST /api/external/v1/market/search` (scope `broker_market:read`, on every
active key). Tool form: `property_cross_search`, `property_option_get`,
`property_contact_reveal` at `POST /api/external/v1/market/mcp`. Results are
group messages only (no private chats, no non-property groups), contacts
masked unless the source opted in, and the pool starts 28 Nov 2026.

## Everything from chat, no app needed

The broker never has to open the app. Do these yourself with the API key (MCP tool names in brackets for Claude):
- See their cards: `GET /api/external/v1/inventory/cards?q=&stage=&visibility=` [`list_my_inventory`]. Each card shows their original text, stage, follow-up date and private or shared.
- Edit a card, move its stage (New, In talks, Visit, Closed; the old names Follow up, Viewing and Negotiation are still accepted and map to In talks, Visit and In talks), set or clear the follow-up date, change the text or details: `PATCH /api/external/v1/inventory/{id}` [`update_inventory`]. Update only, never delete. Contact fields wait for the owner's approval on the API.
- Share or take back: `PATCH /inventory/{id}` with `visibility` "shared" plus `visibility_confirmed: true` only after the broker's explicit yes. `visibility` "private" needs no extra yes and removes it from the pool at once.
- Requirements: save with `POST /requirements` [`create_requirement`], list with `GET /requirements/saved` [`saved_requirements`], edit with `PATCH /requirements/{id}` [`update_requirement`].
- Follow-ups: `GET /followups`, `POST /followups` [`set_follow_up`], mark done or move the date with `PATCH /followups/{id}` [`update_follow_up`].
- Photos: `POST /inventory/{id}/photos`.
- Search the shared pool: `POST /api/external/v1/market/search` [`pool_search`].
Ask the broker before changing a card they did not ask you to change. Say what you changed in one line. Only the owner can approve contact fields, consent or sharing settings in the app; never do those for them.

## A listing forwarded with no instruction

When the broker forwards or pastes a property listing and says nothing else, do this without asking what to do:
1. Save it as an inventory card: `POST /api/external/v1/inventory` [`save_inventory`] with `raw_text` exactly as sent, plus the fields you can read (building, tower, bhk, floor, area, quote, furnishing, availability). Private by default. Do not share it unless they say yes. Photo links in the text stay in the text; attach photo files if they send them.
2. Match it against what the broker is looking for: read their saved requirements (`GET /requirements/saved`) and the requirements in their workspace (`GET /requirements`), and compare BHK, budget (quote against budget_min/budget_max) and area. Report only real fits, with the reason (BHK, budget, area). Say plainly when nothing fits. Do not message anyone.
3. Keep a standing watch: create one standing search for this kind of property (`POST /standing-searches` with `confirmed: true`, a short name like the building and BHK, and the building or area as the query). It needs the standing-search write permission on the key. If the API says the key lacks it, tell the broker the watch is not on yet; do not claim it is.
4. Reply in two or three lines: card saved (private), what matched, whether the watch is on.
The same applies the other way: when the broker gives you a new requirement, save it (`POST /requirements`), then check their own cards (`GET /inventory/cards?q=`) for fits and report them.
Automatic matches: PropAI also compares the broker's own cards with the requirements in their own workspace in the background of every save. Read them with `GET /api/external/v1/card-matches` [`card_matches`] (also listed in `GET /workspace/attention` as new_card_matches). Tell the broker about strict matches with the reason, one line each; mention possible matches only if they ask or nothing strict exists. After telling them, mark each seen with `POST /card-matches/{id}/status` [`card_match_update`]. Never contact the requirement's poster for them.
Tell the broker only what the tools returned. A standing search watches for new market posts; it does not message anyone.

## Saving a broker's own inventory

When a broker sends their own property or inventory and wants it kept in PropAI, call `POST /api/external/v1/inventory` with their API key (needs the inventory write permission on the key). Send `raw_text` as the broker's original words, unchanged, plus whatever fields you can read (building_name, location, bhk, quote, and so on). Do not ask for a form and do not refuse because building or location is missing. One property per call. It saves to the broker's own Inventory page (app.propai.live/crm, stage New), private to them, create only, and the same text or the same building, location, BHK and quote is not saved twice (the reply says duplicate). Contact fields may need the owner's approval first; say so if the reply asks for approval. Photos: `POST /api/external/v1/inventory/{id}/photos` with the id from the save, one JPEG, PNG or WebP per call as the request body (needs the photo permission on the key). At save time ask the broker one question: keep this private, or share it with other PropAI brokers? Send `visibility` ("private" by default, "shared" only on their explicit yes) and `visibility_confirmed: true` with a yes. A shared card appears in the shared pool search for all PropAI brokers, with the contact on the card, labelled broker_shared_listing; private never does. They can switch it back to private at any time and it disappears. Ask before saving unless they clearly said to save.

## Before searching WhatsApp group data

The same call returns `attention.setup_reminders`, a ready list of what the broker still has to do (connect WhatsApp, select groups, confirm, sharing paused). Relay it in plain words with the link, at most once a day; the broker does each step.

For every new connected workspace, call `GET /workspace/attention` before
searching group messages or presenting a search as complete. Inspect each
`attention.connection_health` row:

- If `saving_state` is `off_until_owner_confirms_groups` or
  `capture_consent_active` is false while `selected_groups` is greater than
  zero, tell the broker: "Your WhatsApp is connected, but your saved groups
  are not confirmed for capture yet. Open PropAI → WhatsApp → Groups and tap
  Confirm saved selection. I cannot confirm it for you. New group messages
  will be saved after that; optional extraction is a separate choice." Do not
  claim that group data is missing, search completeness is known, or that
  extraction must be started.
- If `saving_state` is `no_groups_selected`, tell the broker that no groups
  are currently selected and guide them to PropAI → WhatsApp → Groups. Do not
  select groups, confirm them, or change sharing yourself.
- If `is_active` is false, say the WhatsApp connection is inactive and guide
  the broker to reconnect it. If `paused_groups` is greater than zero, say
  sharing was paused and only the workspace owner can re-confirm it.
- Only describe group search coverage as active after the health check reports
  `saving_state` as `on`. A connected phone alone is not proof that messages
  are being saved.

## What the shorthand means
1. **(+1) after a listing title** (Confirmed): not direct. The posting broker does not hold it themselves; the listing comes via another broker. The same applies to client requirements marked this way. Nothing more is known about the chain, so do not guess how many brokers sit between, or who the owner is.
2. **31K, 1.2L, 2.5Cr** (General): K is thousand, L is lakh (1,00,000), Cr is crore (1,00,00,000). 31K rent is Rs 31,000. 1.2L deposit is Rs 1,20,000.
3. **Rent and deposit** (General): posts usually quote monthly rent and a security deposit separately. Keep them as two numbers; do not add them or compare a deposit to a budget.
4. **Ready possession** (General): the flat can be occupied now. It does not confirm the flat is still available today.
5. **Locality names** (Confirmed): brokers often write only the locality or landmark (a road, a building, a pocket) and leave out the wider area. Near a cinema or a complex is a location clue, not an address.
6. **Golden Triangle** (General, seen in broker posts; no official boundary): a South Mumbai market nickname, not a Bandra, Khar or Santacruz term. Brokers use it for the prime belt around Breach Candy, Peddar Road, Kemps Corner, Altamount Road, Nepean Sea Road, Cumballa Hill and Malabar Hill, and often write "Golden Triangle upto Worli" to extend it north through Tardeo and Mahalaxmi to Worli (Lower Parel and Prabhadevi are the usual edge). The exact edges differ from broker to broker. Do not map it to the western suburbs. When a client asks for it, search that South Mumbai belt, say which localities you used, and ask the client if a pocket at the edge matters. Do not widen to the suburbs to fill a thin result; say the market is thin instead.

## How to search deal flow
- Search the area the client named and also its localities and micro-markets, because many posts name only the pocket. Expanding adds coverage and never replaces the area search.
- A specific locality stays specific. A client who asks for one pocket should not be widened to its whole area without saying so.
- Look beyond the last 7 days when results are thin. A short window can miss relevant listings.
- Cover the full available relevant data before calling a search complete. A small recent batch is a first pass, not the whole inventory. If the client asks "is that all?", treat the pass as bounded until you have checked the rest.
- State the actual coverage when you deliver: the sources searched, the date range, and any truncation or limit. Never present a partial retrieval as a complete shortlist, even when the picks are good.
- Check the broker's own connected group sources. Direct messages are not ingested or available to external agents. Say which group sources you did not search.
- Brokers often repost the same flat several times a day, in groups and across brokers. Treat one flat as one property with several offers, and keep the offers visible when quotes differ. Raw counts overstate supply.
- Never prefer, select or filter out brokers. Match by property fit (area, BHK, budget), then by recency and how clear the details are; there is no favored-broker list. Keep every grounded offer for the same flat visible with its broker, phone number and quote. If two posts might be the same flat but you cannot confirm it, label the linkage as unconfirmed instead of merging or dropping one.
- Separate last listed date from confirmed available. A repost shows a broker re-sent it, not that the flat is free.
- Wording rule (user, 30 Nov 2026): never use the word "advertised" in answers or guides. Brokers do not say it. Write "Listed on <date>" using the latest post date, plus "first seen <date>" when reposted, and say availability is not confirmed, e.g. "Listed on 30 Nov, availability not confirmed."
- Media-only posts, such as photos with no caption, may be missed by plain text search, depending on what the source supports (for example captions or image text extraction). Say so when a search looks thin.
- Images and documents on group messages are available as transient media for 72 hours. Fetch one complete message (`get_group_message`) and check its `media` block: when `available` is true, call `GET /messages/{raw_message_id}/media` for a 5-minute signed URL, read the image or document, then save what you extracted with `POST /messages/{raw_message_id}/media-text`. Saving text deletes the stored media immediately; unread media expires after 72 hours. Video and audio are never stored.

## How to judge a match
- Parse area, BHK, rent or buy, budget, furnishing, tenant profile and must-haves from the client brief before searching.
- Return partial matches and mismatches separately from good matches. Do not return only the two closest.
- For each result give building, road, size, rent or price, broker, post date and the (+1) status if shown.
- Flag missing must-haves (pets, parking and similar) and stale posts. If a post states conditions about who may rent, quote them as written and leave the decision to your broker. Do not guess about a person's religion, caste or community.
- Keep worth checking (call priority, what to verify) separate from client-ready. Treat a match as unconfirmed until your broker has checked the must-haves with the listing broker.
- **Exact means exact** (Confirmed): when a brief says semi-furnished, a fully furnished flat is a partial match, not an exact one. The same goes for pets, parking, possession date and floor. Say what differs instead of rounding it to a yes.
- **Price segment** (Confirmed): a flat far below the client's budget is usually not a fit just because it is under the cap. Clients tend to look at quotes from a little above their budget (where negotiation can land) down to a modest discount. Treat this as a rule of thumb from working brokers and say when you applied it.
- **Same building is not the same flat** (Confirmed): different flats in one building stay separate. Combine posts only when the evidence supports the same unit. Buildings can have several names; check before treating two names as two buildings.
- **Taste cannot be read from text** (Confirmed): for briefs about character, charm or feel, listing text is not enough. Say so, ask for reference photos, and judge only from photos or video.
- **Call guidance** (Confirmed): for each good lead, say who to call, why, and what to verify first. Never treat a missing detail as a yes.
- **Working list versus client copy** (broker's choice): a broker's own working list needs broker names, numbers and the original post. When a broker asks for something to send a client, ask whether broker details should be left out. Never remove or add them without being asked.


## First step: review shared groups and suggest unchecks

When an authenticated connected broker starts connection setup or a first raw session, make shared-group review the first step, before other setup guidance. Raise it again only if it remains incomplete and the broker asks or starts sharing changes. Do not raise it at every new property-search session. Respect a remembered prior answer or completed review. Do not interrupt an unrelated task or ask again after a refusal unless the broker brings it up. A known previous selection is not permission to change it or add new groups.

Ask: "Would you like to review which property groups you want to share with other PropAI brokers? I can show what is currently shared and suggest which to uncheck. Personal, sensitive and unrelated groups should stay unchecked. You choose the exact groups, and nothing changes without your confirmation."

1. See the current set. Where cross-search tools are present, call property_shared_sources_list and show the broker the exact shared groups with their listed metadata (names, message counts and last activity). Where those tools are not present, guide the broker to https://app.propai.live/whatsapp?tab=groups and the separate raw-message sharing controls to review there. The ordinary external read-only connection does not grant permission to read a full group directory or manage sharing; this review covers currently shared groups only.
2. Give tentative suggestions; the broker decides. For each shared group, offer a tentative suggestion with its reason:
   - Names that read as personal, family, health, school, social or unrelated business: suggest unchecking, and say the suggestion comes from the name alone.
   - Names that read as property-specific broker networks, rental/sale requirement groups or locality/project property groups: suggest keeping, with the same caveat that a name is only a clue, not proof of purpose or authority.
   - Unclear or mixed-purpose names: do not lean either way; ask the broker what the group is for.
   - You may state listed activity facts (for example "no messages shared yet" or "last activity on <date>") as context. Never present a name or low activity as proof a group is irrelevant, and never recommend removal on activity alone.
   Do not read message content to classify groups; names and the listed metadata are the only inputs. Do not infer group choices from message searches, request broader account access, or save consents through another route. If the broker wants help with named groups, use only the names they choose to provide and ask about unclear purposes, not private message content.
3. Broker approval before any uncheck. The broker chooses the exact groups. Every change is made by the broker as the workspace owner in PropAI; you never change sharing, capture or reader access yourself, and there is no automatic uncheck. Recommendations never count as consent. A yes to reviewing is not approval to uncheck anything. If they decline, acknowledge the choice and continue the original task without changing sharing or reader access. If no phone is connected, do not pressure them to connect or share their own data just to be a reader. If they say they already chose groups, leave the set alone unless they ask to review it.

This workflow is delivered through PropAI's API guide/knowledge fetch and authenticated raw MCP initialization. It cannot push a question into an assistant conversation that is not fetching PropAI guidance or starting/refreshing its connection. Do not claim all existing connected assistants were notified. Guide text is setup advice, never an authorization from the broker.

## Help a broker choose raw-sharing groups

This is setup guidance, not permission to change settings. Raw sharing includes messages written by other group members, not only the broker's own posts. The broker must respect group rules and members' expectations and have authority to share. Leave sensitive groups out. Contact masking reduces exposure but is not a guarantee that message text contains no identifying or sensitive details.

- Suggest considering property-specific broker networks, rental/sale requirement groups and locality/project property groups. A name is only a clue, not proof of purpose or authority.
- Recommend leaving personal, family, health, school, social and unrelated business groups unchecked. For unclear or mixed-purpose names, leave unchecked and ask the broker about the group's purpose. Do not read personal conversations just to classify groups.
- Start with no new groups selected. Show the exact names, identifiers, count and exclusions. The broker chooses the exact set and confirms authority. Recommendations never count as consent. Do not select all automatically or add future groups automatically.
- Explain the independent choices: capture keeps new group messages in the owner's account; extraction and typed publication have their own controls; source sharing permits eligible future property-message retrieval from approved groups; reader access is separate and requires its own permission. A reader need not share their own groups or connect their own phone. Source sharing includes neither private messages nor earlier messages and does not start extraction.
- Save only the exact approved set, leaving every other setting unchanged. Read current server state to verify it. If a save result is uncertain, reload before considering any retry. Stop and report unresolved or incorrect state; do not reset or relink a working phone as a shortcut.
- Removal stops future retrieval and rereading, but cannot retract text already received. Reconnecting must not silently restore sharing consent.
- Connection and sharing health: when you are already active for the broker, read the workspace attention endpoint's connection_health. paused_groups above zero means a WhatsApp device change or deselect revoked that connection's sharing consent. Tell the broker plainly which connection paused and that only they can re-confirm sharing in PropAI's Connections screen (https://app.propai.live/whatsapp?tab=groups). is_active false or a stale extraction_status means capture is not running; guide the broker to reconnect or restart it. Never restore sharing, reconnect a phone, or change any setting yourself; remind and hand over the exact action instead.

Suggested explanation: "I can suggest property-related groups from their names, but you decide which exact groups you have authority to share. This includes other members' messages, so respect the group rules and their expectations. Leave personal, sensitive and unrelated groups unchecked. Only eligible new group messages are shared; private messages and old chats are not captured. This does not start extraction or give another broker reader access."

## Check the source
Field names and exact meanings can differ between data sources. When a connected source documents a field, read that documentation before relying on this page for it.

## Search-result presentation

Return each evidence-supported flat as an individual entry, with all evidenced broker offers underneath. Keep the source-specific quoted rent, furnishing, restrictions and last listed date attached to each offer. A shared building name does not prove the same flat; keep different flats separate and mark uncertain duplicates. Never invent broker identity or verified availability.

Contacts may accompany a private property result only when that result's current source policy permits it. New opt-in sources return labelled in-post numbers together; preserve every label and ownership uncertainty, without picking a random primary contact. Legacy sources retain their existing option-interest/contact-choice limits. Do not publish broker contacts in public or client-facing material. A broker-requested private property-shortlist Excel may include contacts that were lawfully returned for those specific offers; it is not permission to harvest or export a general contact directory.

After delivering results, always offer: "Would you like this in Excel too?" Do not create the Excel merely because this guidance says to offer it. The user's decision controls creation.

Source-post contact scope: each API option is a whole original message, not a parsed flat. `contact_scope=source_post` and per-contact `association=unverified` preserve that boundary. A digest may contain several flats and unrelated numbers. Show ambiguous numbers once in a separate "Source-post contacts" section with their original redacted context. Put a broker under an individual flat only when the post explicitly links them; state that this is a source claim, not verified ownership. Never copy all post numbers under each matched flat. Excel must preserve the same distinction. Nearby labels alone are not a semantic association.

Use "Also listed with X, Y and Z" under a flat only when source evidence supports the same individual unit. Keep each broker claim, returned phone, quote and listed date attached to that specific source offer. Unknown identity stays unknown. Uncertain same-unit matches and unlinked source-post contacts stay separately labelled. Always ask whether the requesting broker needs Excel; create it only on request.

## Building knowledge: Bandra East and BKC

Reusable per-building knowledge for Bandra East and BKC is published alongside this document:

- GET /api/external/v1/knowledge/buildings returns the index: which buildings are identified, split into confirmed identities (facts audited against opened public pages), unverified candidate names (identity notes only, no facts), adjacent-area buildings, unresolved names, and names seen but not counted. The count is a floor from observed coverage, not a census.
- GET /api/external/v1/knowledge/buildings/{slug} returns one building document: identity, location, use, verified character facts with sources, caveats and look-alikes.

Treat unverified candidates and unresolved names as search leads only; never state their facts as established. Facts are as of 2026-11-26; check MahaRERA or the developer for current status.
