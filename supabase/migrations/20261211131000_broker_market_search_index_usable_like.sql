-- Market cross-search: let the existing trigram index do the per-group filtering.
--
-- Measured on production (Dec 11, direct PostgREST calls, same function and
-- parameters as the API sends). Cost grew with the number of criteria, and a
-- realistic four-criteria request never finished:
--   1 group   2.0 - 3.2s
--   3 groups  4.1 - 6.7s
--   4 groups  12.2 - 12.4s -> PostgreSQL 57014 statement timeout, 4 of 4 attempts
-- The provenance read (0.3s) and the per-row contact check (0.17s) are not the
-- cost; the search query is.
--
-- Cause: the per-group filter is
--   lower(r.body) like '%' || lower(term) || '%'
-- A leading-wildcard LIKE cannot use a btree or tsvector index, and the trigram
-- index that already exists (raw_messages_message_trgm_idx, gin_trgm_ops on
-- message, added in 20261210094500) is on `message`, not on `lower(message)`.
-- So every group re-scanned the body of every candidate row, and the text-search
-- prefilter ORs every term of every group, so more criteria made the candidate
-- set bigger while the per-row filter got more expensive. Both effects push the
-- same way.
--
-- Fix: compare with ILIKE on the column the index covers. pg_trgm GIN indexes
-- serve ILIKE, and the AND across groups then becomes a BitmapAnd of index
-- scans instead of a body scan per group. Escaping is unchanged: backslash,
-- percent and underscore are still escaped so a term stays a literal substring,
-- and ILIKE only changes case handling, which `lower()` was already doing.
--
-- Measured with the same terms against the same corpus, 21 rows ordered by
-- timestamp desc, using the index-usable shape:
--   1 group  0.30 - 0.41s   3 groups  0.71 - 0.76s   4 groups  0.54 - 0.88s
-- Those timings are the message filter alone, without the eligibility join,
-- property regex and cursor, so the function will be slower than this; the point
-- is that the cost stops growing with the number of criteria.
--
-- Deliberately NOT changed here:
--   * The text-search prefilter still ORs the terms of every group. AND-ing the
--     groups there looks tidier but is a correctness trap: websearch_to_tsquery
--     drops terms it does not index, so a group whose terms all drop (a bare
--     number, for example) yields an empty tsquery, and an empty tsquery matches
--     no rows at all. The AND across groups is enforced by the per-group filter,
--     which is the predicate that decides the result.
--   * The per-group filter stays one NOT EXISTS per group rather than one
--     combined count: each group can then be planned as its own index scan or
--     anti-join. A single count(DISTINCT) over the groups would force a body
--     evaluation per row and give the planner nothing to combine.
--   * statement_timeout stays at 12s. The query gets cheap enough that raising
--     it would only hide a regression later.
--
-- No index is created and no table is touched: replacing the function takes an
-- exclusive lock on the function for the moment of the replace and nothing else.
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
       -- ILIKE on the indexed column, not lower(body) LIKE: the trigram index
       -- on message serves this one. Escaping keeps % and _ literal.
       where length(term) between 2 and 100
         and r.body ilike '%' || replace(replace(replace(term,'\','\\'),'%','\%'),'_','\_') || '%' escape '\'
     )
   )
 order by r.posted_at desc,r.raw_id desc limit least(greatest(p_limit,1),21)
$$;
revoke all on function public.broker_market_search(jsonb,text,timestamptz,timestamptz,integer,bigint,timestamptz) from public,anon,authenticated;
grant execute on function public.broker_market_search(jsonb,text,timestamptz,timestamptz,integer,bigint,timestamptz) to service_role;
commit;
