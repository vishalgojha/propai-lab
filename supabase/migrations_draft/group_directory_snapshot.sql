-- DRAFT, NOT APPLIED to any production database. Tested only on a local scratch Postgres
-- (tests/sql/test_group_directory_snapshot_sql.py). See docs/design/group-directory-ordering.md
create table if not exists public.group_snapshot_state (
  tenant_id uuid not null references public.organizations(id) on delete cascade,
  broker_id text not null,
  last_seq bigint not null,
  updated_at timestamptz not null default now(),
  primary key (tenant_id, broker_id)
);
alter table public.group_snapshot_state enable row level security;
alter table public.whatsapp_conversations add column if not exists directory_seq bigint not null default 0;

-- Shared by snapshot and single-group writers. Caller already holds the advisory lock.
create or replace function public._apply_group_row(
  p_tenant uuid, p_broker text, p_seq bigint, p_instance text, g jsonb
) returns void language plpgsql as $$
declare v_jid text := g->>'jid'; v_cur bigint; v_keep text[];
begin
  select directory_seq into v_cur from whatsapp_conversations
   where tenant_id = p_tenant and broker_id = p_broker and conversation_jid = v_jid;
  if v_cur is not null and v_cur >= p_seq then return; end if;  -- a newer writer already owns this group
  insert into whatsapp_conversations(tenant_id, broker_id, instance, conversation_jid, conversation_type,
                                     display_name, source, metadata, last_seen_at, directory_seq)
  values (p_tenant, p_broker, coalesce(p_instance,''), v_jid, 'group',
          coalesce(nullif(g->>'name',''), v_jid), 'group_directory', coalesce(g->'metadata','{}'::jsonb), now(), p_seq)
  on conflict (tenant_id, broker_id, conversation_jid) do update
    set display_name = case when excluded.display_name = v_jid and whatsapp_conversations.display_name <> v_jid
                            then whatsapp_conversations.display_name else excluded.display_name end,
        metadata = excluded.metadata, last_seen_at = now(), directory_seq = p_seq;
  if jsonb_typeof(g->'participants') = 'array' and jsonb_array_length(g->'participants') > 0 then
    insert into group_members(tenant_id, group_id, member_jid, member_phone, display_name, is_admin, last_seen_at)
    select p_tenant, v_jid, x->>'member_jid', nullif(x->>'member_phone',''), nullif(x->>'display_name',''),
           coalesce((x->>'is_admin')::boolean, false), now()
      from jsonb_array_elements(g->'participants') x
     where coalesce(x->>'member_jid','') <> ''
    on conflict (tenant_id, group_id, member_jid) do update
      set member_phone = coalesce(excluded.member_phone, group_members.member_phone),
          display_name = coalesce(excluded.display_name, group_members.display_name),
          is_admin = excluded.is_admin, last_seen_at = now();
    select array_agg(x->>'member_jid') into v_keep from jsonb_array_elements(g->'participants') x;
    delete from group_members where tenant_id = p_tenant and group_id = v_jid and not (member_jid = any(v_keep));
  end if;
end $$;

create or replace function public.apply_group_directory_snapshot(
  p_tenant uuid, p_broker text, p_seq bigint, p_instance text, p_groups jsonb
) returns jsonb language plpgsql security definer set search_path = public as $$
declare v_last bigint; g jsonb; v_jids text[];
begin
  perform pg_advisory_xact_lock(hashtextextended(p_tenant::text || ':' || p_broker, 0));
  if p_seq > (extract(epoch from clock_timestamp()) * 1000000000)::bigint + 60000000000 then
    return jsonb_build_object('status','rejected_future');  -- producer clock >60s ahead: never trust or store it
  end if;
  if jsonb_typeof(p_groups) <> 'array' or jsonb_array_length(p_groups) = 0 then
    return jsonb_build_object('status','empty_ignored');   -- never prunes, never advances state
  end if;
  select last_seq into v_last from group_snapshot_state where tenant_id = p_tenant and broker_id = p_broker;
  if v_last is not null and p_seq <= v_last then
    return jsonb_build_object('status','stale');            -- zero writes
  end if;
  for g in select * from jsonb_array_elements(p_groups) loop
    perform public._apply_group_row(p_tenant, p_broker, p_seq, p_instance, g);
  end loop;
  select array_agg(x->>'jid') into v_jids from jsonb_array_elements(p_groups) x;
  delete from whatsapp_conversations
   where tenant_id = p_tenant and broker_id = p_broker and conversation_type = 'group'
     and directory_seq < p_seq and not (conversation_jid = any(v_jids));
  insert into group_snapshot_state(tenant_id, broker_id, last_seq) values (p_tenant, p_broker, p_seq)
  on conflict (tenant_id, broker_id) do update set last_seq = excluded.last_seq, updated_at = now();
  return jsonb_build_object('status','applied');
end $$;

create or replace function public.apply_group_event(
  p_tenant uuid, p_broker text, p_seq bigint, p_instance text, g jsonb
) returns jsonb language plpgsql security definer set search_path = public as $$
declare v_last bigint; v_exists boolean;
begin
  perform pg_advisory_xact_lock(hashtextextended(p_tenant::text || ':' || p_broker, 0));
  if p_seq > (extract(epoch from clock_timestamp()) * 1000000000)::bigint + 60000000000 then
    return jsonb_build_object('status','rejected_future');  -- producer clock >60s ahead: never trust or store it
  end if;
  select last_seq into v_last from group_snapshot_state where tenant_id = p_tenant and broker_id = p_broker;
  select exists(select 1 from whatsapp_conversations where tenant_id = p_tenant and broker_id = p_broker
                 and conversation_jid = g->>'jid') into v_exists;
  -- No row and older than the last snapshot: the snapshot did not list it, so it was left or pruned.
  if not v_exists and v_last is not null and p_seq <= v_last then
    return jsonb_build_object('status','stale');
  end if;
  perform public._apply_group_row(p_tenant, p_broker, p_seq, p_instance, g);
  return jsonb_build_object('status','applied');
end $$;

revoke all on function public.apply_group_directory_snapshot(uuid,text,bigint,text,jsonb) from public, anon, authenticated;
revoke all on function public.apply_group_event(uuid,text,bigint,text,jsonb) from public, anon, authenticated;
revoke all on function public._apply_group_row(uuid,text,bigint,text,jsonb) from public, anon, authenticated;
grant execute on function public.apply_group_directory_snapshot(uuid,text,bigint,text,jsonb) to service_role;
grant execute on function public.apply_group_event(uuid,text,bigint,text,jsonb) to service_role;
