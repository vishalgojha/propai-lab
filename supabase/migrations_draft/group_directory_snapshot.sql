-- DRAFT, UNTESTED, NOT APPLIED. See docs/design/group-directory-ordering.md
create table if not exists public.group_snapshot_state (
  tenant_id uuid not null references public.organizations(id) on delete cascade,
  broker_id text not null,
  last_seq bigint not null,
  updated_at timestamptz not null default now(),
  primary key (tenant_id, broker_id)
);

create or replace function public.apply_group_directory_snapshot(
  p_tenant uuid, p_broker text, p_seq bigint, p_instance text, p_groups jsonb
) returns jsonb language plpgsql security definer set search_path = public as $$
declare v_last bigint; g jsonb; v_jid text;
begin
  perform pg_advisory_xact_lock(hashtextextended(p_tenant::text || ':' || p_broker, 0));
  select last_seq into v_last from group_snapshot_state where tenant_id = p_tenant and broker_id = p_broker;
  if v_last is not null and p_seq <= v_last then
    return jsonb_build_object('status','stale');
  end if;
  if jsonb_typeof(p_groups) <> 'array' or jsonb_array_length(p_groups) = 0 then
    return jsonb_build_object('status','empty_ignored');
  end if;
  for g in select * from jsonb_array_elements(p_groups) loop
    v_jid := g->>'jid';
    insert into whatsapp_conversations(tenant_id, broker_id, instance, conversation_jid, conversation_type, display_name, source, metadata, last_seen_at)
    values (p_tenant, p_broker, coalesce(p_instance,''), v_jid, 'group', coalesce(nullif(g->>'name',''), v_jid), 'group_directory', coalesce(g->'metadata','{}'::jsonb), now())
    on conflict (tenant_id, broker_id, conversation_jid) do update
      set display_name = excluded.display_name, metadata = excluded.metadata, last_seen_at = now();
    -- member upsert/prune per group goes here (same transaction)
  end loop;
  delete from whatsapp_conversations
   where tenant_id = p_tenant and broker_id = p_broker and conversation_type = 'group'
     and conversation_jid not in (select x->>'jid' from jsonb_array_elements(p_groups) x);
  insert into group_snapshot_state(tenant_id, broker_id, last_seq) values (p_tenant, p_broker, p_seq)
  on conflict (tenant_id, broker_id) do update set last_seq = excluded.last_seq, updated_at = now();
  return jsonb_build_object('status','applied');
end $$;
revoke all on function public.apply_group_directory_snapshot from public;
