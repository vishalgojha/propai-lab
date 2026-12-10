-- Stable, resumable paging for GET /api/external/v1/messages/search.
--
-- Two defects this closes:
--
-- 1. The order was `timestamp desc` with no tiebreaker. Two messages that share
--    a timestamp can come back in either order, so offset paging could repeat a
--    row on one page and skip it on the next. Ordering is now
--    (timestamp desc, id desc), which is total and stable.
--
-- 2. A sweep could not resume a term: offset is only a position in a result set
--    that shifts as new messages arrive. The optional (p_after_at, p_after_id)
--    pair is a keyset on the same ordering, so the next page starts exactly
--    after the last row the caller saw.
--
-- Filters, columns, ordering direction, limit and offset semantics are
-- unchanged. The two new parameters default to null, so a caller that still
-- sends only the six original arguments gets exactly the old behaviour plus the
-- deterministic tiebreaker.

drop function if exists public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer
);

create or replace function public.external_raw_message_search(
  p_tenant_id uuid,
  p_term text default '',
  p_since timestamptz default (now() - interval '30 days'),
  p_until timestamptz default now(),
  p_limit integer default 25,
  p_offset integer default 0,
  p_after_at timestamptz default null,
  p_after_id bigint default null
)
returns table (
  id bigint,
  group_name text,
  sender text,
  sender_jid text,
  sender_phone text,
  message text,
  message_type text,
  "timestamp" timestamptz,
  source text,
  is_group boolean,
  processed boolean
)
language sql
stable
security definer
set search_path = public, pg_temp
set statement_timeout = '20s'
as $$
  with matched as materialized (
    select r.id, r.group_name, r.sender, r.sender_jid, r.sender_phone,
           r.message, r.message_type, r."timestamp", r.source, r.is_group,
           r.processed
    from public.raw_messages r
    where r.tenant_id = p_tenant_id
      and r.is_group is true
      and r."timestamp" >= p_since
      and r."timestamp" <= p_until
      and (
        coalesce(p_term, '') = ''
        or r.message ilike '%' || p_term || '%'
        or r.sender ilike '%' || p_term || '%'
        or r.sender_phone ilike '%' || p_term || '%'
        or r.group_name ilike '%' || p_term || '%'
      )
      and (
        p_after_at is null
        or r."timestamp" < p_after_at
        or (r."timestamp" = p_after_at and r.id < coalesce(p_after_id, 0))
      )
  )
  select m.id, m.group_name, m.sender, m.sender_jid, m.sender_phone,
         m.message, m.message_type, m."timestamp", m.source, m.is_group,
         m.processed
  from matched m
  order by m."timestamp" desc, m.id desc
  limit least(greatest(coalesce(p_limit, 25), 1), 100)
  offset greatest(coalesce(p_offset, 0), 0);
$$;

revoke all on function public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint
) from public, anon, authenticated;
grant execute on function public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint
) to service_role;
