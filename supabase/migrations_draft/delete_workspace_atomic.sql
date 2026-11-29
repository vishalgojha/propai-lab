-- DRAFT, NOT APPLIED to any production database. Tested only on a local scratch Postgres
-- (tests/sql/test_account_deletion_atomic_sql.py). No table or column changes, but NOT just one function: it adds
-- helper functions and (via install_org_guards, in the _guards file) BEFORE INSERT/UPDATE triggers on registry tables
-- that have no foreign key to organizations. Rollback: supabase/rollback/20261130000000_delete_workspace_atomic_rollback.sql.
-- Deletes one workspace and everything it owns in ONE transaction, behind a row lock on the organization.
-- Barrier: SELECT ... FOR UPDATE on organizations(id) conflicts with the FOR KEY SHARE lock that every insert into a
-- table with a foreign key to organizations (organization_members, raw_messages, ...) takes, so a new member or
-- new ingested row blocks until this transaction ends and then fails because the organization is gone.
-- Registry tables WITHOUT such a foreign key are locked SHARE ROW EXCLUSIVE for the transaction, so writers wait.
create or replace function public._jwt_sub(p_token text) returns text language plpgsql immutable as $g$
begin
  return (convert_from(decode(translate(rpad(split_part(p_token,'.',2), ((length(split_part(p_token,'.',2))+3)/4)*4, '='), '-_', '+/'), 'base64'), 'utf8')::jsonb) ->> 'sub';
exception when others then return null;
end $g$;

-- Rebuild one contact profile ONLY from the messages that remain (provenance: jid_message_index -> raw_messages).
-- Every field is a function of remaining messages, so nothing from deleted messages survives. Same derivation as the
-- original builder (storage/sqlite.py _refresh_jid_profile on branch codex-entity-profile-navigation): counts per
-- message kind, top-8 localities/buildings/groups, canonical alias = most seen sender name.
-- Scope of what may feed a global contact profile after a deletion: group messages from a source that is currently
-- eligible for the cross-workspace market (active, not opted out, public market source) AND has a live (unrevoked)
-- market source consent. Matching is by (workspace, group name) because raw_messages carries no group JID; if any
-- same-named connection in that workspace is ineligible, its messages are excluded. This only ever narrows.
create or replace view public._jid_index_eligible as
select m.* from jid_message_index m join raw_messages rm on rm.id = m.raw_message_id
where rm.is_group is true and coalesce(rm.group_name,'') <> ''
  and exists (select 1 from organization_group_connections g join broker_market_source_consents c on c.group_connection_id = g.id and c.revoked_at is null
              where g.organization_id = rm.tenant_id and g.group_name = rm.group_name and g.is_active and g.opted_out is not true and g.public_market_source is true)
  and not exists (select 1 from organization_group_connections g2 where g2.organization_id = rm.tenant_id and g2.group_name = rm.group_name
              and not (g2.is_active and g2.opted_out is not true and g2.public_market_source is true
                       and exists (select 1 from broker_market_source_consents c2 where c2.group_connection_id = g2.id and c2.revoked_at is null)));
revoke all on public._jid_index_eligible from public, anon, authenticated;

