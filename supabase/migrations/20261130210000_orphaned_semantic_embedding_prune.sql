-- Safety net so raw_message vectors follow the 30-day raw-message retention.
-- The queue_semantic_embedding DELETE trigger already removes a vector when its
-- raw_messages row is purged; this nightly job removes any stragglers the
-- trigger missed (rows whose source message no longer exists). Ships DISABLED:
-- the cron row is inserted with active = false until the user confirms the
-- dry-run count, and the function defaults to dry-run (no deletes).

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

comment on function public.prune_orphaned_semantic_embeddings(boolean, integer) is
  'Deletes semantic_embeddings rows whose source raw_messages row no longer exists (30-day retention orphans). Dry-run by default; pass false to delete. Bounded batches.';

do $cron$
declare
  v_jobid bigint;
begin
  if exists (select 1 from pg_namespace where nspname = 'cron') then
    select jobid into v_jobid from cron.job where jobname = 'prune-orphaned-semantic-embeddings';
    if v_jobid is not null then
      perform cron.unschedule(v_jobid);
    end if;
    select cron.schedule(
      'prune-orphaned-semantic-embeddings',
      '37 3 * * *',
      $job$select public.prune_orphaned_semantic_embeddings(false, 2000);$job$
    ) into v_jobid;
    -- Ships DISABLED: pause the job until the user confirms the dry-run count.
    perform cron.alter_job(v_jobid, active => false);
  end if;
end;
$cron$;
