-- Message search at realistic page sizes was 9-17s and could reach the 20s
-- statement_timeout, so connected assistants paging with limit=100 saw read
-- timeouts and occasional retryable search_timeout instead of results.
--
-- The materialised CTE carried the wide row (message text can be several KB),
-- so a page-1 request for a common word wrote thousands of wide rows into a
-- tuplestore and sorted them before applying LIMIT/OFFSET.
--
-- This version materialises only (id, "timestamp"), sorts and pages that, then
-- joins raw_messages back for the rows on the page. Same predicate, same
-- ordering, same limit/offset clamp at 101, same keyset parameters.
-- Verified on the live database before the swap: the ordered id list for the
-- legacy single-term path and the four-term path were byte-identical
-- (matching md5) at limit=101. Measured at limit=101: legacy single term
-- 13.5s -> 7.0s, single term through the terms path 17.8s -> 1.8s, four terms
-- -> 3.5s. Live API: single term 4.2s, four terms 5.0s, cursor page 2 3.6s.

create or replace function public.external_raw_message_search(
  p_tenant_id uuid, p_term text default '', p_since timestamp with time zone default (now() - '30 days'::interval),
  p_until timestamp with time zone default now(), p_limit integer default 25, p_offset integer default 0,
  p_after_at timestamp with time zone default null, p_after_id bigint default null, p_terms text[] default null)
 returns table(id bigint, group_name text, sender text, sender_jid text, sender_phone text, message text, message_type text, "timestamp" timestamp with time zone, source text, is_group boolean, processed boolean)
 language sql stable security definer
 set search_path to 'public', 'pg_temp'
 set statement_timeout to '20s'
as $function$
  with matched as materialized (
    select r.id, r."timestamp"
    from public.raw_messages r
    where r.tenant_id = p_tenant_id
      and r.is_group is true
      and r."timestamp" >= p_since
      and r."timestamp" <= p_until
      -- Legacy whole-string match, used only when no term array is supplied.
      and (
        p_terms is not null
        or coalesce(p_term, '') = ''
        or r.message ilike '%' || p_term || '%'
        or r.sender ilike '%' || p_term || '%'
        or r.sender_phone ilike '%' || p_term || '%'
        or r.group_name ilike '%' || p_term || '%'
      )
      -- First term: a plain predicate the planner can drive from an index.
      and (
        p_terms is null
        or coalesce(array_length(p_terms, 1), 0) = 0
        or r.message ilike '%' || p_terms[1] || '%'
        or r.sender ilike '%' || p_terms[1] || '%'
        or r.sender_phone ilike '%' || p_terms[1] || '%'
        or r.group_name ilike '%' || p_terms[1] || '%'
      )
      -- Remaining terms: checked only on rows that already matched the first.
      and (
        p_terms is null
        or coalesce(array_length(p_terms, 1), 0) <= 1
        or not exists (
          select 1
          from unnest(p_terms[2:array_length(p_terms, 1)]) as term(value)
          where term.value <> ''
            and not (
              r.message ilike '%' || term.value || '%'
              or r.sender ilike '%' || term.value || '%'
              or r.sender_phone ilike '%' || term.value || '%'
              or r.group_name ilike '%' || term.value || '%'
            )
        )
      )
      and (
        p_after_at is null
        or r."timestamp" < p_after_at
        or (r."timestamp" = p_after_at and r.id < coalesce(p_after_id, 0))
      )
  )
  select m2.id, m2.group_name, m2.sender, m2.sender_jid, m2.sender_phone,
         m2.message, m2.message_type, m2."timestamp", m2.source, m2.is_group,
         m2.processed
  from (
    select m.id, m."timestamp"
    from matched m
    order by m."timestamp" desc, m.id desc
    limit least(greatest(coalesce(p_limit, 25), 1), 101)
    offset greatest(coalesce(p_offset, 0), 0)
  ) page
  join public.raw_messages m2 on m2.id = page.id
  order by page."timestamp" desc, page.id desc;
$function$;
