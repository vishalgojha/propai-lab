-- Raw message search for external agents, as a database function.
--
-- GET /api/external/v1/messages/search used to build its query with the
-- PostgREST builder. That shape depends on how many columns the OR covers:
-- while sender_phone had no trigram index the planner fell back to the
-- tenant index and filtered every row (10.7s for a rare term), and PostgREST's
-- role (authenticator) has statement_timeout 8s, so the request came back to
-- the caller as a 500 with the upstream URL in the body. A common term with a
-- wide window still failed the same way even after all four trigram indexes
-- were in place, because the ordered scan it picks has to walk the window.
--
-- This function evaluates the filter first (MATERIALIZED) and orders the
-- matched rows after, so the cost tracks the size of the match set instead of
-- the size of the table, and it carries its own statement_timeout so the
-- caller's role setting cannot cut it short.
--
-- Same filters, same columns, same ordering, same limit/offset semantics as
-- the route it replaces.

create or replace function public.external_raw_message_search(
  p_tenant_id uuid,
  p_term text default '',
  p_since timestamptz default (now() - interval '30 days'),
  p_until timestamptz default now(),
  p_limit integer default 25,
  p_offset integer default 0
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
  )
  select m.id, m.group_name, m.sender, m.sender_jid, m.sender_phone,
         m.message, m.message_type, m."timestamp", m.source, m.is_group,
         m.processed
  from matched m
  order by m."timestamp" desc
  limit least(greatest(coalesce(p_limit, 25), 1), 100)
  offset greatest(coalesce(p_offset, 0), 0);
$$;

revoke all on function public.external_raw_message_search(uuid, text, timestamptz, timestamptz, integer, integer) from public, anon, authenticated;
grant execute on function public.external_raw_message_search(uuid, text, timestamptz, timestamptz, integer, integer) to service_role;
