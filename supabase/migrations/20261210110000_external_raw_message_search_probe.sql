-- Fix the page probe at the maximum page size.
--
-- The route asks the function for limit+1 rows to learn whether another page
-- exists. The function clamped that request to 100, so a caller asking for the
-- documented maximum of 100 rows always got 100 back with has_more=false -
-- even with 84,719 rows in the window. That is the exact failure mode this
-- work exists to remove: a sweep that looks complete because the last page
-- said there was nothing more.
--
-- The clamp now allows 101 (one row of headroom for the probe). Every other
-- value, every filter, the ordering and the offset semantics are unchanged.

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
  limit least(greatest(coalesce(p_limit, 25), 1), 101)
  offset greatest(coalesce(p_offset, 0), 0);
$$;

revoke all on function public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint
) from public, anon, authenticated;
grant execute on function public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint
) to service_role;
