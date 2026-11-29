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


## Update 2026-11-30 (live schema read-only inspection + tested chunked design)
Live production schema (Supabase project propai-lab, read-only metadata queries in the SQL editor, no tenant data read):
- whatsapp_conversations / group_members columns and unique keys match the repo migrations; owner postgres, RLS on, not forced.
- group_snapshot_state, directory_seq and any apply_group* function do NOT exist yet.
- Roles anon, authenticated, service_role, postgres exist. authenticator has statement_timeout=8s and lock_timeout=8s; service_role has no override.
- group_members has a live BEFORE INSERT/UPDATE trigger (trg_enrich_group_member_display_name) that does contact lookups per written row, and
  whatsapp_conversations has the updated_at trigger. The design therefore chunks the work (default 25 groups per call, env PROPAI_GROUP_DIRECTORY_CHUNK)
  and only inserts missing / updates changed members.
- Plain function-level `set statement_timeout` does not extend an already armed timer (tested locally); PostgREST 12.2+ hoists it. Chunking avoids depending on that.
- Calls: apply_group_chunk (atomic per chunk, per-row seq gate + stale-unlisted-row skip) then finalize_group_snapshot (prune + last_seq, only after all chunks).