create or replace function public._recompute_jid_profile(p_key text) returns void language plpgsql as $g$
declare v_alias text;
begin
  delete from jid_aliases where jid_key = p_key;
  insert into jid_aliases(jid_key, alias, observation_count, first_seen_at, last_seen_at)
    select p_key, btrim(rm.sender), count(*), min(rm.timestamp), max(rm.timestamp)
    from (select distinct raw_message_id from _jid_index_eligible where jid_key = p_key) x
    join raw_messages rm on rm.id = x.raw_message_id
    where btrim(coalesce(rm.sender,'')) <> '' group by btrim(rm.sender);
  select alias into v_alias from jid_aliases where jid_key = p_key order by observation_count desc, length(alias) desc limit 1;
  update jid_profiles p set
    display_name = coalesce(v_alias, ''),
    jid = coalesce((select rm.sender_jid from (select distinct raw_message_id from _jid_index_eligible where jid_key = p_key) x
                    join raw_messages rm on rm.id = x.raw_message_id where coalesce(rm.sender_jid,'') <> ''
                    group by rm.sender_jid order by count(*) desc, rm.sender_jid limit 1), ''),
    phone = coalesce((select right(regexp_replace(rm.sender_phone, '\D', '', 'g'), 10) from (select distinct raw_message_id from _jid_index_eligible where jid_key = p_key) x
                    join raw_messages rm on rm.id = x.raw_message_id where regexp_replace(coalesce(rm.sender_phone,''), '\D', '', 'g') <> ''
                    group by right(regexp_replace(rm.sender_phone, '\D', '', 'g'), 10) order by count(*) desc limit 1), ''),
    message_count = (select count(distinct raw_message_id) from _jid_index_eligible where jid_key = p_key),
    group_count = (select count(distinct nullif(group_name,'')) from _jid_index_eligible where jid_key = p_key),
    listing_count = (select count(*) from _jid_index_eligible where jid_key = p_key and message_kind = 'listing'),
    requirement_count = (select count(*) from _jid_index_eligible where jid_key = p_key and message_kind = 'requirement'),
    residential_count = (select count(*) from _jid_index_eligible where jid_key = p_key and residential_commercial = 'residential'),
    commercial_count = (select count(*) from _jid_index_eligible where jid_key = p_key and residential_commercial = 'commercial'),
    sale_count = (select count(*) from _jid_index_eligible where jid_key = p_key and transaction_type = 'sale'),
    rental_count = (select count(*) from _jid_index_eligible where jid_key = p_key and transaction_type = 'rental'),
    first_seen_at = (select min(timestamp) from _jid_index_eligible where jid_key = p_key),
    last_seen_at = (select max(timestamp) from _jid_index_eligible where jid_key = p_key),
    last_message_id = (select raw_message_id from _jid_index_eligible where jid_key = p_key order by timestamp desc nulls last, raw_message_id desc limit 1),
    top_localities = coalesce((select jsonb_agg(jsonb_build_object('value', v, 'count', c) order by c desc, v) from
        (select locality v, count(*) c from _jid_index_eligible where jid_key = p_key and coalesce(locality,'') <> '' group by locality order by count(*) desc, locality limit 8) t), '[]'::jsonb),
    top_buildings = coalesce((select jsonb_agg(jsonb_build_object('value', v, 'count', c) order by c desc, v) from
        (select building_name v, count(*) c from _jid_index_eligible where jid_key = p_key and coalesce(building_name,'') <> '' group by building_name order by count(*) desc, building_name limit 8) t), '[]'::jsonb),
    top_groups = coalesce((select jsonb_agg(jsonb_build_object('value', v, 'count', c) order by c desc, v) from
        (select rm.group_name v, count(*) c from (select distinct raw_message_id from _jid_index_eligible where jid_key = p_key) x
           join raw_messages rm on rm.id = x.raw_message_id where coalesce(rm.group_name,'') <> '' group by rm.group_name order by count(*) desc, rm.group_name limit 8) t), '[]'::jsonb),
    profile_json = '{"source": "raw_messages", "metadata": "derived"}'::jsonb,
    updated_at = now()
  where p.jid_key = p_key;
end $g$;

-- Gate for registry tables that have NO foreign key to organizations: a writer that waited on the delete lock must
-- fail after commit instead of creating an orphan row. Takes FOR KEY SHARE on the org row exactly like an FK would.
-- SECURITY DEFINER on purpose: the check must see organizations regardless of the inserting role's grants or RLS
-- (an authenticated writer must not get a false 'workspace no longer exists').
create or replace function public._require_org_exists() returns trigger language plpgsql security definer set search_path = public, pg_temp as $g$
declare v text := to_jsonb(new) ->> tg_argv[0]; u uuid;
begin
  if v is null then return new; end if;
  -- Same parse Postgres uses for ::uuid (accepts braces and unhyphenated forms), so no spelling of an org id bypasses the check.
  -- A value that is not parseable as a UUID cannot equal any organizations.id, so it is let through instead of raising.
  begin u := v::uuid; exception when invalid_text_representation then return new; end;
  if not exists (select 1 from public.organizations where id = u for key share) then
    raise foreign_key_violation using message = 'workspace no longer exists';
  end if;
  return new;
end $g$;

