-- Per-post sharing for broker-submitted posts (source BROKER_SUBMITTED).
-- Additive: one new table, one RPC, one revoke trigger, and the existing eligible-source view
-- extended with a second, explicit-share-only branch. The group branch is unchanged.
-- A submitted post is private unless its owner records a share here; revoked_at ends it at once.
begin;
set local lock_timeout = '2s';
set local statement_timeout = '10s';

create table if not exists public.broker_submitted_post_shares (
 raw_message_id bigint primary key references public.raw_messages(id) on delete cascade,
 organization_id uuid not null references public.organizations(id) on delete cascade,
 shared_by uuid references auth.users(id),
 version text not null check (version = 'broker-submitted-post-share-v1'),
 shared_at timestamptz not null default now(),
 revoked_at timestamptz
);
alter table public.broker_submitted_post_shares enable row level security;
revoke all on public.broker_submitted_post_shares from public,anon,authenticated;
grant select,insert,update,delete on public.broker_submitted_post_shares to service_role;

create or replace function public.broker_submitted_post_set_share(
 p_tenant uuid,p_raw bigint,p_actor uuid,p_version text,p_shared boolean
) returns boolean language plpgsql security definer set search_path=public,pg_temp as $$
declare r public.raw_messages;
begin
 if p_version is distinct from 'broker-submitted-post-share-v1' or p_shared is null then
  raise exception 'Current post sharing confirmation is required';
 end if;
 select * into r from public.raw_messages
  where id=p_raw and tenant_id=p_tenant and source='BROKER_SUBMITTED' and is_group is not true for update;
 if not found then raise exception 'Submitted post not found in this workspace'; end if;
 if p_shared then
  if p_actor is null then raise exception 'A workspace member must confirm sharing'; end if;
  insert into public.broker_submitted_post_shares as s(raw_message_id,organization_id,shared_by,version,shared_at,revoked_at)
  values(p_raw,p_tenant,p_actor,p_version,now(),null)
  on conflict (raw_message_id) do update set
   organization_id=excluded.organization_id,shared_by=excluded.shared_by,version=excluded.version,
   shared_at=case when s.revoked_at is null then s.shared_at else excluded.shared_at end,revoked_at=null;
 else
  update public.broker_submitted_post_shares set revoked_at=now() where raw_message_id=p_raw and revoked_at is null;
 end if;
 return p_shared;
end $$;
revoke all on function public.broker_submitted_post_set_share(uuid,bigint,uuid,text,boolean) from public,anon,authenticated;
grant execute on function public.broker_submitted_post_set_share(uuid,bigint,uuid,text,boolean) to service_role;

-- Editing the text, workspace, source or group flag of a shared post ends the share.
create or replace function public.broker_submitted_post_revoke_on_change() returns trigger
language plpgsql security definer set search_path=public,pg_temp as $$
begin
 if old.source='BROKER_SUBMITTED' and (new.message is distinct from old.message
  or new.tenant_id is distinct from old.tenant_id or new.source is distinct from old.source
  or new.is_group is distinct from old.is_group) then
  update public.broker_submitted_post_shares set revoked_at=now() where raw_message_id=old.id and revoked_at is null;
 end if;
 return new;
end $$;
drop trigger if exists broker_submitted_post_revoke on public.raw_messages;
create trigger broker_submitted_post_revoke after update of message,tenant_id,source,is_group on public.raw_messages
for each row execute function public.broker_submitted_post_revoke_on_change();
revoke all on function public.broker_submitted_post_revoke_on_change() from public,anon,authenticated;

-- Same columns and types as before. The first branch is the existing group predicate, verbatim.
-- The second branch admits only an explicitly shared, unrevoked, non-group submitted post, and
-- exposes no phone or jid. Contact disclosure stays off for these rows because
-- broker_market_contact_allowed requires a group consent chain they do not have.
create or replace view public.broker_market_eligible_source_rows as
 select r.id as raw_id,r.message as body,r.timestamp as posted_at,r.sender_phone,r.sender_jid
 from public.raw_messages r
 join public.org_whatsapp_connections c on c.organization_id=r.tenant_id
  and c.broker_id=split_part(r.event_id,':',1) and c.is_active is true
 join public.broker_market_raw_source_consents consent on consent.organization_id=r.tenant_id
  and consent.whatsapp_connection_id=c.id and consent.broker_id=c.broker_id
  and consent.group_jid=r.raw_payload #>> '{data,key,remoteJid}'
 where r.is_group is true and r.source='WHATSAPP' and r.pipeline_version='go-ingestor'
  and r.raw_payload #>> '{data,source}' is distinct from 'history_sync'
  and consent.group_jid ~ '^[0-9-]+@g\.us$'
  and split_part(r.message_uid,':',1)=c.broker_id
  and split_part(r.message_uid,':',2)=consent.group_jid
  and split_part(r.message_uid,':',3)<>''
  and r.event_id=c.broker_id||':'||split_part(r.message_uid,':',3)
  and r.message_uid=c.broker_id||':'||consent.group_jid||':'||split_part(r.message_uid,':',3)
  and not exists(select 1 from public.organization_group_connections privacy
   where privacy.organization_id=c.organization_id and privacy.whatsapp_connection_id=c.id
    and privacy.group_jid=consent.group_jid and privacy.opted_out is true)
  and consent.version='broker-property-cross-search-v2' and consent.revoked_at is null
  and r.synced_at>=consent.confirmed_at and r.timestamp>=consent.confirmed_at
 union all
 select r.id as raw_id,r.message as body,r.timestamp as posted_at,null::text as sender_phone,null::text as sender_jid
 from public.raw_messages r
 join public.broker_submitted_post_shares sh on sh.raw_message_id=r.id and sh.organization_id=r.tenant_id
 where r.source='BROKER_SUBMITTED' and r.is_group is not true
  and sh.revoked_at is null and sh.version='broker-submitted-post-share-v1';
commit;
