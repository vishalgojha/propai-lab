-- Captured from production 2026-12-14 11:17 IST via pg_get_viewdef(..., true).
-- This is the live definition, kept so a revert is a copy-paste and not a
-- memory exercise. Restoring it is `create or replace view ... as <body>`.
--
-- Note for the join-key work: this view is a UNION ALL of two branches.
--   branch 1 (WhatsApp group rows) is the expensive one and the only one the
--     proposed partial index on raw_messages covers;
--   branch 2 (BROKER_SUBMITTED) has is_group IS NOT TRUE, so the index
--     predicate excludes it and the planner will keep scanning for it.
-- The index predicate uses the first three predicates of branch 1 verbatim:
--   r.is_group IS TRUE AND r.source = 'WHATSAPP' AND r.pipeline_version = 'go-ingestor'
-- Every other branch-1 predicate references c or consent and cannot appear in
-- an index on raw_messages.

SELECT r.id AS raw_id, r.message AS body, r."timestamp" AS posted_at, r.sender_phone, r.sender_jid
FROM raw_messages r
JOIN org_whatsapp_connections c
  ON c.organization_id = r.tenant_id
 AND c.broker_id = split_part(r.event_id, ':'::text, 1)
 AND c.is_active IS TRUE
JOIN broker_market_raw_source_consents consent
  ON consent.organization_id = r.tenant_id
 AND consent.whatsapp_connection_id = c.id
 AND consent.broker_id = c.broker_id
 AND consent.group_jid = (r.raw_payload #>> '{data,key,remoteJid}'::text[])
WHERE r.is_group IS TRUE
  AND r.source = 'WHATSAPP'::text
  AND r.pipeline_version = 'go-ingestor'::text
  AND (r.raw_payload #>> '{data,source}'::text[]) IS DISTINCT FROM 'history_sync'::text
  AND consent.group_jid ~ '^[0-9-]+@g\.us$'::text
  AND split_part(r.message_uid, ':'::text, 1) = c.broker_id
  AND split_part(r.message_uid, ':'::text, 2) = consent.group_jid
  AND split_part(r.message_uid, ':'::text, 3) <> ''::text
  AND r.event_id = ((c.broker_id || ':'::text) || split_part(r.message_uid, ':'::text, 3))
  AND r.message_uid = ((((c.broker_id || ':'::text) || consent.group_jid) || ':'::text) || split_part(r.message_uid, ':'::text, 3))
  AND NOT (EXISTS (
        SELECT 1 FROM organization_group_connections privacy
        WHERE privacy.organization_id = c.organization_id
          AND privacy.whatsapp_connection_id = c.id
          AND privacy.group_jid = consent.group_jid
          AND privacy.opted_out IS TRUE))
  AND consent.version = 'broker-property-cross-search-v2'::text
  AND consent.revoked_at IS NULL
  AND r.synced_at >= consent.confirmed_at
  AND r."timestamp" >= consent.confirmed_at
UNION ALL
SELECT r.id AS raw_id, r.message AS body, r."timestamp" AS posted_at, NULL::text AS sender_phone, NULL::text AS sender_jid
FROM raw_messages r
JOIN broker_submitted_post_shares sh
  ON sh.raw_message_id = r.id
 AND sh.organization_id = r.tenant_id
WHERE r.source = 'BROKER_SUBMITTED'::text
  AND r.is_group IS NOT TRUE
  AND sh.revoked_at IS NULL
  AND sh.version = 'broker-submitted-post-share-v1'::text;