create or replace function public.install_org_guards(p_tables jsonb) returns int language plpgsql as $g$
declare r record; c text; k int := 0;
begin
  for r in select e.key tbl, e.value cols from jsonb_each(p_tables) e loop
    if to_regclass('public.'||quote_ident(r.tbl)) is null then continue; end if;
    for c in select jsonb_array_elements_text(r.cols) loop
      -- skip columns that do not exist; only real org-less columns get a trigger
      if exists (select 1 from pg_attribute a where a.attrelid = to_regclass('public.'||quote_ident(r.tbl)) and a.attname = c and a.attnum > 0 and not a.attisdropped)
         and not exists (select 1 from pg_constraint con join pg_attribute a on a.attrelid = con.conrelid and a.attnum = any(con.conkey)
                     where con.contype='f' and con.conrelid = to_regclass('public.'||quote_ident(r.tbl)) and a.attname = c
                       and con.confrelid = 'public.organizations'::regclass) then
        execute format('drop trigger if exists %I on public.%I', 'zz_org_guard_'||c, r.tbl);
        execute format('create trigger %I before insert or update of %I on public.%I for each row execute function public._require_org_exists(%L)',
                       'zz_org_guard_'||c, c, r.tbl, c);
        k := k + 1;
      end if;
    end loop;
  end loop;
  return k;
end $g$;

-- Standalone preflight for every account deletion (also member-only users, who never reach delete_workspace_atomic).
-- Returns the tables holding rows that reference the login with NO ACTION/RESTRICT and would NOT be removed by deleting the
-- user's owned workspaces: a row counts as removable when its organization column is one of p_owned, or when its foreign key
-- to organization_group_connections CASCADES from a group connection of an owned workspace.
create or replace function public.account_deletion_user_precheck(p_user uuid, p_owned uuid[])
returns text[] language plpgsql security definer set search_path = public, pg_temp
as $$
declare
  r record; c text; gc text; n bigint; v text[] := '{}';
  v_orgcols text[] := array['tenant_id','organization_id','org_id'];
begin
  for r in
    select con.conrelid::regclass::text as tbl, a.attname as col, con.conrelid as oid
    from pg_constraint con join pg_attribute a on a.attrelid = con.conrelid and a.attnum = any(con.conkey)
    where con.contype = 'f' and con.confrelid = 'auth.users'::regclass and con.confdeltype in ('a','r')
      and con.connamespace = 'public'::regnamespace
  loop
    select string_agg(format('%I', attname), ',') into c from pg_attribute
      where attrelid = r.oid and attname = any(v_orgcols) and not attisdropped;
    select a2.attname into gc from pg_constraint k join pg_attribute a2 on a2.attrelid = k.conrelid and a2.attnum = any(k.conkey)
      where k.contype = 'f' and k.conrelid = r.oid and k.confdeltype = 'c'
        and k.confrelid = 'public.organization_group_connections'::regclass limit 1;
    if c is not null then
      execute format('select count(*) from %s where %I = $1 and (coalesce(%s) is null or coalesce(%s) <> all($2))',
                     r.tbl, r.col, c, c) into n using p_user, coalesce(p_owned, '{}');
    elsif gc is not null then
      execute format('select count(*) from %s t where t.%I = $1 and not exists (select 1 from public.organization_group_connections g where g.id = t.%I and g.organization_id = any($2))',
                     r.tbl, r.col, gc) into n using p_user, coalesce(p_owned, '{}');
    else
      execute format('select count(*) from %s where %I = $1', r.tbl, r.col) into n using p_user;
    end if;
    if n > 0 then v := v || r.tbl; end if;
  end loop;
  return v;
end $$;

create or replace function public.delete_workspace_atomic(
  p_org uuid, p_user uuid, p_tables jsonb, p_broker_ids text[], p_device_jids text[], p_dry_run boolean default false
) returns jsonb language plpgsql security definer
set search_path = public, pg_temp
set statement_timeout = '600s' set lock_timeout = '30s'
as $$
declare
  r record; t text; c text; pass int; failed int; n bigint;
  v_orgcols text[] := array['tenant_id','organization_id','org_id'];
  v_blockers text[] := '{}'; v_unguarded text[] := '{}'; v_jids text[]; v_groups text[]; v_devs text[];
