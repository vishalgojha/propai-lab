# MCP tool annotations

Every tool this server registers now carries the three MCP hints the OpenAI app directory
requires: `readOnlyHint`, `destructiveHint` and `openWorldHint`. The values below are the ones
in the code; this file is the written justification for each one.

The rules used, applied tool by tool after reading the handler:

- **readOnlyHint** is true only when the handler changes nothing in the workspace. Internal
  usage and audit log lines (tool call counts, search counters) are telemetry, not workspace
  state, so a read tool that logs its call is still read-only.
- **destructiveHint** is true only when the handler changes or removes data that already
  exists: overwriting fields on a saved record, or granting and withdrawing other brokers'
  access to a record. Creating a new record is additive and is not destructive. No tool on
  this server deletes a record, and no tool sends a WhatsApp message.
- **openWorldHint** is true when data leaves the broker's own workspace: to a model or
  embedding provider, to the broker's connected Meta Ads account, or to other PropAI brokers
  through the shared pool. Reading other brokers' already-shared data, or calling PropAI's own
  API, stays inside PropAI's closed systems and is false.

| tool | file | readOnly | destructive | openWorld | justification |
| --- | --- | --- | --- | --- | --- |
| `extract_thread_actions` | `index.ts` | yes | no | yes | Reads one stored thread and sends its lines to PropAI's extraction model provider; writes nothing to the workspace. |
| `stale_lead_reactivation` | `index.ts` | yes | no | no | Ranks the workspace's own stale leads from stored data; nothing is written or sent. |
| `pricing_negotiation_brief` | `index.ts` | yes | no | no | Builds a negotiation brief from stored listings and requirements; nothing is written or sent. |
| `save_thread_requirement` | `index.ts` | no | no | no | Creates one new requirement record from a thread; additive, never edits or deletes an existing record. |
| `save_thread_listing` | `index.ts` | no | no | no | Creates one new listing record from a thread; additive, never edits or deletes an existing record. |
| `create_thread_follow_up` | `index.ts` | no | no | no | Adds a follow-up reminder for the broker; creates a record, changes nothing that already exists. |
| `triage_hot_leads` | `index.ts` | yes | no | no | Reads and ranks the workspace's leads; nothing is written or sent. |
| `create_requirement` | `index.ts` | no | no | no | Creates one new client requirement record in the workspace; additive. |
| `match_requirement_to_broker` | `index.ts` | yes | no | no | Matches a requirement against stored brokers and listings; read only. |
| `draft_broadcast` | `index.ts` | yes | no | no | Builds broadcast message text for the broker to send themselves; no message is sent. |
| `listing_ad_pack` | `index.ts` | yes | no | no | Builds ad copy from the broker's own listing facts; nothing is published or sent. |
| `price_estimate` | `index.ts` | yes | no | no | Estimates a price from stored market data; read only. |
| `qualify_lead` | `index.ts` | yes | no | no | Scores a lead from stored workspace data; read only. |
| `save_listing` | `index.ts` | no | no | no | Creates one new listing record in the workspace; additive, never edits or deletes. |
| `set_follow_up` | `index.ts` | no | no | no | Adds a follow-up reminder; creates a record, changes nothing that already exists. |
| `summarise_thread` | `index.ts` | yes | no | yes | Reads a stored thread and sends its lines to PropAI's summarisation model provider; writes nothing. |
| `building_intel` | `index.ts` | yes | no | no | Aggregates stored listings and requirements for one building; read only. |
| `search` | `index.ts` | yes | no | no | Searches the tenant's own market data and returns routable ids; read only. |
| `fetch` | `index.ts` | yes | no | no | Reads one listing, requirement, broker, building or market record by id; read only. |
| `building_knowledge` | `knowledgeTools.ts` | yes | no | no | Reads PropAI's own public building-knowledge endpoint; public background facts, no tenant data, nothing written. |
| `ads_setup` | `tools/ads.ts` | yes | no | no | Reads the workspace's saved Meta Ads setup row; no tokens returned, nothing changed. |
| `ad_my_listings` | `tools/ads.ts` | yes | no | no | Reads the broker's own open listings through PropAI's internal ads service; nothing changed. |
| `ad_listing_brief` | `tools/ads.ts` | yes | no | no | Reads campaign-safe facts for one of the broker's own listings; nothing changed. |
| `ads_meta_read` | `tools/ads.ts` | yes | no | yes | Runs read-only queries against the broker's connected Meta Ads account through PropAI's ads service; only read tools are allowed, no campaign can be created, paused or changed. |
| `save_ad_draft` | `tools/ads.ts` | no | no | no | Inserts one ad draft row in the workspace; nothing goes to Meta, no campaign or budget is touched. |
| `list_ad_drafts` | `tools/ads.ts` | yes | no | no | Lists the workspace's saved ad drafts; read only. |
| `broker_search` | `tools/broker.ts` | yes | no | no | Searches stored broker profiles; read only. |
| `broker_profile` | `tools/broker.ts` | yes | no | no | Reads one broker profile; read only. |
| `broker_activity` | `tools/broker.ts` | yes | no | no | Reads the workspace's recent activity counters; read only. |
| `broker_inventory` | `tools/broker.ts` | yes | no | no | Reads the tenant's own inventory; read only. |
| `building_search` | `tools/building.ts` | yes | no | no | Searches stored building records; read only. |
| `building_profile` | `tools/building.ts` | yes | no | no | Reads one building profile; read only. |
| `get_building` | `tools/building.ts` | yes | no | no | Alias of building_profile; reads one building profile, read only. |
| `building_inventory` | `tools/building.ts` | yes | no | no | Reads the configuration and unit mix for a building; read only. |
| `building_requirements` | `tools/building.ts` | yes | no | no | Reads requirement demand around a building; read only. |
| `building_marketPulse` | `tools/building.ts` | yes | no | no | Reads price benchmarks, supply and configuration mix for a building; read only. |
| `contact_search` | `tools/contact.ts` | yes | no | no | Searches stored broker contacts; read only. |
| `contact_call` | `tools/contact.ts` | yes | no | no | Returns a broker's phone number from stored workspace data; places no call and sends nothing. |
| `contact_whatsapp` | `tools/contact.ts` | yes | no | no | Builds a wa.me link string from a phone number; nothing is sent. |
| `location_search` | `tools/geography.ts` | yes | no | no | Aggregates stored listing activity for a locality; read only. |
| `location_nearby` | `tools/geography.ts` | yes | no | no | Aggregates stored market activity near a location; read only. |
| `conversation_search` | `tools/inbox.ts` | yes | no | no | Searches stored conversations; read only. |
| `conversation_timeline` | `tools/inbox.ts` | yes | no | no | Reads stored messages in one conversation; read only. |
| `conversation_summarize` | `tools/inbox.ts` | yes | no | no | Summarises a stored conversation locally; read only. |
| `draft_conversation_reply` | `tools/inbox.ts` | yes | no | no | Returns a draft reply string and states it was not sent; writes nothing and sends nothing. |
| `conversation_reply` | `tools/inbox.ts` | yes | no | no | Deprecated alias of draft_conversation_reply; returns a draft string, sends nothing. |
| `intel_ask` | `tools/intelligence.ts` | yes | no | no | Answers from stored market, building and listing data; read only. |
| `intel_explain` | `tools/intelligence.ts` | yes | no | no | Explains a market trend from stored data; read only. |
| `intel_compare` | `tools/intelligence.ts` | yes | no | no | Compares two localities or buildings from stored data; read only. |
| `save_inventory` | `tools/inventory.ts` | no | no | yes | Creates one private inventory card in the workspace and can attach photos; if the broker explicitly agreed to share, the same call also makes the card visible to other PropAI brokers in the shared pool. |
| `list_my_inventory` | `tools/inventory.ts` | yes | no | no | Lists the broker's own inventory cards; read only. |
| `update_inventory` | `tools/inventory.ts` | no | yes | yes | Overwrites fields on an existing inventory card and can put it in, or take it out of, the shared pool other PropAI brokers can search; no card is ever deleted. |
| `update_requirement` | `tools/inventory.ts` | no | yes | no | Overwrites fields on an existing saved requirement; nothing is deleted. |
| `update_follow_up` | `tools/inventory.ts` | no | no | no | Marks a follow-up done or moves its date; no content is overwritten or removed. |
| `card_matches` | `tools/inventory.ts` | yes | no | no | Reads matches between the broker's own cards and requirements; read only. |
| `card_match_update` | `tools/inventory.ts` | no | no | no | Records seen or dismissed on a match; no card, requirement or message is changed. |
| `listing_get` | `tools/listing.ts` | yes | no | no | Reads one listing; read only. |
| `get_listing` | `tools/listing.ts` | yes | no | no | Alias of listing_get; reads one listing, read only. |
| `listing_similar` | `tools/listing.ts` | yes | no | no | Finds similar stored listings; read only. |
| `listing_history` | `tools/listing.ts` | yes | no | no | Reads first-seen, source and metadata for a listing; read only. |
| `listing_contact_broker` | `tools/listing.ts` | yes | no | no | Returns a listing's contact name, phone and WhatsApp link from stored data; sends nothing. |
| `listing_contactBroker` | `tools/listing.ts` | yes | no | no | Deprecated alias of listing_contact_broker; returns contact details from stored data, sends nothing. |
| `listing_timeline` | `tools/listing.ts` | yes | no | no | Reads a listing's dates and metadata; read only. |
| `verify_listing_availability` | `tools/listing.ts` | no | no | no | Records a broker-approved availability status on one tenant-owned listing; the listing itself is not edited or deleted and no message is sent. |
| `stale_inventory` | `tools/listing.ts` | yes | no | no | Lists tenant-owned listings that have not been refreshed; read only. |
| `market_search` | `tools/market.ts` | yes | no | no | Searches the tenant's own market data; read only. |
| `search_listings` | `tools/market.ts` | yes | no | no | Alias of market_search; searches the tenant's own market data, read only. |
| `market_summary` | `tools/market.ts` | yes | no | no | Summarises stored market activity; read only. |
| `market_trends` | `tools/market.ts` | yes | no | no | Reads stored market trends over a window; read only. |
| `pool_search` | `tools/pool.ts` | yes | no | no | Reads group posts and cards other PropAI brokers chose to share; nothing is written and nothing is disclosed outside PropAI. |
| `raw_message_search` | `tools/rawMessages.ts` | yes | no | no | Keyword search over the tenant's stored group messages; read only. |
| `raw_message_semantic_search` | `tools/rawMessages.ts` | yes | no | yes | Sends the search text to PropAI's embedding provider and searches the resulting matches; writes nothing and sends no message. |
| `raw_message_get` | `tools/rawMessages.ts` | yes | no | no | Reads one stored message in full; read only. |
| `raw_message_whatsapp_link` | `tools/rawMessages.ts` | yes | no | no | Builds a prefilled wa.me link for the person to tap Send themselves; sends nothing. |
| `raw_message_context` | `tools/rawMessages.ts` | yes | no | no | Reads messages around one stored message; read only. |
| `saved_requirements` | `tools/requirement.ts` | yes | no | no | Lists requirements saved through the assistant; read only. |
| `requirement_search` | `tools/requirement.ts` | yes | no | no | Searches typed market requirements; read only. |
| `requirement_match` | `tools/requirement.ts` | yes | no | no | Matches a requirement against listing inventory; read only. |
| `requirement_timeline` | `tools/requirement.ts` | yes | no | no | Reads a requirement's timeline; read only. |
| `raw_post_submit` | `tools/submittedPosts.ts` | no | no | yes | Saves one pasted post in the workspace, private by default; when the broker asked for it, the same call also shares the post with other PropAI brokers. |
| `raw_post_list` | `tools/submittedPosts.ts` | yes | no | no | Lists the workspace's own submitted posts; read only. |
| `raw_post_share` | `tools/submittedPosts.ts` | no | yes | yes | Grants or withdraws other PropAI brokers' access to one submitted post; the post text itself is not edited or deleted. |
| `search (public server)` | `publicTools.ts` | yes | no | no | Searches PropAI's public shared-market listing view; read only. |
| `fetch (public server)` | `publicTools.ts` | yes | no | no | Reads one public listing by id; read only. |
| `save_client_contact (client server)` | `clientTools.ts` | no | no | no | Saves the client's own name and number for PropAI follow-up; creates one contact row and changes nothing else. |

Totals: 69 read-only tools (65 stay inside PropAI's own systems, 4 reach a model or Meta
provider); 16 tools write, of which 13 only create new records (two of those can also publish
to the shared pool when the broker explicitly agreed) and 3 change a record that already exists
(`update_inventory`, `update_requirement`, `raw_post_share`). No tool on this server deletes a
record, and no tool sends a WhatsApp message: the WhatsApp tools build a link or a draft for the
broker to send themselves.
