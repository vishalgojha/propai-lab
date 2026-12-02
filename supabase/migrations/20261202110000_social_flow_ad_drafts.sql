-- Ad drafts written by the broker's own assistant over MCP. Drafts only:
-- nothing here is sent to Meta. Service-role access; RLS on with no policies.
create table if not exists public.social_flow_ad_drafts (
  id uuid primary key default gen_random_uuid(),
  tenant_id uuid not null references public.organizations(id) on delete cascade,
  title text not null,
  listing_ref text,
  headline text,
  primary_text text,
  description text,
  call_to_action text,
  audience text,
  daily_budget_note text,
  notes text,
  status text not null default 'draft' check (status in ('draft', 'archived')),
  created_at timestamptz not null default now()
);
create index if not exists idx_social_flow_ad_drafts_tenant on public.social_flow_ad_drafts(tenant_id, created_at desc);
alter table public.social_flow_ad_drafts enable row level security;
