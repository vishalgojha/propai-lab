-- Surface capture-paused state as one tenant-scoped status read.
--
-- Root cause: when a broker's group-selection confirmation goes stale (the
-- receipt's state_fingerprint is blanked by the privacy triggers whenever
-- the selection, connection, device or allowlist changes) or the Allow ack
-- is missing, the capture gate fails closed and nothing new is saved. Until
-- now nothing in the product said so: the app kept showing old data and
-- MCP/API read tools returned it without warning, so a broker (or their
-- assistant) could think the feed was current when capture had been paused
-- for days.
--
-- This function is the single source of truth for "capture needs attention":
-- the app banner, GET /api/onboarding/capture-status, the external v1 read
-- responses and the MCP read tools all read it. It reports state only; it
-- changes nothing and grants nothing.

begin;

set local lock_timeout='2s';
set local statement_timeout='15s';

create or replace function public.whatsapp_capture_attention(p_tenant uuid)
returns jsonb
language sql stable security definer set search_path=public,pg_temp as $$
with conn as (
  -- Mirror the API's _primary_group_selection_connection: among active
  -- connections prefer the one whose number actually has a group directory,
  -- then creation order, so a connected-but-empty placeholder never masks
  -- the number the broker really selects groups from.
  select c.id
  from public.org_whatsapp_connections c
  where c.organization_id = p_tenant and c.is_active
  order by (select count(*) from public.whatsapp_conversations d
             where d.tenant_id = c.organization_id
               and d.broker_id = c.broker_id
               and d.conversation_type = 'group') desc,
           c.created_at asc nulls last,
           c.id asc
  limit 1
), eval as (
  select
    (select id from conn) as connection_id,
    coalesce((select (public.whatsapp_group_selection_state(p_tenant, (select id from conn)) ->> 'complete')::boolean), false) as complete,
    coalesce((select (r.state_fingerprint <> '' and r.capture_consent_version = 'broker-group-capture-v1')
              from public.whatsapp_group_selection_receipts r
              where r.organization_id = p_tenant
                and r.whatsapp_connection_id = (select id from conn)), false) as consent,
    coalesce((select count(*) from public.organization_group_connections g
              where g.organization_id = p_tenant
                and g.whatsapp_connection_id = (select id from conn)
                and g.is_active and not coalesce(g.opted_out, false)), 0) as selected
)
select jsonb_build_object(
  'status', case
    when connection_id is null then 'no_connection'
    when complete and consent then 'active'
    else 'pending_confirmation' end,
  'capture_paused', connection_id is not null and not (complete and consent),
  'connection_id', connection_id,
  'confirmation_complete', complete,
  'capture_consent_active', consent,
  'selected_group_count', selected,
  'message', case
    when connection_id is null then ''
    when complete and consent then ''
    else 'WhatsApp group capture is paused. Open PropAI, tap Allow and confirm your group selection to resume fresh capture.' end
) from eval;
$$;

comment on function public.whatsapp_capture_attention(uuid) is
  'Tenant-scoped capture-paused status for the app banner, REST and MCP. Read-only: reports pending Allow + group-selection confirmation so stale data is never served silently.';

commit;
