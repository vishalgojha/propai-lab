-- Multi-word search: every term must appear, instead of one literal string.
--
-- The old filter matched the whole q as ONE case-insensitive substring, so a
-- connected assistant searching "unfurnished bandra" got zero rows even though
-- the workspace holds 1,301 messages containing both words, and
-- "2 bhk bandra west" got zero against 5,388. A clean zero on a real query is
-- the worst answer this endpoint can give: the assistant reports "no
-- inventory" with confidence.
--
-- q is now split by the route into terms and passed as p_terms. A row matches
-- when EVERY term appears somewhere in the message, sender, sender phone or
-- group name. A quoted phrase ("gokul residency") arrives as one term and stays
-- an adjacency match.
--
-- p_terms defaults to null, and when it is null the function behaves exactly as
-- before (whole-string p_term match), so a caller that sends the old argument
-- set keeps the old semantics.
--
-- Filters, columns, ordering (timestamp desc, id desc), the keyset parameters,
-- the limit clamp and the offset semantics are unchanged.

drop function if exists public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint
);

create or replace function public.external_raw_message_search(
  p_tenant_id uuid,
  p_term text default '',
  p_since timestamptz default (now() - interval '30 days'),
  p_until timestamptz default now(),
  p_limit integer default 25,
  p_offset integer default 0,
  p_after_at timestamptz default null,
  p_after_id bigint default null,
  p_terms text[] default null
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
      -- Legacy whole-string match, used only when no term array is supplied.
      and (
        p_terms is not null
        or coalesce(p_term, '') = ''
        or r.message ilike '%' || p_term || '%'
        or r.sender ilike '%' || p_term || '%'
        or r.sender_phone ilike '%' || p_term || '%'
        or r.group_name ilike '%' || p_term || '%'
      )
      -- Every supplied term must appear somewhere in the row.
      and (
        p_terms is null
        or coalesce(array_length(p_terms, 1), 0) = 0
        or not exists (
          select 1
          from unnest(p_terms) as term(value)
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
  select m.id, m.group_name, m.sender, m.sender_jid, m.sender_phone,
         m.message, m.message_type, m."timestamp", m.source, m.is_group,
         m.processed
  from matched m
  order by m."timestamp" desc, m.id desc
  limit least(greatest(coalesce(p_limit, 25), 1), 101)
  offset greatest(coalesce(p_offset, 0), 0);
$$;

revoke all on function public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint, text[]
) from public, anon, authenticated;
grant execute on function public.external_raw_message_search(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint, text[]
) to service_role;
