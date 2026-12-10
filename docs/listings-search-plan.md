# Listings search: what is left, and in what order

Written 10 Dec 2026, after the candidate-RPC attempt was reverted. This note is
the plan, not a promise of dates. The old path stays behind the existing
fallback until the new one has served clean.

## Where it stands

- `GET /api/external/v1/listings/search` for this workspace takes **13.07s** at
  offset 0, measured after the revert (`3e8ec4ff`). Offsets 50 and 100 were
  13s-class in the same session.
- An all-rows candidate RPC (`assistant_listing_candidates`) landed at
  **3.0-3.6s** and was reverted for two reasons: it missed the 3s bar, and its
  projection diverged on 2-3 rent prices because the page payload dropped
  `raw_payload.full_text`, which the legacy projection reads to repair rent.
  Row parity at offsets 0/50/100 was otherwise exact, superset count zero.
- Already live and unchanged by this plan: the set-based publication gate
  (`listings_unified_public`, view 5.1s to 0.9s), typed errors with
  `search_timeout`, `next_cursor` beside `next_offset`, and word-tokenised
  message search with narrow materialisation.

## Order of work

1. **Carry `full_text` in the page payload and move the rent repair into SQL.**
   The faster path has to return the same rent price the slow one does. Doing
   the repair inside the query keeps one source of truth instead of
   re-implementing the repair in Python and letting the two drift. Without this,
   no faster path ships, whatever its latency.

2. **Filter before the `raw_messages` join.** The join currently runs before the
   predicates that throw most rows away, which costs about **0.5s** of the page.
   Filtering first measured about **0.2s** on the same page. Small, but it is on
   every page.

3. **Batch the route-level round trips.** A single page makes 18-19 round trips
   and spends about **0.9s** in the database before the search query itself:
   auth key lookup, `last_used_at` update, organization lookup, usage insert,
   and the per-page queries. Either fold them into one statement per concern or
   drop `last_used_at` from the read path (write it asynchronously, or on a
   timer) and keep it off the hot path.

4. **Measure where the 250-row-per-table window actually starts truncating.**
   The window is the reason paging is not exhaustive. Parity held at offsets
   0/50/100 for this workspace, but the depth at which the candidate set runs
   out is unmeasured, so the safe offset limit cannot be stated yet. Measure it
   per table (residential_rent, residential_sale, commercial_rent,
   commercial_sale), then document the limit and keep the wording in the
   contract, `/docs` and the `search-brief` prompt honest about it.

## Rules this work runs under

- Row parity first: every id the old path returns at offsets 0, 50 and 100 is
  present in the new one, and shared rows have identical field values,
  including rent price.
- Under **3s** at offsets 0, 50 and 100, or it does not ship. A marginal win
  over 13s is worse than a known slow endpoint.
- No change to search result semantics, consent or sharing rules,
  contact-reveal limits, envelope keys, or offset paging. New fields additive
  only, and a cursor sits beside offset, not instead of it.
- No change to the capture service or ingestion behaviour.
- Paging past the candidate window stays a known correctness limit. Say so in
  the docs and prompts rather than letting a short page read as "no inventory".
