-- Broker referrals: personal link, attribution at signup, +15 trial days for
-- both sides once the referred workspace connects WhatsApp. Referrer cap: 6.
alter table public.organizations
  add column if not exists referral_code text,
  add column if not exists referred_by_org uuid references public.organizations(id) on delete set null,
  add column if not exists trial_bonus_days integer not null default 0;
create unique index if not exists idx_organizations_referral_code
  on public.organizations(referral_code) where referral_code is not null;

create table if not exists public.referrals (
  id uuid primary key default gen_random_uuid(),
  referrer_org uuid not null references public.organizations(id) on delete cascade,
  referred_org uuid not null unique references public.organizations(id) on delete cascade,
  code text not null,
  referred_phone text,
  status text not null default 'signed_up'
    check (status in ('signed_up', 'rewarded', 'capped', 'rejected')),
  reason text not null default '',
  created_at timestamptz not null default now(),
  connected_at timestamptz,
  rewarded_at timestamptz
);
create index if not exists idx_referrals_referrer on public.referrals(referrer_org);
create unique index if not exists idx_referrals_phone_once
  on public.referrals(referred_phone) where referred_phone is not null and status <> 'rejected';
alter table public.referrals enable row level security;

create or replace function public.grant_referral_reward(p_referred_org uuid)
returns jsonb
language plpgsql
security invoker
set search_path = public, extensions
as $$
declare
  r public.referrals%rowtype;
  rewarded_count integer;
  bonus integer := 15;
  cap integer := 6;
begin
  select * into r from referrals where referred_org = p_referred_org for update;
  if not found then return jsonb_build_object('granted', false, 'reason', 'no_referral'); end if;
  if r.status <> 'signed_up' then return jsonb_build_object('granted', false, 'reason', r.status); end if;
  -- serialize per referrer so the cap cannot be beaten by two connects at once
  perform 1 from organizations where id = r.referrer_org for update;
  select count(*) into rewarded_count from referrals where referrer_org = r.referrer_org and status = 'rewarded';

  update organizations set
    trial_bonus_days = trial_bonus_days + bonus,
    mcp_trial_ends_at = case when mcp_trial_ends_at is not null
      then greatest(mcp_trial_ends_at, now()) + make_interval(days => bonus) else null end
  where id = r.referred_org;

  if rewarded_count < cap then
    update organizations set
      trial_bonus_days = trial_bonus_days + bonus,
      mcp_trial_ends_at = case when mcp_trial_ends_at is not null
        then greatest(mcp_trial_ends_at, now()) + make_interval(days => bonus) else null end
    where id = r.referrer_org;
    update referrals set status = 'rewarded', connected_at = now(), rewarded_at = now() where id = r.id;
    return jsonb_build_object('granted', true, 'referrer_rewarded', true);
  end if;
  update referrals set status = 'capped', connected_at = now(), rewarded_at = now(),
    reason = 'referrer reached cap of 6; new user still rewarded' where id = r.id;
  return jsonb_build_object('granted', true, 'referrer_rewarded', false);
end;
$$;
revoke all on function public.grant_referral_reward(uuid) from public, anon, authenticated;
grant execute on function public.grant_referral_reward(uuid) to service_role;
