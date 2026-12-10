-- Multi-term search, index-friendly shape.
--
-- The first multi-term version required every term through a single
-- NOT EXISTS over unnest(p_terms). That shape cannot use the trigram indexes,
-- so the planner walked the whole 90-day window and evaluated every term on
-- every row. Measured through a prepared statement (how PostgREST calls it) on
-- this workspace, 90-day window, 84,719 rows:
--
--   one term  ['unfurnished']              17.0s  -> 2.6s
--   two terms ['unfurnished','bandra']      7.1s  -> 2.0s
--   four terms ['2','bhk','bandra','west']  2.0s  -> 2.0s
--
-- The first term is now a plain, index-usable predicate and only the remaining
-- terms are checked per candidate row, so the scan starts from the trigram
-- index instead of from the whole window. Semantics are identical: every term
-- must still appear, a quoted phrase is still one term, and a single term
-- behaves exactly like the old whole-string search.
--
-- Order of terms does not change the result set (they are ANDed) and measured
-- differences between orders were noise, so the route passes them as written.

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

-- Remove the benchmarking copy; it must not stay in production.
drop function if exists public.external_raw_message_search_v2(
  uuid, text, timestamptz, timestamptz, integer, integer, timestamptz, bigint, text[]
);
