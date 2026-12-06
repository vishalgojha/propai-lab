# Chariot archive drop - dropped FK constraints (restore reference)

Date: 2026-12-06 ~14:20 IST. Database: Supabase project "Chariot Realty"
(ref zylfsrdhnbiptpiaecqp), NOT the PropAI database.

To drop the frozen archive table `public.chariot_whatsapp_messages`
(196,035 rows, Nov 2-23 2026, approved by Vishal 14:18 IST), 8 foreign-key
constraints on the retained frozen chariot_* tables had to be dropped first.
No data was deleted from those tables; only the constraints were removed.
The archive table itself is NOT recoverable.

If these tables ever matter again and the constraints should be restored,
note they all referenced the now-deleted archive table, so restoration only
makes sense alongside a rebuilt `chariot_whatsapp_messages` (id bigint
primary key). Restore SQL:

```sql
alter table public.chariot_residential_sale_listings
  add constraint chariot_residential_sale_listings_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
alter table public.chariot_residential_rent_listings
  add constraint chariot_residential_rent_listings_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
alter table public.chariot_commercial_sale_listings
  add constraint chariot_commercial_sale_listings_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
alter table public.chariot_commercial_rent_listings
  add constraint chariot_commercial_rent_listings_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
alter table public.chariot_residential_sale_requirements
  add constraint chariot_residential_sale_requirements_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
alter table public.chariot_residential_rent_requirements
  add constraint chariot_residential_rent_requirements_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
alter table public.chariot_commercial_sale_requirements
  add constraint chariot_commercial_sale_requirements_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
alter table public.chariot_commercial_rent_requirements
  add constraint chariot_commercial_rent_requirements_raw_message_id_fkey
  foreign key (raw_message_id) references public.chariot_whatsapp_messages (id);
```

(Constraint names and owning tables are exact, from Postgres's own dependency
error at drop time; column `raw_message_id` and referenced PK `id` follow the
default `<table>_<col>_fkey` naming those names encode.)
