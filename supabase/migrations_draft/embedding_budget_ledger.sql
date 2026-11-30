-- Additive only. Durable, atomic spend ceiling for third-party embedding providers (Sarvam).
-- NOT applied to production; needs explicit approval.
create table if not exists public.embedding_budget_grants (
  grant_id text primary key,
  provider text not null,
  ceiling_micro_inr bigint not null check (ceiling_micro_inr >= 0),
  rate_micro_inr_per_token bigint not null check (rate_micro_inr_per_token > 0),
  committed_micro_inr bigint not null default 0 check (committed_micro_inr >= 0),
  halted boolean not null default false,
  halt_reason text,
  note text,
  created_at timestamptz not null default now()
);
create table if not exists public.embedding_budget_reservations (
  id bigserial primary key,
  grant_id text not null references public.embedding_budget_grants(grant_id),
  tokens_reserved bigint not null check (tokens_reserved > 0),
  micro_inr_reserved bigint not null,
  status text not null default 'reserved' check (status in ('reserved','settled')),
  anomaly text,
  created_at timestamptz not null default now(),
  settled_at timestamptz
);
alter table public.embedding_budget_grants enable row level security;
alter table public.embedding_budget_reservations enable row level security;
revoke all on public.embedding_budget_grants, public.embedding_budget_reservations from public, anon, authenticated;

create or replace function public.reserve_embedding_budget(p_grant text, p_tokens bigint)
returns bigint language plpgsql security definer set search_path = public as $$
declare g public.embedding_budget_grants; cost bigint; rid bigint;
begin
  if p_tokens is null or p_tokens <= 0 then return null; end if;
  select * into g from public.embedding_budget_grants where grant_id = p_grant for update;
  if not found or g.halted then return null; end if;   -- unknown grant or halted until reconciled: fail closed
  cost := p_tokens * g.rate_micro_inr_per_token;
  if g.committed_micro_inr + cost > g.ceiling_micro_inr then return null; end if;
  update public.embedding_budget_grants set committed_micro_inr = committed_micro_inr + cost where grant_id = p_grant;
  insert into public.embedding_budget_reservations(grant_id, tokens_reserved, micro_inr_reserved)
    values (p_grant, p_tokens, cost) returning id into rid;
  return rid;
end $$;

-- Returns: settled | noop | invalid_usage | halted. Only a valid usage <= reserved refunds anything.
create or replace function public.settle_embedding_budget(p_grant text, p_reservation bigint, p_actual_tokens bigint)
returns text language plpgsql security definer set search_path = public as $$
declare r public.embedding_budget_reservations; g public.embedding_budget_grants; refund bigint;
begin
  select * into r from public.embedding_budget_reservations
    where id = p_reservation and grant_id = p_grant and status = 'reserved' for update;   -- wrong grant or replay: noop
  if not found then return 'noop'; end if;
  select * into g from public.embedding_budget_grants where grant_id = p_grant for update;
  if p_actual_tokens is null or p_actual_tokens < 0 then
    update public.embedding_budget_reservations set anomaly = 'invalid_usage' where id = r.id;   -- stays fully counted
    return 'invalid_usage';
  end if;
  if p_actual_tokens > r.tokens_reserved then
    -- provider billed more than our upper bound: the bound is wrong. Keep full cost, halt the grant until a human reconciles.
    update public.embedding_budget_reservations set anomaly = 'over_bound' where id = r.id;
    update public.embedding_budget_grants set halted = true, halt_reason = 'usage exceeded reserved bound on reservation ' || r.id where grant_id = p_grant;
    return 'halted';
  end if;
  refund := r.micro_inr_reserved - p_actual_tokens * g.rate_micro_inr_per_token;
  update public.embedding_budget_grants set committed_micro_inr = committed_micro_inr - refund where grant_id = p_grant;
  update public.embedding_budget_reservations set status = 'settled', settled_at = now(), micro_inr_reserved = p_actual_tokens * g.rate_micro_inr_per_token where id = r.id;
  return 'settled';
end $$;

revoke all on function public.reserve_embedding_budget(text, bigint), public.settle_embedding_budget(text, bigint, bigint) from public, anon, authenticated;
grant execute on function public.reserve_embedding_budget(text, bigint), public.settle_embedding_budget(text, bigint, bigint) to service_role;
-- Seed (run ONLY after explicit approval, as a separate statement after the schema above):
-- Ceiling: Rs 1,200 = 1,200,000,000 micro-INR. Rate: Rs 2 per 1M tokens = 2 micro-INR per token (=> 600,000,000 tokens max).
-- committed_micro_inr starts at 100,000 (Rs 0.10): a named conservative RESERVE for the earlier ~685-token test (estimated cost 1,370 micro-INR),
-- not a measured charge. Grant id must equal SEMANTIC_BUDGET_GRANT on every Sarvam caller.
-- insert into public.embedding_budget_grants(grant_id, provider, ceiling_micro_inr, rate_micro_inr_per_token, committed_micro_inr, note)
--   values ('sarvam-1200-inr-2026-11', 'sarvam', 1200000000, 2, 100000, 'user-approved cumulative ceiling; 04:42:34 "Use full 1200"; prior-test reserve');
-- To reconcile after a halt (human only): update public.embedding_budget_grants set halted=false, halt_reason=null where grant_id='...';