begin
  perform 1 from organizations where id = p_org for update;
  if not found then raise exception 'workspace_not_found' using errcode = 'P0002'; end if;
  if exists (select 1 from organization_members where organization_id = p_org and is_active and user_id <> p_user) then
    raise exception 'transfer_required' using errcode = 'P0001';
  end if;
  -- The login-reference check (rows that would block the auth.users delete) is account_deletion_user_precheck, run by the
  -- route for EVERY user (including member-only) before anything irreversible.
  -- Runtime fail-closed: every registry key column must be FK-protected or guarded, else refuse (registry drift).
  for r in select e.key as tbl, e.value as cols from jsonb_each(p_tables) e loop
    if to_regclass('public.' || quote_ident(r.tbl)) is null then continue; end if;
    for c in select jsonb_array_elements_text(r.cols) loop
      if not exists (select 1 from pg_attribute where attrelid = to_regclass('public.'||quote_ident(r.tbl)) and attname = c and not attisdropped) then
        v_unguarded := v_unguarded || (r.tbl || '.' || c || ':missing');
      elsif not exists (select 1 from pg_constraint con join pg_attribute a on a.attrelid = con.conrelid and a.attnum = any(con.conkey)
                        where con.contype = 'f' and con.conrelid = to_regclass('public.'||quote_ident(r.tbl)) and a.attname = c
                          and con.confrelid = 'public.organizations'::regclass)
         and not exists (select 1 from pg_trigger where tgrelid = to_regclass('public.'||quote_ident(r.tbl))
                         and tgname = 'zz_org_guard_' || c and not tgisinternal) then
        v_unguarded := v_unguarded || (r.tbl || '.' || c);
      end if;
    end loop;
  end loop;
  if array_length(v_unguarded, 1) > 0 then
    raise exception 'unguarded_tables: %', array_to_string(v_unguarded, ',') using errcode = 'P0001';
  end if;
  -- Dynamic discovery: any public table with an org-key column that is neither in the registry nor FK-cascaded to
  -- organizations (nor explicitly handled below) could hold orphan workspace data: refuse instead of guessing.
  for r in
    select cl.oid::regclass::text as tbl, a.attname as col
    from pg_class cl join pg_namespace ns on ns.oid = cl.relnamespace and ns.nspname = 'public'
    join pg_attribute a on a.attrelid = cl.oid and a.attname = any(v_orgcols) and not a.attisdropped and a.attnum > 0
    where cl.relkind in ('r','p') and not cl.relispartition
      and cl.relname <> all(array['organizations','organization_members','user_profiles','org_whatsapp_connections','billing_subscriptions'])
      and not (p_tables ? cl.relname and (p_tables -> cl.relname) ? a.attname)
      and not exists (select 1 from pg_constraint con join pg_attribute fa on fa.attrelid = con.conrelid and fa.attnum = any(con.conkey)
                      where con.contype = 'f' and con.conrelid = cl.oid and fa.attname = a.attname
                        and con.confrelid = 'public.organizations'::regclass and con.confdeltype in ('c','n'))
  loop
    v_unguarded := v_unguarded || (r.tbl || '.' || r.col || ':unregistered');
  end loop;
  if array_length(v_unguarded, 1) > 0 then
    raise exception 'unguarded_tables: %', array_to_string(v_unguarded, ',') using errcode = 'P0001';
  end if;
  -- Shared contact profiles: derived fields (display_name, aliases, profile_json, top_*) mix contributions from many
  -- workspaces and the builder is not in the repo, so removal of only this workspace's share cannot be proven. Refuse.
  if not p_dry_run then lock table jid_message_index, jid_profiles in share row exclusive mode; end if;
  if p_dry_run then return jsonb_build_object('dry_run', true, 'ok', true); end if;

  -- Registry tables with no FK to organizations on their key column: block concurrent writers.
  for r in select e.key as tbl, e.value as cols from jsonb_each(p_tables) e loop
    if to_regclass('public.'||quote_ident(r.tbl)) is null then continue; end if;
    for c in select jsonb_array_elements_text(r.cols) loop
      -- skip columns that do not exist; only real org-less columns get a trigger
      if exists (select 1 from pg_attribute a where a.attrelid = to_regclass('public.'||quote_ident(r.tbl)) and a.attname = c and a.attnum > 0 and not a.attisdropped)
         and not exists (select 1 from pg_constraint con join pg_attribute a on a.attrelid = con.conrelid and a.attnum = any(con.conkey)
                     where con.contype = 'f' and con.conrelid = to_regclass('public.' || quote_ident(r.tbl))
                       and a.attname = c and con.confrelid = 'public.organizations'::regclass) then
        execute format('lock table public.%I in share row exclusive mode', r.tbl);
      end if;
    end loop;
  end loop;

  -- Device-owned WhatsApp data: cascades from whatsmeow_device; privacy tokens have no FK so delete explicitly.
  -- Device JIDs: caller-supplied (read before /reset) plus whatever the mapping/history tables still hold for this
  -- workspace's connection keys (so a retry after /reset already removed the mapping still finds them). A JID that is
  -- currently mapped to ANOTHER connection key (number re-linked elsewhere) is never touched.
  select coalesce(array_agg(distinct j), '{}') into v_devs from (
    select unnest(coalesce(p_device_jids, '{}')) j
    union select device_jid from broker_whatsapp_devices where whatsapp_connection_key = any(coalesce(p_broker_ids, '{}'))
    union select device_jid from broker_whatsapp_device_history where whatsapp_connection_key = any(coalesce(p_broker_ids, '{}'))
  ) u where j is not null and j <> ''
    and not exists (select 1 from broker_whatsapp_devices o where o.device_jid = u.j and o.whatsapp_connection_key <> all(coalesce(p_broker_ids, '{}')));
  if array_length(v_devs, 1) > 0 then
    delete from whatsmeow_privacy_tokens where our_jid = any(v_devs);
    delete from whatsmeow_device where jid = any(v_devs);
  end if;
  if p_broker_ids is not null and array_length(p_broker_ids, 1) > 0 then
    delete from broker_whatsapp_devices where whatsapp_connection_key = any(p_broker_ids);
    delete from broker_whatsapp_device_history where whatsapp_connection_key = any(p_broker_ids);
    delete from whatsapp_webhook_outbox where broker_id = any(p_broker_ids);
  end if;
  -- Group bookkeeping (group name + participant count) is one row per group across ALL workspaces. Remove only
  -- groups that no OTHER workspace also tracks; groups shared with another workspace stay (their row is not this user's alone).
  select array_agg(distinct conversation_jid) into v_groups from whatsapp_conversations w
    where w.tenant_id = p_org and not exists (select 1 from whatsapp_conversations o where o.conversation_jid = w.conversation_jid and o.tenant_id <> p_org);
  if v_groups is not null then
    delete from sync_jobs where group_id = any(v_groups);
    delete from source_sync_jobs where group_id = any(v_groups);
    delete from sync_checkpoints where group_jid = any(v_groups);
  end if;
  -- Per-contact profiles are aggregates of messages from many workspaces. Provenance is jid_message_index.raw_message_id.
  select array_agg(distinct m.jid_key) into v_jids from jid_message_index m join raw_messages rm on rm.id = m.raw_message_id where rm.tenant_id = p_org;
  update jid_profiles set last_message_id = null where last_message_id in (select id from raw_messages where tenant_id = p_org);
  -- Login-bound OAuth codes: the stored access token is a JWT; match its subject to this user.
  delete from mcp_oauth_codes where public._jwt_sub(access_token) = p_user::text;
  delete from broker_team_members where broker_id in (select id from brokers where tenant_id = p_org);

  -- activity_log has no organization column and a NO ACTION foreign key to team_members, so it would make every purge pass
  -- fail for a workspace whose team members have activity: remove only the rows of THIS workspace's team members.
  if to_regclass('public.activity_log') is not null then
    delete from public.activity_log where team_member_id in (select id from public.team_members where organization_id = p_org);
  end if;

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

  -- Profiles whose every contributing message belonged to this workspace are removed (aliases cascade).
  -- Shared profiles keep other workspaces' contributions; their message_count is recomputed from remaining provenance rows.
  if v_jids is not null then
    delete from jid_profiles p where p.jid_key = any(v_jids) and not exists (select 1 from _jid_index_eligible m where m.jid_key = p.jid_key);
    for c in select jid_key from jid_profiles where jid_key = any(v_jids) loop perform public._recompute_jid_profile(c); end loop;
  end if;
  delete from org_whatsapp_connections where organization_id = p_org;
  delete from billing_subscriptions where organization_id = p_org;
  update user_profiles set tenant_id = null where tenant_id = p_org;
  delete from organization_members where organization_id = p_org;
  delete from organizations where id = p_org;
  return jsonb_build_object('ok', true, 'deleted_org', p_org);
end $$;
revoke all on function public.delete_workspace_atomic(uuid, uuid, jsonb, text[], text[], boolean) from public, anon, authenticated;
grant execute on function public.delete_workspace_atomic(uuid, uuid, jsonb, text[], text[], boolean) to service_role;

-- Helpers are internal: not callable through the API roles. Trigger firing does not need EXECUTE for the writer.
revoke all on function public.account_deletion_user_precheck(uuid, uuid[]) from public, anon, authenticated;
grant execute on function public.account_deletion_user_precheck(uuid, uuid[]) to service_role;
revoke all on function public._jwt_sub(text) from public, anon, authenticated;
revoke all on function public._recompute_jid_profile(text) from public, anon, authenticated;
revoke all on function public._require_org_exists() from public, anon, authenticated;
revoke all on function public.install_org_guards(jsonb) from public, anon, authenticated;
grant execute on function public._jwt_sub(text), public._recompute_jid_profile(text), public.install_org_guards(jsonb) to service_role;
