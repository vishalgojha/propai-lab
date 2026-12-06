-- Private log of public Contact clicks. No visitor phone or raw IP stored.
create table if not exists public.contact_clicks (
  id bigserial primary key,
  clicked_at timestamptz not null default now(),
  listing_id bigint not null,
  card_type text not null,
  ip_hash text,
  source text not null default 'www'
);
create index if not exists contact_clicks_listing_idx on public.contact_clicks (card_type, listing_id, clicked_at desc);
alter table public.contact_clicks enable row level security;
revoke all on public.contact_clicks from anon, authenticated;

-- Owner-only report: which source broker/group each enquiry click belongs to.
create or replace view public.contact_clicks_report with (security_invoker = true) as
select c.id, c.clicked_at, c.listing_id, c.card_type, c.ip_hash,
       l.building_name, l.locality_resolved, l.broker_name, l.broker_phone, l.group_name, l.raw_message_id
from public.contact_clicks c
join lateral (
  select building_name, locality_resolved, broker_name, broker_phone, group_name, raw_message_id from public.residential_sale_listings where c.card_type = 'residential_sale' and id = c.listing_id
  union all select building_name, locality_resolved, broker_name, broker_phone, group_name, raw_message_id from public.residential_rent_listings where c.card_type = 'residential_rent' and id = c.listing_id
  union all select building_name, locality_resolved, broker_name, broker_phone, group_name, raw_message_id from public.commercial_sale_listings where c.card_type = 'commercial_sale' and id = c.listing_id
  union all select building_name, locality_resolved, broker_name, broker_phone, group_name, raw_message_id from public.commercial_rent_listings where c.card_type = 'commercial_rent' and id = c.listing_id
) l on true;
revoke all on public.contact_clicks_report from anon, authenticated;
