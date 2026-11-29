-- DRAFT, NOT APPLIED to any production database. Tested only on a local scratch Postgres
-- (tests/sql/test_account_deletion_atomic_sql.py). Additive: one function, no table changes.
-- Deletes one workspace and everything it owns in ONE transaction, behind a row lock on the organization.
-- Barrier: SELECT ... FOR UPDATE on organizations(id) conflicts with the FOR KEY SHARE lock that every insert into a
-- table with a foreign key to organizations (organization_members, raw_messages, ...) takes, so a new member or
-- new ingested row blocks until this transaction ends and then fails because the organization is gone.
-- Registry tables WITHOUT such a foreign key are locked SHARE ROW EXCLUSIVE for the transaction, so writers wait.
create or replace function public.delete_workspace_atomic(
  p_org uuid, p_user uuid, p_tables jsonb, p_broker_ids text[], p_device_jids text[], p_dry_run boolean default false
) returns jsonb language plpgsql security definer
set search_path = public, pg_temp
set statement_timeout = '600s' set lock_timeout = '30s'
as $$
declare
  r record; t text; c text; pass int; failed int; n bigint;
  v_orgcols text[] := array['tenant_id','organization_id','org_id'];
  v_blockers text[] := '{}';
begin
  perform 1 from organizations where id = p_org for update;
  if not found then raise exception 'workspace_not_found' using errcode = 'P0002'; end if;
  if exists (select 1 from organization_members where organization_id = p_org and is_active and user_id <> p_user) then
    raise exception 'transfer_required' using errcode = 'P0001';
  end if;
  -- Rows that point at the user with NO ACTION/RESTRICT and live outside this workspace would block the login delete.
  for r in
    select con.conrelid::regclass::text as tbl, a.attname as col, con.conrelid as oid
    from pg_constraint con join pg_attribute a on a.attrelid = con.conrelid and a.attnum = any(con.conkey)
    where con.contype = 'f' and con.confrelid = 'auth.users'::regclass and con.confdeltype in ('a','r')
      and con.connamespace = 'public'::regnamespace
  loop
    select string_agg(format('%I', attname), ',') into c from pg_attribute
      where attrelid = r.oid and attname = any(v_orgcols) and not attisdropped;
    if c is null then
      execute format('select count(*) from %s where %I = $1', r.tbl, r.col) into n using p_user;
    else
      execute format('select count(*) from %s where %I = $1 and coalesce(%s) is distinct from $2',
                     r.tbl, r.col, c) into n using p_user, p_org;
    end if;
    if n > 0 then v_blockers := v_blockers || r.tbl; end if;
  end loop;
  if array_length(v_blockers, 1) > 0 then
    raise exception 'user_references_remain: %', array_to_string(v_blockers, ',') using errcode = 'P0001';
  end if;
  if p_dry_run then return jsonb_build_object('dry_run', true, 'ok', true); end if;

  -- Registry tables with no FK to organizations on their key column: block concurrent writers.
  for r in select e.key as tbl, e.value as cols from jsonb_each(p_tables) e loop
    for c in select jsonb_array_elements_text(r.cols) loop
      if not exists (select 1 from pg_constraint con join pg_attribute a on a.attrelid = con.conrelid and a.attnum = any(con.conkey)
                     where con.contype = 'f' and con.conrelid = to_regclass('public.' || quote_ident(r.tbl))
                       and a.attname = c and con.confrelid = 'public.organizations'::regclass) then
        execute format('lock table public.%I in share row exclusive mode', r.tbl);
      end if;
    end loop;
  end loop;

  -- Device-owned WhatsApp data: cascades from whatsmeow_device; privacy tokens have no FK so delete explicitly.
  if p_device_jids is not null and array_length(p_device_jids, 1) > 0 then
    delete from whatsmeow_privacy_tokens where our_jid = any(p_device_jids);
    delete from whatsmeow_device where jid = any(p_device_jids);
  end if;
  if p_broker_ids is not null and array_length(p_broker_ids, 1) > 0 then
    delete from broker_whatsapp_devices where whatsapp_connection_key = any(p_broker_ids);
    delete from broker_whatsapp_device_history where whatsapp_connection_key = any(p_broker_ids);
    delete from whatsapp_webhook_outbox where broker_id = any(p_broker_ids);
  end if;
  -- sync_jobs / source_sync_jobs / sync_checkpoints are keyed by ingestor instance name (shared), not workspace: NOT purged here.
  -- Global per-contact profile rows are shared across workspaces: keep them, drop only the pointer into our messages.
  update jid_profiles set last_message_id = null where last_message_id in (select id from raw_messages where tenant_id = p_org);
  delete from broker_team_members where broker_id in (select id from brokers where tenant_id = p_org);

  -- Workspace tables, with retry passes because foreign-key order between them is not fixed.
  for pass in 1..6 loop
    failed := 0;
    for r in select e.key as tbl, e.value as cols from jsonb_each(p_tables) e loop
      for c in select jsonb_array_elements_text(r.cols) loop
        begin
          execute format('delete from public.%I where %I = $1', r.tbl, c) using p_org;
        exception when foreign_key_violation then failed := failed + 1;
        end;
      end loop;
    end loop;
    exit when failed = 0;
  end loop;
  if failed > 0 then raise exception 'purge_incomplete' using errcode = 'P0001'; end if;

  delete from org_whatsapp_connections where organization_id = p_org;
  delete from billing_subscriptions where organization_id = p_org;
  update user_profiles set tenant_id = null where tenant_id = p_org;
  delete from organization_members where organization_id = p_org;
  delete from organizations where id = p_org;
  return jsonb_build_object('ok', true, 'deleted_org', p_org);
end $$;
revoke all on function public.delete_workspace_atomic(uuid, uuid, jsonb, text[], text[], boolean) from public, anon, authenticated;
grant execute on function public.delete_workspace_atomic(uuid, uuid, jsonb, text[], text[], boolean) to service_role;
