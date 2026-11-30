-- Dedupe-before-embed for raw_message vectors. Cross-posted copies of the
-- same message (same normalized text in many groups) share ONE embedding:
-- the worker links each duplicate source message to the existing vector in
-- semantic_embedding_sources instead of calling the provider again. Search
-- fans out so every broker/group offer still appears in results.

create table if not exists public.semantic_embedding_sources (
  embedding_id bigint not null references public.semantic_embeddings(id) on delete cascade,
  source_table text not null,
  source_id bigint not null,
  tenant_id uuid,
  created_at timestamptz not null default now(),
  primary key (embedding_id, source_table, source_id)
);
create index if not exists semantic_embedding_sources_lookup_idx
  on public.semantic_embedding_sources (source_table, source_id);
create index if not exists semantic_embedding_sources_tenant_idx
  on public.semantic_embedding_sources (tenant_id, source_table);

revoke all on public.semantic_embedding_sources from public, anon, authenticated;
grant select, insert, delete on public.semantic_embedding_sources to service_role;

comment on table public.semantic_embedding_sources is
  'Links every source row (e.g. each duplicate raw_messages copy) to the one shared embedding.';

-- Backfill: existing raw_message embeddings are their own canonical source.
insert into public.semantic_embedding_sources (embedding_id, source_table, source_id, tenant_id)
select id, source_table, source_id, tenant_id
  from public.semantic_embeddings
 where entity_type = 'raw_message'
on conflict do nothing;

-- One vector per (tenant, model, text) for raw messages. Enforces the dedupe
-- invariant the worker relies on; entity vectors are untouched.
create unique index if not exists semantic_embeddings_raw_dedupe_idx
  on public.semantic_embeddings (tenant_id, model, content_hash)
  where entity_type = 'raw_message';

-- Retention cascade: dropping a raw message drops only its link; the shared
-- vector dies with its LAST linked source (or immediately if it has none).
create or replace function public.queue_semantic_embedding()
returns trigger
language plpgsql
security invoker
set search_path = public, pg_temp
as $function$
declare
  v_entity_type text;
  v_tenant_id uuid;
begin
  if tg_op = 'DELETE' then
    delete from public.semantic_embedding_sources
     where source_table = tg_table_name and source_id = old.id;
    delete from public.semantic_embeddings se
     where se.source_table = tg_table_name and se.source_id = old.id
       and not exists (
         select 1 from public.semantic_embedding_sources s
          where s.embedding_id = se.id
       );
    delete from public.semantic_embedding_jobs
     where source_table = tg_table_name and source_id = old.id;
    return old;
  end if;

  if tg_table_name = 'raw_messages' and (
    coalesce(to_jsonb(new)->>'pipeline_version', '') = 'history-sync-suppressed'
    or coalesce((to_jsonb(new)->>'extraction_suppressed')::boolean, false)
  ) then
    return new;
  end if;

  v_entity_type := case
    when tg_table_name = 'raw_messages' then 'raw_message'
    when tg_table_name like '%_listings' then 'listing'
    when tg_table_name like '%_requirements' then 'requirement'
    when tg_table_name = 'buildings' then 'building'
    when tg_table_name = 'building_name_aliases' then 'building_alias'
    when tg_table_name = 'locality_reference' then 'locality'
    when tg_table_name = 'brokers' then 'broker'
    when tg_table_name = 'broker_aliases' then 'broker_alias'
    else null
  end;
  if v_entity_type is null then return new; end if;

  v_tenant_id := case
    when tg_table_name = 'locality_reference' then null
    else nullif(to_jsonb(new)->>'tenant_id', '')::uuid
  end;

  insert into public.semantic_embedding_jobs
    (tenant_id, entity_type, source_table, source_id, status, attempts,
     last_error, scheduled_after, started_at, completed_at, updated_at)
  values
    (v_tenant_id, v_entity_type, tg_table_name, new.id, 'pending', 0,
     null, now(), null, null, now())
  on conflict (source_table, source_id) do update set
    tenant_id = excluded.tenant_id,
    entity_type = excluded.entity_type,
    status = 'pending',
    attempts = 0,
    last_error = null,
    scheduled_after = now(),
    started_at = null,
    completed_at = null,
    updated_at = now();
  return new;
end;
$function$;

