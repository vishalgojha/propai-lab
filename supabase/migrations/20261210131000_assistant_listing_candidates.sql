-- One-round-trip candidate fetch for the assistant listing search.
--
-- The route used to fan out: four typed-table selects of 250 wide rows each,
-- seven sequential raw_messages evidence batches of 100 ids, a sender-identity
-- batch and a locality lookup. Measured on the live API that was ~18-19
-- PostgREST round trips and 12.4s wall time against 0.9s of database execution
-- time, and the fixed 250-row-per-table window silently truncated paging.
--
-- This function does the same work in one statement: tenant + table scope,
-- locality scope, bhk, evidence validation (group message with text) and
-- sender identity, returning every candidate row for the tenant ordered by
-- created_at desc. No candidate window, so paging is exhaustive.
--
-- The Python side keeps its search, budget, dedup, ordering and pagination
-- rules unchanged; only the fetch moves.

create or replace function public.assistant_listing_candidates(
  p_tenant uuid,
  p_tables text[] default null,
  p_bhk numeric default null,
  p_locality_labels text[] default null,
  p_locality_ids bigint[] default null
) returns jsonb
language sql
stable
security definer
set search_path to 'public', 'pg_temp'
set statement_timeout to '20s'
as $fn$
  with cand as (
    select 'residential_rent_listings'::text as typed_table, to_jsonb(x) as row
      from public.residential_rent_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'residential_rent_listings' = any (p_tables))
    union all
    select 'residential_sale_listings', to_jsonb(x)
      from public.residential_sale_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'residential_sale_listings' = any (p_tables))
    union all
    select 'commercial_rent_listings', to_jsonb(x)
      from public.commercial_rent_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'commercial_rent_listings' = any (p_tables))
    union all
    select 'commercial_sale_listings', to_jsonb(x)
      from public.commercial_sale_listings x
     where x.tenant_id = p_tenant
       and (p_tables is null or 'commercial_sale_listings' = any (p_tables))
  ), filtered as (
    select c.typed_table, c.row
      from cand c
     where (p_bhk is null or (c.row ->> 'bhk')::numeric = p_bhk)
       and (
         (p_locality_labels is null and p_locality_ids is null)
         or (p_locality_ids is not null and (c.row ->> 'locality_id')::bigint = any (p_locality_ids))
         or (
           (c.row ->> 'locality_id') is null
           and (
             lower(btrim(coalesce(c.row ->> 'micro_market', ''))) = any (p_locality_labels)
             or lower(btrim(coalesce(c.row ->> 'locality_raw', ''))) = any (p_locality_labels)
             or lower(btrim(coalesce(c.row ->> 'locality_resolved', ''))) = any (p_locality_labels)
           )
         )
       )
  ), sourced as (
    select f.typed_table,
           f.row,
           raw.message as raw_message,
           raw.sender_jid as raw_sender_jid,
           raw.sender_phone as raw_sender_phone,
           coalesce(
             nullif(f.row -> 'raw_payload' ->> 'slice_text', ''),
             nullif(f.row -> 'raw_payload' ->> 'full_text', ''),
             raw.message
           ) as slice_text
      from filtered f
      join public.raw_messages raw
        on raw.id = (f.row ->> 'raw_message_id')::bigint
       and raw.tenant_id = p_tenant
       and raw.is_group is true
       and btrim(coalesce(raw.message, '')) <> ''
  )
  select coalesce(
           jsonb_agg(
             (s.row - 'raw_payload' - 'ai_extraction' - 'validation_flags')
             || jsonb_build_object(
                  '_typed_table', s.typed_table,
                  'source_sender_jid', coalesce(s.raw_sender_jid, ''),
                  'source_sender_phone', coalesce(s.raw_sender_phone, ''),
                  'source_message', s.slice_text,
                  'source_slice_text', s.slice_text
                )
             order by (s.row ->> 'created_at') desc, (s.row ->> 'id') desc
           ),
           '[]'::jsonb
         )
    from sourced s;
$fn$;

revoke all on function public.assistant_listing_candidates(uuid, text[], numeric, text[], bigint[]) from public, anon, authenticated;
grant execute on function public.assistant_listing_candidates(uuid, text[], numeric, text[], bigint[]) to service_role;
notify pgrst, 'reload schema';
