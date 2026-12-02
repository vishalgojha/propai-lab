-- Durable pairing-attempt state. Pairing status used to live only in
-- per-process memory on the API, which runs several uvicorn workers: a status
-- poll landing on a different worker saw nothing, and any restart wiped
-- in-flight attempts. This table is the cross-worker source of truth and the
-- audit log of every pairing attempt and its outcome.
create table if not exists whatsapp_pairing_attempts (
  id bigint generated always as identity primary key,
  phone_id bigint not null,
  organization_id uuid,
  broker_id text,
  state text not null default 'generating',
  result jsonb,
  error text,
  error_code text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists whatsapp_pairing_attempts_phone_id_idx
  on whatsapp_pairing_attempts (phone_id, id desc);
