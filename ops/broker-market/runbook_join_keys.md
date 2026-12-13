# Runbook: market cross-search join keys

Status: **not approved, not run**. Written 2026-12-13 after a one-shot attempt
(adding stored generated columns plus the index in a single transaction) held an
ACCESS EXCLUSIVE lock on `raw_messages` for over seven minutes, stalled ingestion
and had to be killed by restarting the project. That approach is abandoned. This
is the replacement, in three separate steps, each individually reversible, none
of which holds a long lock on the table.

Nothing here is applied. Each step ends with a verification and a revert, and the
next step is only taken if the previous one verifies clean.

---

## Step 0 — baseline, before touching anything

Record, in this order, so the comparison after the change is like for like:

| shape | call |
| --- | --- |
| four criteria | `market/search` `{"locality":"Bandra","bedrooms":3,"transaction":"rent","property_type":"apartment","days":30,"limit":20}` |
| one criterion | `market/search` `{"locality":"Bandra","days":2,"limit":20}` |
| rare term | `market/search` `{"building":"Kalpataru Avana","days":30,"limit":20}` (191 matching messages in the window) |
| messages/search | `messages/search?q=bandra&limit=3` |

Run each three times and keep every number, not the best one. Also record, from
the database: `EXPLAIN (ANALYZE, BUFFERS)` of the four-criteria call, so the plan
shape before and after can be compared rather than just the clock.

Baseline on record for 2026-12-13 (database execution, HTTP where noted):

- four criteria: 503 search_timeout at 14.7s and 14.6s over HTTP; 86.4s of
  database execution when run uncapped
- one criterion: 200 at 14.3s and 6.3s over HTTP; 7.5s of database execution
- rare term: 72.9s of database execution
- messages/search: 200 at 21.5s and 13.2s for three rows

Revert: nothing to revert.

---

## Step 1 — add the two columns as ordinary nullable columns

```sql
begin;
set local lock_timeout = '5s';
alter table public.raw_messages
  add column if not exists broker_market_broker_id text,
  add column if not exists broker_market_group_jid text;
commit;
```

Lock: ACCESS EXCLUSIVE, but only for the moment the catalogue entry is written.
No default, no generated expression, so there is no table rewrite. Expected
duration: milliseconds. If the lock cannot be taken within 5s the statement
fails and nothing happens, which is the point of the `lock_timeout`.

Every row reads NULL until Step 2, so nothing may depend on these columns yet.
The search function is untouched at this stage and keeps using the expressions.

Verify:

```sql
select count(*) from pg_attribute
where attrelid = 'public.raw_messages'::regclass
  and attname in ('broker_market_broker_id', 'broker_market_group_jid')
  and not attisdropped;   -- expect 2
```

Revert:

```sql
alter table public.raw_messages
  drop column if exists broker_market_group_jid,
  drop column if exists broker_market_broker_id;
```

Dropping a column is also metadata only.

---

## Step 2 — trigger, then batched backfill

### 2a. Trigger so new rows are filled while the backfill runs

```sql
create or replace function public.raw_messages_broker_market_keys()
returns trigger language plpgsql as $$
begin
  new.broker_market_broker_id := split_part(new.event_id, ':', 1);
  new.broker_market_group_jid := (new.raw_payload #>> '{data,key,remoteJid}');
  return new;
end $$;

create trigger raw_messages_broker_market_keys_fill
before insert or update of event_id, raw_payload on public.raw_messages
for each row execute function public.raw_messages_broker_market_keys();
```

Lock: the trigger creation takes a brief ACCESS EXCLUSIVE on the table to
install the trigger; milliseconds. After that, every insert pays two cheap
expressions per row — that is the ingestor's normal write path, so watch insert
latency for a minute after installing it.

### 2b. Backfill in batches

```sql
-- run repeatedly until it returns 0
with batch as (
  select id from public.raw_messages
  where broker_market_broker_id is null
  order by id
  limit 2000
  for update skip locked
)
update public.raw_messages r
set broker_market_broker_id = split_part(r.event_id, ':', 1),
    broker_market_group_jid = (r.raw_payload #>> '{data,key,remoteJid}')
from batch where r.id = batch.id
returning r.id;
```

