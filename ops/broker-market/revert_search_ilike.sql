-- One-statement reverse for 20261211131000_broker_market_search_index_usable_like.sql.
--
-- Run this whole file in the Supabase SQL editor to put the market search back
-- exactly as it was before the ILIKE change. It restores the definition from
-- 20261119090000_broker_property_cross_search.sql, with the statement_timeout
-- that 20261210093500 already set. Nothing else in that migration is touched:
-- no index, no table, no data.
--
-- Measured when the ILIKE version was live (2026-12-12, one criterion / four
-- criteria / rare term): 7.5s / 86.4s / 72.9s. Before it: 14.1s / 81.0s / 68.8s.
begin;
set local lock_timeout = '2s';

create or replace function public.broker_market_search(
 p_terms jsonb, p_property_pattern text, p_since timestamptz, p_until timestamptz,
 p_limit integer default 11, p_last_id bigint default null, p_last_at timestamptz default null
) returns table(raw_id bigint, body text, posted_at timestamptz,sender_phone text,sender_jid text)
language sql stable security definer set search_path=public,pg_temp set statement_timeout='12s'
as $$
 select r.raw_id, r.body, r.posted_at,r.sender_phone,r.sender_jid from public.broker_market_eligible_source_rows r
 where p_limit between 1 and 21
   and p_since >= p_until - interval '90 days' and p_until >= p_since
   and jsonb_typeof(p_terms) = 'array' and jsonb_array_length(p_terms) between 1 and 5
   and r.posted_at >= p_since and r.posted_at <= p_until
   and (p_last_id is null or (r.posted_at,r.raw_id) < (p_last_at,p_last_id))
   and to_tsvector('english',r.body) @@ websearch_to_tsquery('english',
     (select string_agg('"' || replace(term,'"','') || '"',' OR ')
      from jsonb_array_elements(p_terms) term_group, jsonb_array_elements_text(term_group) term))
   and r.body ~* p_property_pattern
   and not exists (
     select 1 from jsonb_array_elements(p_terms) term_group
     where not exists (
       select 1 from jsonb_array_elements_text(term_group) term
       where length(term) between 2 and 100 and lower(r.body) like '%' || replace(replace(replace(lower(term),'\','\\'),'%','\%'),'_','\_') || '%' escape '\'
     )
   )
 order by r.posted_at desc,r.raw_id desc limit least(greatest(p_limit,1),21)
$$;
revoke all on function public.broker_market_search(jsonb,text,timestamptz,timestamptz,integer,bigint,timestamptz) from public,anon,authenticated;
grant execute on function public.broker_market_search(jsonb,text,timestamptz,timestamptz,integer,bigint,timestamptz) to service_role;
commit;
