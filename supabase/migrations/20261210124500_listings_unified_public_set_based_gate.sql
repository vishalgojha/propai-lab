-- The public listing feed was timing out: listings_unified_public evaluated
-- raw_message_has_public_group_source() once per legacy row per card type
-- (~4,400 SECURITY DEFINER calls of a 4-table join), which cost ~5s for 1,107
-- rows and pushed GET /api/public/v1/listings/search and
-- GET /api/external/v1/listings/search past PostgREST's 8s statement_timeout
-- (HTTP 503 "canceling statement due to statement timeout").
--
-- This rewrite keeps the identical publication gate but evaluates it once as a
-- set (candidate -> eligible_raw -> gate) instead of per row. Verified on the
-- live database before the swap: the (card_type, id) set was byte-identical
-- (1,107 rows, zero rows only-before, zero rows only-after) and the paged feed
-- query dropped from ~5.1s to ~0.9s.
--
-- This is also the first migration in the repo that records the moderation /
-- price-suppression join that was applied to the live view by hand earlier.
create or replace view public.listings_unified_public as
with candidate as materialized (
  select 'residential_sale'::text as card_type, r.id as listing_id, r.raw_message_id
    from public.residential_sale_listings r
   where r.visibility = 'shared_market' and r.raw_message_id is not null
  union all
  select 'residential_rent', r.id, r.raw_message_id
    from public.residential_rent_listings r
   where r.visibility = 'shared_market' and r.raw_message_id is not null
  union all
  select 'commercial_sale', r.id, r.raw_message_id
    from public.commercial_sale_listings r
   where r.visibility = 'shared_market' and r.raw_message_id is not null
  union all
  select 'commercial_rent', r.id, r.raw_message_id
    from public.commercial_rent_listings r
   where r.visibility = 'shared_market' and r.raw_message_id is not null
), eligible_raw as materialized (
  select distinct raw.id as raw_message_id
    from public.raw_messages raw
    join (select distinct raw_message_id from candidate) cand on cand.raw_message_id = raw.id
    join public.organization_group_connections group_source
      on group_source.organization_id = raw.tenant_id
     and (group_source.group_jid = coalesce(raw.raw_payload #>> '{data,key,remoteJid}', raw.raw_payload #>> '{key,remoteJid}', raw.raw_payload ->> 'remoteJid', '')
          or group_source.group_name = coalesce(raw.group_name, ''))
    join public.public_market_publication_allowlist publication
      on publication.tenant_id = raw.tenant_id
     and publication.whatsapp_connection_id = group_source.whatsapp_connection_id
     and publication.enabled = true
   where raw.is_group = true
     and group_source.is_active = true
     and group_source.opted_out = false
     and group_source.public_market_source = true
     and not exists (select 1 from public.public_market_publication_denylist d where d.raw_message_id = raw.id)
), gate as materialized (
  select cand.card_type, cand.listing_id
    from candidate cand
    join eligible_raw e on e.raw_message_id = cand.raw_message_id
)
SELECT l.card_type,
    l.id,
    l.building_name,
    l.micro_market,
    l.bhk,
    l.area_sqft,
        CASE
            WHEN m.price_suppressed THEN NULL::numeric
            ELSE l.price
        END AS price,
    l.price_unit,
    l.price_model,
        CASE
            WHEN m.price_suppressed THEN NULL::numeric
            ELSE l.price_per_sqft
        END AS price_per_sqft,
    l.price_raw_text,
    l.price_qualifier,
    l.furnishing,
    l.furnishing_status,
    l.fitout_status,
    l.floor_description,
    l.view,
    l.property_view,
    l.location_label,
    l.locality_raw,
    l.locality_resolved,
    l.locality_confidence,
    l.landmark_name,
    l.street_name,
    l.summary_title,
    l.deal_tags,
    l.additional_charges,
    l.needs_review,
    l.created_at,
    l.updated_at,
    l.first_seen,
    l.last_seen,
    l.observation_count,
    l.group_count,
    l.representative_listing_index,
    l.canonical_micro_market_slug,
    l.source_fingerprint,
    l.asset_type,
    l.property_type,
    l.intent,
    l.transaction_type,
    l.transaction_nature,
    NULL::bigint AS broker_id,
    l.fingerprint,
    l.developer,
    l.orientation,
    l.listing_source,
    l.location_raw,
    l.opportunity_key,
    NULL::text AS broker_name  FROM listings_unified_public_legacy l
     LEFT JOIN public_listing_moderation m ON m.card_type = l.card_type AND m.listing_id = l.id
  WHERE m.hidden IS NOT TRUE
    AND EXISTS (SELECT 1 FROM gate g WHERE g.card_type = l.card_type AND g.listing_id = l.id);

grant select on public.listings_unified_public to anon, authenticated;
notify pgrst, 'reload schema';
