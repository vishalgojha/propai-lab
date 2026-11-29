# Group directory snapshot ordering (DESIGN, offline; nothing applied)

Problem: a client timeout does not stop server-side persistence, so a retry (or a newer snapshot) can run
concurrently with a slow older one. API workers = 4, so memory locks do not help. PostgREST writes are
separate requests, so a lock must live in the database.

## Smallest complete design
1. Ingestor stamps each snapshot with `snapshot_seq` = unix-nanoseconds taken when GetJoinedGroups returns
   (singleton process, per-broker single-flight, so strictly increasing per broker; clock step-back across a restart
   is the only risk, covered by treating equal/lower as stale, which only drops a snapshot, never deletes).
2. One Postgres function `apply_group_directory_snapshot(p_tenant uuid, p_broker text, p_seq bigint, p_instance text, p_groups jsonb)`:
   - `pg_advisory_xact_lock(hashtextextended(p_tenant::text || ':' || p_broker, 0))` serialises writers per broker/tenant.
   - Compare-and-set on `group_snapshot_state(tenant_id, broker_id, last_seq)`: if p_seq <= last_seq return `{status:"stale"}` with ZERO writes.
   - Otherwise, in the same transaction: upsert whatsapp_conversations, upsert group_members + prune members per group,
     prune absent group conversations (only if jsonb array non-empty), set last_seq = p_seq.
   - Any error rolls back the whole snapshot: no partial directory, no prune on failure.
3. API: full-snapshot webhook calls the RPC once (instead of ~N*4 REST calls: also removes the 60s processing risk);
   returns 200 for applied or stale (stale is not an error, retrying it is pointless), 503 on RPC error so the ingestor retries.
4. Ingestor: unchanged retry (bounded 5) plus `snapshot_seq` in the payload.

## Schema change needing approval (not executed)
- New table `public.group_snapshot_state` (tenant_id uuid, broker_id text, last_seq bigint, updated_at) PK (tenant_id, broker_id).
- New function above (SECURITY DEFINER, execute granted to service role only).
- No existing table altered, no data deleted by the migration.
- DRAFT SQL: supabase/migrations_draft/group_directory_snapshot.sql. NOT TESTED: no Postgres server in the build environment
  (psql client only). It must be run against a scratch database before approval; do not apply to production untested.

## Tests required before deploy
- SQL (scratch Postgres): stale seq writes nothing; two concurrent calls serialise (second sees first's last_seq);
  failure mid-way rolls back (no partial rows, no prune); empty groups array never prunes; idempotent re-run.
- Python (fake rpc): 200 on applied/stale, 503 on error, payload seq passed through.
- Go: payload carries monotonic seq.

## Not solved
- Members/names written by direct non-snapshot events (group joined/updated single-group events) are outside this lock.
- Does not prove the cause of any one account's missing groups.
