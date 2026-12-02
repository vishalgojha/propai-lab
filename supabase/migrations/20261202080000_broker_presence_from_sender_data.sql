-- Keep broker profiles fresh from saved GROUP messages using plain sender data
-- only (phone, display name, group, message time). No model extraction, no spend.
create table if not exists public.broker_presence (
    identity_key  text primary key,
    phone         text not null,
    name          text,
    first_seen_at timestamptz,
    last_seen_at  timestamptz,
    updated_at    timestamptz not null default now()
);
create table if not exists public.broker_presence_groups (
    identity_key text not null,
    group_name   text not null,
    last_seen_at timestamptz,
    primary key (identity_key, group_name)
);
create table if not exists public.broker_presence_state (
    id int primary key default 1 check (id = 1),
    watermark timestamptz
);
alter table public.broker_presence enable row level security;
alter table public.broker_presence_groups enable row level security;
alter table public.broker_presence_state enable row level security;

create or replace function public.refresh_broker_presence(p_from timestamptz default null, p_to timestamptz default null)
returns jsonb
language plpgsql
security invoker
set search_path = public, extensions
as $$
declare
    v_from timestamptz;
    v_to timestamptz := coalesce(p_to, now());
    v_touched integer := 0;
begin
    if p_from is not null then
        v_from := p_from;
    else
        -- 1 hour overlap so late-synced rows are not missed; upserts are idempotent.
        select watermark - interval '1 hour' into v_from from broker_presence_state where id = 1;
        v_from := coalesce(v_from, '-infinity'::timestamptz);
    end if;

    create temp table _bp_src on commit drop as
    select right(regexp_replace(sender_phone, '\D', '', 'g'), 10) as phone,
           sender, btrim(group_name) as group_name, "timestamp" as ts
      from raw_messages
     where "timestamp" > v_from and "timestamp" <= v_to
       and nullif(btrim(group_name), '') is not null
       and length(regexp_replace(coalesce(sender_phone, ''), '\D', '', 'g')) >= 10;

    insert into broker_presence_groups (identity_key, group_name, last_seen_at)
    select 'phone:' || phone, group_name, max(ts) from _bp_src group by phone, group_name
    on conflict (identity_key, group_name) do update
       set last_seen_at = greatest(broker_presence_groups.last_seen_at, excluded.last_seen_at);

    insert into broker_presence (identity_key, phone, name, first_seen_at, last_seen_at, updated_at)
    select 'phone:' || phone, phone,
           (array_agg(nullif(btrim(sender), '') order by ts desc) filter (where nullif(btrim(sender), '') is not null))[1],
           min(ts), max(ts), now()
      from _bp_src group by phone
    on conflict (identity_key) do update set
       name = coalesce(excluded.name, broker_presence.name),
       first_seen_at = least(broker_presence.first_seen_at, excluded.first_seen_at),
       last_seen_at = greatest(broker_presence.last_seen_at, excluded.last_seen_at),
       updated_at = now();
    get diagnostics v_touched = row_count;

    -- Push into the broker directory: last seen, first seen, group presence.
    -- New senders get a profile row (name and phone only); typed counts stay as
    -- the extraction pipeline leaves them.
    insert into brokers (identity_key, canonical_name, primary_phone, first_seen_at, last_seen_at, group_count)
    select p.identity_key, coalesce(p.name, p.phone), p.phone, p.first_seen_at, p.last_seen_at,
           (select count(*) from broker_presence_groups g where g.identity_key = p.identity_key)
      from broker_presence p
     where p.identity_key in (select 'phone:' || phone from _bp_src)
    on conflict (identity_key) do update set
       last_seen_at = greatest(brokers.last_seen_at, excluded.last_seen_at),
       first_seen_at = least(brokers.first_seen_at, excluded.first_seen_at),
       group_count = greatest(brokers.group_count, excluded.group_count),
       primary_phone = coalesce(brokers.primary_phone, excluded.primary_phone),
       updated_at = now();

    if p_from is null then
        insert into broker_presence_state (id, watermark) values (1, v_to)
        on conflict (id) do update set watermark = greatest(broker_presence_state.watermark, excluded.watermark);
    end if;
    return jsonb_build_object('senders_touched', v_touched, 'from', v_from, 'to', v_to);
end;
$$;
revoke all on function public.refresh_broker_presence(timestamptz, timestamptz) from public, anon, authenticated;
grant execute on function public.refresh_broker_presence(timestamptz, timestamptz) to service_role;