Batch size 2,000 rows, pause 200ms between batches. Expected: roughly 334
batches for 667,000 rows, so several minutes of wall clock, but each batch holds
row locks only, never a table lock, and the ingestor keeps writing throughout.
Watch for lock contention on `raw_messages` between batches; if inserts start
waiting, halve the batch size.

Verify:

```sql
select count(*) filter (where broker_market_broker_id is null) as broker_nulls,
       count(*) filter (where broker_market_group_jid is null) as jid_nulls,
       count(*) as total
from public.raw_messages;
```

Expect zero nulls, except for rows whose `raw_payload` genuinely has no
`data.key.remoteJid` — those are legitimately null and must be counted, not
chased.

Revert:

```sql
drop trigger if exists raw_messages_broker_market_keys_fill on public.raw_messages;
drop function if exists public.raw_messages_broker_market_keys();
update public.raw_messages
set broker_market_broker_id = null, broker_market_group_jid = null
where broker_market_broker_id is not null or broker_market_group_jid is not null;
```

The `update` is a large write; if a full revert is needed, dropping the columns
in Step 1's revert is cheaper and achieves the same end state.

---

## Step 3 — index, built concurrently

```sql
create index concurrently if not exists broker_market_join_keys_idx
  on public.raw_messages (broker_market_group_jid, broker_market_broker_id,
                          "timestamp" desc, id desc)
  where is_group is true and source = 'WHATSAPP'
    and pipeline_version = 'go-ingestor';
```

Lock: SHARE UPDATE EXCLUSIVE. Blocks other DDL and vacuum, not reads or writes.
Expected duration: one to three minutes on this table for a partial index; it
runs in the background and the API stays up. If it fails it leaves an INVALID
index, which is inert — drop it with `drop index concurrently` and retry.

Verify:

```sql
select c.relname, i.indisvalid, i.indisready
from pg_index i join pg_class c on c.oid = i.indexrelid
where c.relname = 'broker_market_join_keys_idx';   -- both true
```

Revert:

```sql
drop index concurrently if exists public.broker_market_join_keys_idx;
```

---

## Step 4 — point the search at the new columns

Only after Steps 1-3 verify. This is a function replace, no table work:

- join `org_whatsapp_connections` on `c.broker_id = r.broker_market_broker_id`
  instead of `split_part(r.event_id, ':', 1)`
- join `broker_market_raw_source_consents` on
  `consent.group_jid = r.broker_market_group_jid` instead of the JSON extraction
- everything else byte-identical: same text predicate, same regex, same per-group
  filter, same cursor, same ordering, same limit

Lock: exclusive on the function for the instant of the replace. No table lock.

Revert: re-run the definition currently in production
(`ops/broker-market/revert_search_ilike.sql` is the ILIKE-era definition; keep a
copy of whatever is live immediately before Step 4 as its own file).

---

## Step 5 — measurement and the decision

Run the four Step 0 shapes again, three times each, plus the plan shape. Then:

- four criteria must be under 3 seconds of database execution
- one criterion must be comfortably under it
- rare term must be no worse than 72.9s baseline, ideally much better
- messages/search must not regress

Row parity: for each of the four shapes, compare the returned ids against the
baseline capture from Step 0, not just the count. Same ids in the same order.

If the bar is missed, revert in reverse order — Step 4 (function back), Step 3
(drop index concurrently), Step 2 (drop trigger and function; leave the columns),
and report the numbers. The columns are harmless when unused and can be dropped
later without pressure.

---

## What this does not fix

If the join keys alone do not bring the four-criteria case under three seconds,
the remaining cost is the text predicate being evaluated per candidate row over
the whole corpus. The measured floor for the filter alone is 0.54-0.88s, so
there is room, but the next lever would be the filter expression itself and that
is a different change with its own measurement.
