-- DRAFT: not approved for production apply. Records the production
-- definitions of the three publication-path functions exactly as verified
-- live on 2026-11-30 (pg_get_functiondef), so a fresh replay of the repo
-- migrations does not reinstall the pre-denylist Nov 12/13 versions.
--
-- Drift note: production already carries the public_market_publication_denylist
-- guard in all three functions, but no repo migration records it. The guard
-- was added outside the migration chain. This draft changes no production
-- semantics: matching stays on the two payload paths plus group_name; the
-- nested {data,key,remoteJid} path is deliberately NOT added here.

-- 1) Gate function: a denylisted message never has a public group source.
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
     and (group_source.group_jid = coalesce(raw.raw_payload -> 'key' ->> 'remoteJid', raw.raw_payload ->> 'remoteJid', '') or group_source.group_name = coalesce(raw.group_name, ''))
    join public.public_market_publication_allowlist publication
      on publication.tenant_id = raw.tenant_id
     and publication.whatsapp_connection_id = group_source.whatsapp_connection_id
     and publication.enabled = true
    where raw.id = p_raw_message_id
      and raw.is_group = true
      and group_source.is_active = true
      and group_source.opted_out = false
      and group_source.public_market_source = true
      and not exists (
        select 1 from public.public_market_publication_denylist d
        where d.raw_message_id = raw.id
      )
  );
$fn$;

revoke all on function public.raw_message_has_public_group_source(bigint) from public, anon, authenticated;
grant execute on function public.raw_message_has_public_group_source(bigint) to anon, authenticated, service_role;

-- 2) Insert/update trigger: delegates to the gate, which is denylist-aware.
create or replace function public.apply_raw_market_visibility()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $fn$
begin
  if new.raw_message_id is not null then
    if public.raw_message_has_public_group_source(new.raw_message_id) then
      new.visibility := 'shared_market';
      new.source_scope := 'whatsapp_group_public';
    else
      new.visibility := 'workspace_private';
      new.source_scope := 'whatsapp_private';
    end if;
  end if;
  return new;
end;
$fn$;

-- 3) Manual per-group sync (service_role only): the publish branch skips
--    denylisted messages.
create or replace function public.sync_group_market_visibility(
  p_organization_id uuid,
  p_group_jid text,
  p_group_name text,
  p_public_market_source boolean
)
returns integer
language plpgsql
security definer
set search_path = public, pg_temp
as $fn$
declare table_name text; changed integer := 0; result_count integer;
begin
  foreach table_name in array array[
    'residential_sale_listings', 'residential_rent_listings',
    'commercial_sale_listings', 'commercial_rent_listings',
    'residential_sale_requirements', 'residential_rent_requirements',
    'commercial_sale_requirements', 'commercial_rent_requirements'
  ] loop
    execute format('update public.%I typed set visibility = case when $4 and not exists (select 1 from public.public_market_publication_denylist d where d.raw_message_id = raw.id) then ''shared_market'' else ''workspace_private'' end, source_scope = case when $4 and not exists (select 1 from public.public_market_publication_denylist d where d.raw_message_id = raw.id) then ''whatsapp_group_public'' else ''whatsapp_private'' end from public.raw_messages raw where typed.raw_message_id = raw.id and raw.tenant_id = $1 and raw.is_group = true and (raw.group_name = $3 or raw.raw_payload -> ''key'' ->> ''remoteJid'' = $2)', table_name)
      using p_organization_id, p_group_jid, p_group_name, p_public_market_source;
    get diagnostics result_count = row_count;
    changed := changed + result_count;
  end loop;
  return changed;
end;
$fn$;

revoke all on function public.sync_group_market_visibility(uuid, text, text, boolean) from public, anon, authenticated;
grant execute on function public.sync_group_market_visibility(uuid, text, text, boolean) to service_role;

notify pgrst, 'reload schema';
