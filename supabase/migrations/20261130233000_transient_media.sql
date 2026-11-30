-- Transient group media: images/documents on captured group messages are
-- stored short-lived (72h TTL) for agent text extraction, then deleted on
-- write-back, by the hourly sweeper, or by the 30-day backstop.
alter table public.raw_messages
  add column if not exists media_caption text,
  add column if not exists media_text text,
  add column if not exists media_text_by text,
  add column if not exists media_expires_at timestamptz,
  add column if not exists media_deleted_at timestamptz;

create index if not exists raw_messages_media_sweep_idx
  on public.raw_messages (media_expires_at)
  where media_deleted_at is null and media_expires_at is not null;