-- Search: same return shape, but raw_message rows fan out to every linked
-- source message so cross-posted offers from each broker/group still appear.
create or replace function public.match_semantic_embeddings(
  p_query_embedding text,
  p_entity_types text[] default null,
  p_tenant_id uuid default null,
  p_limit integer default 20,
  p_min_similarity real default 0.25,
  p_model text default null
)
returns table (
  entity_type text,
  source_table text,
  source_id bigint,
  tenant_id uuid,
  similarity real,
  content text,
  metadata jsonb
)
language sql
stable
security invoker
set search_path = public, extensions, pg_temp
as $function$
  with candidates as materialized (
    select e.id as embedding_id, e.entity_type, e.source_table, e.source_id, e.tenant_id,
           (1 - (e.embedding <=> p_query_embedding::extensions.vector))::real as similarity,
           e.content, e.metadata
      from public.semantic_embeddings e
     where (p_entity_types is null or e.entity_type = any(p_entity_types))
       and (
         -- The no-tenant form is used only by the protected Super Admin probe.
         (p_tenant_id is null and e.tenant_id is not null)
         or e.tenant_id = p_tenant_id
         or (
           e.entity_type in ('listing', 'requirement')
           and e.metadata->>'visibility' = 'shared_market'
         )
         or (e.entity_type = 'locality' and e.tenant_id is null)
       )
       and (p_model is null or e.model = p_model)
     order by e.embedding <=> p_query_embedding::extensions.vector
     limit least(greatest(coalesce(p_limit, 20), 1), 100)
  ),
  expanded as (
    select c.entity_type, c.source_table, c.source_id, c.tenant_id,
           c.similarity, c.content, c.metadata
      from candidates c
     where c.entity_type is distinct from 'raw_message'
    union all
    select c.entity_type, s.source_table, s.source_id, c.tenant_id,
           c.similarity, c.content, c.metadata
      from candidates c
      join public.semantic_embedding_sources s on s.embedding_id = c.embedding_id
     where c.entity_type = 'raw_message'
    union all
    -- Pre-dedupe rows without any link fall back to their canonical source.
    select c.entity_type, c.source_table, c.source_id, c.tenant_id,
           c.similarity, c.content, c.metadata
      from candidates c
     where c.entity_type = 'raw_message'
       and not exists (
         select 1 from public.semantic_embedding_sources s
          where s.embedding_id = c.embedding_id
       )
  )
  select entity_type, source_table, source_id, tenant_id, similarity, content, metadata
    from expanded
   where similarity >= p_min_similarity
   order by similarity desc
$function$;

revoke all on function public.match_semantic_embeddings(text,text[],uuid,integer,real,text)
  from public, anon, authenticated;
grant execute on function public.match_semantic_embeddings(text,text[],uuid,integer,real,text)
  to service_role;

-- The nightly orphan net must keep vectors that still have linked sources.
create or replace function public.prune_orphaned_semantic_embeddings(
  p_dry_run boolean default true,
  p_batch integer default 2000
) returns integer
language plpgsql
security definer
set search_path = public
as $function$
declare
  v_count integer;
begin
  if p_batch is null or p_batch < 1 or p_batch > 100000 then
    raise exception 'invalid batch size: %', p_batch;
  end if;

  create temporary table if not exists _propai_orphan_embedding_ids (
    id bigint primary key
  ) on commit drop;
  truncate _propai_orphan_embedding_ids;

  insert into _propai_orphan_embedding_ids (id)
  select se.id
    from public.semantic_embeddings se
   where se.entity_type = 'raw_message'
     and not exists (
       select 1 from public.raw_messages r where r.id = se.source_id
     )
     and not exists (
       select 1 from public.semantic_embedding_sources s
        where s.embedding_id = se.id
     )
   order by se.id
   limit p_batch;

  get diagnostics v_count = row_count;

  if not p_dry_run and v_count > 0 then
    delete from public.semantic_embeddings se
     using _propai_orphan_embedding_ids doomed
     where se.id = doomed.id;
  end if;

  return v_count;
end;
$function$;

revoke all on function public.prune_orphaned_semantic_embeddings(boolean, integer)
  from public, anon, authenticated;
grant execute on function public.prune_orphaned_semantic_embeddings(boolean, integer)
  to service_role;
