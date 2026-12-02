-- Prevent concurrent tenant-resolution requests from creating duplicate
-- unpaired WhatsApp cards. The API has several workers, so a Python lock is
-- not sufficient for this check-then-insert path.
begin;
set local lock_timeout = '2s';
set local statement_timeout = '15s';

-- Remove only malformed legacy connection rows that cannot be valid WhatsApp
-- identities and are not registered in the workspace phone directory. Valid
-- saved numbers and Unpaired:* QR placeholders are retained.
delete from public.org_whatsapp_connections as connection
where connection.phone_number not ilike 'Unpaired:%'
  and length(regexp_replace(connection.phone_number, '\D', '', 'g')) < 10
  and not exists (
      select 1
      from public.org_whatsapp_phone_directory as directory
      where directory.organization_id = connection.organization_id
        and directory.broker_id = connection.broker_id
  );

-- Keep at most one automatic placeholder per workspace. Preserve the oldest
-- row so any existing broker/device linkage remains attached to the survivor.
with duplicate_placeholders as (
    select id,
           row_number() over (
               partition by organization_id
               order by created_at, id
           ) as position
    from public.org_whatsapp_connections
    where phone_number ilike 'Unpaired:%'
)
delete from public.org_whatsapp_connections as connection
using duplicate_placeholders as duplicate
where connection.id = duplicate.id
  and duplicate.position > 1;

create unique index if not exists uq_org_whatsapp_one_unpaired_placeholder
on public.org_whatsapp_connections (organization_id)
where phone_number ilike 'Unpaired:%';

create or replace function public.add_unpaired_whatsapp_connection_once(
    p_org uuid,
    p_broker_id text
)
returns setof public.org_whatsapp_connections
language plpgsql
security invoker
set search_path = public, pg_temp
as $$
declare
    existing public.org_whatsapp_connections;
begin
    if p_org is null or nullif(trim(p_broker_id), '') is null then
        raise exception 'Organization and broker id are required';
    end if;

    perform pg_advisory_xact_lock(hashtextextended(p_org::text, 0));

    select * into existing
    from public.org_whatsapp_connections
    where organization_id = p_org
      and (phone_number is null or phone_number = '' or phone_number ilike 'Unpaired:%')
    order by created_at, id
    limit 1;

    if found then
        return next existing;
        return;
    end if;

    insert into public.org_whatsapp_connections (
        organization_id,
        phone_number,
        instance_name,
        broker_id,
        extraction_status
    ) values (
        p_org,
        'Unpaired:' || p_org::text,
        '',
        p_broker_id,
        'stopped'
    )
    returning * into existing;

    return next existing;
end;
$$;

revoke all on function public.add_unpaired_whatsapp_connection_once(uuid, text)
    from public, anon, authenticated;
grant execute on function public.add_unpaired_whatsapp_connection_once(uuid, text)
    to service_role;

notify pgrst, 'reload schema';
commit;
