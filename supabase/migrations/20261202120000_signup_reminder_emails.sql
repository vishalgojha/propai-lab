-- Ledger for signup setup-reminder emails. One row per (organization, stage).
-- stage: 'day1', 'day3', or 'optout' (owner used the unsubscribe link).
-- Written only by the API service role. No message or group content stored.
create table if not exists public.signup_reminder_emails (
  organization_id uuid not null,
  stage text not null check (stage in ('day1','day3','optout')),
  created_at timestamptz not null default now(),
  primary key (organization_id, stage)
);
alter table public.signup_reminder_emails enable row level security;
