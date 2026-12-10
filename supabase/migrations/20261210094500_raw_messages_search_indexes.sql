-- Trigram indexes for substring search on raw_messages.
--
-- /api/audit/search-evidence (routers/audit.py, audit_search_evidence) matches
-- `message LIKE '%term%' OR sender LIKE '%term%' OR group_name LIKE '%term%'`
-- per token. A leading-wildcard LIKE cannot use a btree index and cannot use a
-- tsvector index either, so every call was a sequential scan of the 583k-row
-- table (13.9s for a common term; the request died on the statement timeout).
--
-- pg_trgm plus three GIN trigram indexes turns that into a BitmapOr of three
-- index scans. Measured on production after this migration: the full endpoint
-- query for "offices" went from 13.9s to 0.46s warm, and "tenanted", "rented"
-- and "pre leased" now run in 0.19s, 0.40s and 0.34s.
--
-- The existing partial FTS index broker_market_text_fts_idx (GIN on
-- to_tsvector('english', message) WHERE is_group AND source='WHATSAPP' AND
-- pipeline_version='go-ingestor') already covers the cross-search corpus, so
-- this migration does not add a second tsvector index.
--
-- Apply by hand. The pooled application connection (port 6543, transaction
-- mode) caps statement_timeout at 2 minutes and does not keep a session-level
-- SET, so a concurrent build there is cancelled and leaves an invalid index.
-- Run this file on a session-mode connection (pooler port 5432) or in the
-- Supabase SQL editor with the statement timeout disabled.
set statement_timeout = 0;

create extension if not exists pg_trgm;

create index concurrently if not exists raw_messages_message_trgm_idx
  on public.raw_messages using gin (message gin_trgm_ops);

create index concurrently if not exists raw_messages_sender_trgm_idx
  on public.raw_messages using gin (sender gin_trgm_ops);

create index concurrently if not exists raw_messages_group_name_trgm_idx
  on public.raw_messages using gin (group_name gin_trgm_ops);

-- sender_phone matters for /api/external/v1/messages/search
-- (routers/external_agent.py, external_raw_message_search), whose OR covers
-- four columns. With sender_phone left out, the OR cannot become a BitmapOr:
-- the planner falls back to the tenant index and filters every row, which is
-- 10.7s for a rare term and 500s through PostgREST's 8s statement timeout.
-- With all four columns indexed the same query plans as a BitmapOr.
create index concurrently if not exists raw_messages_sender_phone_trgm_idx
  on public.raw_messages using gin (sender_phone gin_trgm_ops);
