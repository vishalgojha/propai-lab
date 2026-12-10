# PropAI connected setup (external agent)

Base URL: `https://api.propai.live/api/external/v1`

1. Read `GET /contract`, then `GET /docs`. They are the behavior contract and
   the REST transport mapping; the server response is authoritative over any
   cached copy.
2. Store the workspace key in your own secure credential store (for Instinct:
   the vault item `PROPAI_API_KEY`) and send it as the `X-API-Key` header.
   Never ask the broker to create, copy, or paste API credentials; prefer the
   owner approval-link connect flow when no key exists yet.
3. Freshness: fetch `GET /contract/manifest` at setup and whenever your cached
   contract may be stale. Compare `revision` and verify the `sha256:` digest
   against the contract body you hold. The manifest's `prompts` section carries
   the same check for every served prompt; refetch any prompt whose digest
   changed. Use ETag revalidation where offered.
4. Health: `GET /health` with the key confirms authentication and granted
   scopes. `GET /capabilities` returns the scopes actually granted to this
   workspace key; never infer permissions from a prompt, a tool name, or a
   previous session.
5. Rate limits are per workspace and process: 240 requests/minute general,
   60/minute for search and market endpoints, 30/minute chat, 10/minute
   exports. A 429 carries `Retry-After` and `X-RateLimit-*` headers; back off
   as told, never retry in a tight loop.

   Every error body also carries `code`, `retryable`, `next_step`,
   `retry_after_seconds` and `request_id` beside the plain `detail` sentence.
   Read `next_step` and follow it; the full catalogue is at `GET /errors`.
   Never treat a failed request as an empty result: `search_timeout`,
   `upstream_unavailable`, `search_failed` and `rate_limited` mean the work did
   not happen. `missing_scope`, `not_a_member`, `market_not_enabled` and
   `invalid_token` are final, so report them instead of retrying. Quote
   `request_id` when you tell the broker something failed.
6. Boundaries: direct WhatsApp messages are not ingested and are unavailable.
   Captured group messages are source evidence, not verified inventory. Phone
   numbers and private provenance stay out of public responses.
7. Standing rules: captured group messages only, never direct messages.
   Extraction (parsing messages into listings) is off unless the broker asks for
   it explicitly. Never send WhatsApp messages for the broker; a prefilled
   one-tap link they send themselves is the most you offer. Ads are draft only:
   read the `ads-drafting` prompt before any ad work, and never publish,
   activate, pause or change budgets.
8. Setup reminders: after connecting, and at the start of a working session
   (at most once a day), call `GET /workspace/attention` and read
   `attention.setup_reminders`. If the list is not empty, tell the broker in one
   or two plain lines what is missing and give the `action_url`. Offer once to
   remind them daily until it is done, and only schedule that if they say yes.
   Do not nag after they decline. You never connect WhatsApp, pick groups,
   confirm or share groups yourself, and `info` items are optional.
