-- One-round-trip candidate fetch for the assistant listing search.
--
-- The route used to fan out: four typed-table selects of 250 wide rows each,
-- seven sequential raw_messages evidence batches of 100 ids, a sender-identity
-- batch and a locality lookup. Measured on the live API: ~18-19 PostgREST
-- round trips and 12.4s wall time against 0.9s of database execution, and the
-- fixed 250-row-per-table window silently truncated paging.
--
-- This returns the newest p_limit candidates for the tenant in one statement:
-- table scope, locality scope, bhk, evidence validation (group message with
-- text) and sender identity. Filters run on real columns and the row payload
-- is built only for the page that survives them, because to_jsonb(row) is
-- ~9.5KB per row (150 columns including ai_extraction and raw_payload) and
-- building it for every candidate was itself slower than the fan-out.

create or replace function public.assistant_listing_candidates(
  p_tenant uuid,
  p_limit integer default 500,
  p_tables text[] default null,
  p_bhk numeric default null,
  p_locality_labels text[] default null,
  p_locality_ids bigint[] default null,
  p_include_text boolean default false
) returns jsonb
language sql
stable
security definer
set search_path to 'public', 'pg_temp'
set statement_timeout to '20s'
as $fn$
  with cand as (
    select 'residential_rent_listings'::text as typed_table, x.id, x.created_at, x.raw_message_id,
           x.bhk, x.locality_id, x.micro_market, x.locality_raw, x.locality_resolved
      from public.residential_rent_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'residential_rent_listings' = any (p_tables))
    union all
    select 'residential_sale_listings', x.id, x.created_at, x.raw_message_id,
           x.bhk, x.locality_id, x.micro_market, x.locality_raw, x.locality_resolved
      from public.residential_sale_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'residential_sale_listings' = any (p_tables))
    union all
    select 'commercial_rent_listings', x.id, x.created_at, x.raw_message_id,
           null::numeric as bhk, x.locality_id, x.micro_market, x.locality_raw, x.locality_resolved
      from public.commercial_rent_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'commercial_rent_listings' = any (p_tables))
    union all
    select 'commercial_sale_listings', x.id, x.created_at, x.raw_message_id,
           null::numeric as bhk, x.locality_id, x.micro_market, x.locality_raw, x.locality_resolved
      from public.commercial_sale_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'commercial_sale_listings' = any (p_tables))
  ), picked as (
    select c.*
      from cand c
     where (p_bhk is null or c.bhk = p_bhk)
       and (
         (p_locality_labels is null and p_locality_ids is null)
         or (p_locality_ids is not null and c.locality_id = any (p_locality_ids))
         or (
           c.locality_id is null
           and (
             lower(btrim(coalesce(c.micro_market, ''))) = any (p_locality_labels)
             or lower(btrim(coalesce(c.locality_raw, ''))) = any (p_locality_labels)
             or lower(btrim(coalesce(c.locality_resolved, ''))) = any (p_locality_labels)
           )
         )
       )
     order by c.created_at desc, c.id desc
     limit greatest(coalesce(p_limit, 500), 1)
  ), sourced as (
    select p.*, raw.message as raw_message,
           raw.sender_jid as raw_sender_jid, raw.sender_phone as raw_sender_phone
      from picked p
      join public.raw_messages raw
        on raw.id = p.raw_message_id
       and raw.tenant_id = p_tenant
       and raw.is_group is true
       and btrim(coalesce(raw.message, '')) <> ''
  ), payload as (
    select s.*,
           coalesce(
             nullif(x.raw_payload ->> 'slice_text', ''),
             nullif(x.raw_payload ->> 'full_text', ''),
             s.raw_message
           ) as slice_text,
           to_jsonb(x) as row
      from sourced s
      join public.residential_rent_listings x
        on s.typed_table = 'residential_rent_listings' and x.id = s.id
    union all
    select s.*,
           coalesce(
             nullif(x.raw_payload ->> 'slice_text', ''),
             nullif(x.raw_payload ->> 'full_text', ''),
             s.raw_message
           ),
           to_jsonb(x)
      from sourced s
      join public.residential_sale_listings x
        on s.typed_table = 'residential_sale_listings' and x.id = s.id
    union all
    select s.*,
           coalesce(
             nullif(x.raw_payload ->> 'slice_text', ''),
             nullif(x.raw_payload ->> 'full_text', ''),
             s.raw_message
           ),
           to_jsonb(x)
      from sourced s
      join public.commercial_rent_listings x
        on s.typed_table = 'commercial_rent_listings' and x.id = s.id
    union all
    select s.*,
           coalesce(
             nullif(x.raw_payload ->> 'slice_text', ''),
             nullif(x.raw_payload ->> 'full_text', ''),
             s.raw_message
           ),
           to_jsonb(x)
      from sourced s
      join public.commercial_sale_listings x
        on s.typed_table = 'commercial_sale_listings' and x.id = s.id
  )
  select coalesce(
           jsonb_agg(
             jsonb_build_object(
               '_typed_table', p.typed_table,
               'id', p.id,
               'raw_message_id', p.raw_message_id,
               'tenant_id', p_tenant,
               'source_sender_jid', coalesce(p.raw_sender_jid, ''),
               'source_sender_phone', coalesce(p.raw_sender_phone, ''),
               'listing_index', p.row -> 'listing_index',
               'building_name', p.row -> 'building_name',
               'micro_market', p.row -> 'micro_market',
               'location_raw', p.row -> 'location_raw',
               'landmark_name', p.row -> 'landmark_name',
               'message_type', p.row -> 'message_type',
               'intent', p.row -> 'intent',
               'transaction_type', p.row -> 'transaction_type',
               'asset_type', p.row -> 'asset_type',
               'bhk', p.row -> 'bhk'
             )
             || jsonb_build_object(
               'bhk_options', p.row -> 'bhk_options',
               'area_sqft', p.row -> 'area_sqft',
               'carpet_area_sqft', p.row -> 'carpet_area_sqft',
               'area_min_sqft', p.row -> 'area_min_sqft',
               'area_max_sqft', p.row -> 'area_max_sqft',
               'carpet_area_min_sqft', p.row -> 'carpet_area_min_sqft',
               'carpet_area_max_sqft', p.row -> 'carpet_area_max_sqft',
               'price', p.row -> 'price',
               'price_unit', p.row -> 'price_unit',
               'price_per_sqft', p.row -> 'price_per_sqft',
               'price_raw_text', p.row -> 'price_raw_text',
               'monthly_rent', p.row -> 'monthly_rent',
               'rent_per_sqft', p.row -> 'rent_per_sqft',
               'total_asking_price', p.row -> 'total_asking_price',
               'budget_max', p.row -> 'budget_max',
               'furnishing', p.row -> 'furnishing'
             )
             || jsonb_build_object(
               'furnishing_status', p.row -> 'furnishing_status',
               'furnishing_preference', p.row -> 'furnishing_preference',
               'fitout_status', p.row -> 'fitout_status',
               'fitout_preference', p.row -> 'fitout_preference',
               'floor_range', p.row -> 'floor_range',
               'car_parking_count', p.row -> 'car_parking_count',
               'configuration', p.row -> 'configuration',
               'configuration_type', p.row -> 'configuration_type',
               'broker_name', p.row -> 'broker_name',
               'broker_phone', p.row -> 'broker_phone',
               'group_name', p.row -> 'group_name',
               'source_schema', p.row -> 'source_schema',
               'summary_title', p.row -> 'summary_title',
               'source_notes', p.row -> 'source_notes',
               'property_type', p.row -> 'property_type',
               'commercial_use_type', p.row -> 'commercial_use_type'
             )
             || jsonb_build_object(
               'locality_id', p.row -> 'locality_id',
               'locality_raw', p.row -> 'locality_raw',
               'locality_resolved', p.row -> 'locality_resolved',
               'locality_sub_locality', p.row -> 'locality_sub_locality',
               'locality_parent_locality', p.row -> 'locality_parent_locality',
               'locality_canonical_locality', p.row -> 'locality_canonical_locality',
               'locality_match_status', p.row -> 'locality_match_status',
               'extraction_confidence', p.row -> 'extraction_confidence',
               'needs_review', p.row -> 'needs_review',
               'created_at', p.row -> 'created_at',
               'updated_at', p.row -> 'updated_at',
               'last_seen', p.row -> 'last_seen',
               'last_seen_at', p.row -> 'last_seen_at',
               'expires_at', p.row -> 'expires_at',
               'first_seen', p.row -> 'first_seen',
               'observation_count', p.row -> 'observation_count'
             )
             || jsonb_build_object(
               'deal_tags', p.row -> 'deal_tags',
               'developer', p.row -> 'developer',
               'orientation', p.row -> 'orientation',
               'listing_source', p.row -> 'listing_source'
             )
             || case
                  when p_include_text then jsonb_build_object(
                    'source_message', p.slice_text,
                    'source_slice_text', p.slice_text,
                    'raw_payload', jsonb_build_object('slice_text', p.slice_text)
                  )
                  else '{}'::jsonb
                end
             order by p.created_at desc, p.id desc
           ),
           '[]'::jsonb
         )
    from payload p;
$fn$;

revoke all on function public.assistant_listing_candidates(uuid, integer, text[], numeric, text[], bigint[], boolean) from public, anon, authenticated;
grant execute on function public.assistant_listing_candidates(uuid, integer, text[], numeric, text[], bigint[], boolean) to service_role;
notify pgrst, 'reload schema';
