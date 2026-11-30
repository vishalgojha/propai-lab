-- The WhatsMeow ingestor stores message identity under raw_payload.data.key.
-- Keep the legacy top-level paths as fallbacks for older rows.
create or replace function public.raw_message_has_public_group_source(p_raw_message_id bigint)
returns boolean
language sql stable security definer
set search_path = public, pg_temp
as $fn$
  select exists (
    select 1
    from public.raw_messages raw
    join public.organization_group_connections group_source
      on group_source.organization_id = raw.tenant_id
     and (
       group_source.group_jid = coalesce(
         raw.raw_payload #>> '{data,key,remoteJid}',
         raw.raw_payload #>> '{key,remoteJid}',
         raw.raw_payload ->> 'remoteJid',
         ''
       )
       or group_source.group_name = coalesce(raw.group_name, '')
     )
    join public.public_market_publication_allowlist publication
      on publication.tenant_id = raw.tenant_id
     and publication.whatsapp_connection_id = group_source.whatsapp_connection_id
     and publication.enabled = true
    where raw.id = p_raw_message_id
      and raw.is_group = true
      and group_source.is_active = true
      and group_source.opted_out = false
      and group_source.public_market_source = true
  );
$fn$;

revoke all on function public.raw_message_has_public_group_source(bigint) from public, anon, authenticated;
grant execute on function public.raw_message_has_public_group_source(bigint) to anon, authenticated, service_role;

notify pgrst, 'reload schema';
