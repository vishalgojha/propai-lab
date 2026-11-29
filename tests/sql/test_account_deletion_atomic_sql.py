"""delete_workspace_atomic on a LOCAL scratch Postgres built from production schema metadata. Never touches production.
Run: /tmp/pgv/bin/python -m pytest tests/sql/test_account_deletion_atomic_sql.py -q"""
import json, pathlib, threading, uuid
import pytest

pgserver = pytest.importorskip("pgserver")
psycopg2 = pytest.importorskip("psycopg2")
import account_deletion as ad

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIX = ROOT / "tests/fixtures"
LIVE, ORGFK = {}, {}
for tok in (FIX / "live_schema_meta_20261130.txt").read_text().split():
    p = tok.split("|")
    if len(p) == 4:
        LIVE[p[0]] = p[1].split(",") if p[1] else []
        ORGFK[p[0]] = [x for x in p[2].split(",") if "->organizations:" in x]
ACT = {"a": "NO ACTION", "c": "CASCADE", "n": "SET NULL", "r": "RESTRICT"}
O1, O2, USER, OTHER = (str(uuid.uuid4()) for _ in range(4))
RAW = {O1: 1001, O2: 2002}
GC = {O1: 5001, O2: 5002}   # live raw_messages.id is bigint
DEV1, DEV2 = "111:5@s.whatsapp.net", "222:6@s.whatsapp.net"
B1, B2 = "phone-aaa", "phone-bbb"


def rid(*k):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join(k)))


@pytest.fixture()
def dsn(tmp_path_factory):
    srv = pgserver.get_server(tmp_path_factory.mktemp("pg"))
    uri = srv.get_uri()
    c = psycopg2.connect(uri); c.autocommit = True
    cur = c.cursor()
    cur.execute("do $$ begin if not exists (select 1 from pg_roles where rolname='service_role') then create role service_role nologin; end if; if not exists (select 1 from pg_roles where rolname='anon') then create role anon nologin; end if; if not exists (select 1 from pg_roles where rolname='authenticated') then create role authenticated nologin; end if; end $$")
    cur.execute("create schema if not exists auth; create table auth.users(id uuid primary key)")
    cur.execute("create table organizations(id uuid primary key)")
    cur.execute("create table organization_members(id serial primary key, organization_id uuid not null references organizations(id), user_id uuid, is_active boolean default true)")
    cur.execute("create table user_profiles(id uuid primary key, auth_user_id uuid, tenant_id uuid references organizations(id))")
    for t, cols in ad.TABLES.items():
        cur.execute(f'create table "{t}"(id {"bigint" if t in ("raw_messages", "organization_group_connections") else "uuid"} primary key, {", ".join(f"{x} uuid" for x in cols)})')
    # tables used by the function that are outside the registry
    cur.execute("""
      create table org_whatsapp_connections(id uuid primary key, organization_id uuid, broker_id text);
      create table billing_subscriptions(id uuid primary key, organization_id uuid);
      create table whatsmeow_device(jid text primary key);
      create table whatsmeow_contacts(our_jid text references whatsmeow_device(jid) on delete cascade, their_jid text);
      create table whatsmeow_privacy_tokens(our_jid text, their_jid text);
      create table broker_whatsapp_devices(whatsapp_connection_key text primary key, device_jid text);
      create table broker_whatsapp_device_history(id serial primary key, whatsapp_connection_key text, device_jid text);
      create table whatsapp_webhook_outbox(id serial primary key, broker_id text);
      create table sync_jobs(id serial primary key, group_id text);
      create table source_sync_jobs(id serial primary key, group_id text);
      create table sync_checkpoints(id serial primary key, group_jid text);
      create table jid_profiles(id serial primary key, jid_key text unique, jid text default '', phone text default '', display_name text default '',
        message_count int default 0, group_count int default 0, listing_count int default 0, requirement_count int default 0,
        residential_count int default 0, commercial_count int default 0, sale_count int default 0, rental_count int default 0,
        first_seen_at timestamptz, last_seen_at timestamptz, last_message_id bigint, top_localities jsonb default '[]', top_buildings jsonb default '[]',
        top_groups jsonb default '[]', profile_json jsonb default '{}', updated_at timestamptz default now());
      alter table organization_group_connections add column group_name text, add column is_active boolean default true, add column opted_out boolean default false, add column public_market_source boolean default true;
      create table broker_market_source_consents(group_connection_id bigint primary key references organization_group_connections(id) on delete cascade,
        version int, confirmed_by uuid references auth.users(id), confirmed_at timestamptz, source_updated_at timestamptz, revoked_at timestamptz);
      create table activity_log(id serial primary key, team_member_id uuid references team_members(id), action text);
      create table jid_aliases(id serial primary key, jid_key text references jid_profiles(jid_key) on delete cascade, alias text,
        observation_count int default 0, first_seen_at timestamptz, last_seen_at timestamptz);
      alter table raw_messages add column is_group boolean default true, add column sender_jid text, add column sender_phone text, add column sender text, add column group_name text, add column "timestamp" timestamptz;
      create table mcp_oauth_codes(code text primary key, access_token text);
      alter table whatsapp_conversations add column conversation_jid text;
      create table broker_team_members(id serial primary key, broker_id uuid);
      create table consent_like(id serial primary key, tenant_id uuid references organizations(id) on delete cascade, confirmed_by uuid references auth.users(id));
      insert into auth.users values ('%s');
    """ % USER)
    for t, cs in ORGFK.items():
        for x in cs:
            col, rest = x.split("->")
            if t in ad.TABLES and col in ad.TABLES[t]:
                cur.execute(f'alter table "{t}" add foreign key ("{col}") references organizations(id) on delete {ACT[rest.split(":")[1]]}')
    cur.execute("alter table jid_profiles add foreign key (last_message_id) references raw_messages(id)")
    cur.execute("create table jid_message_index(id serial primary key, jid_key text references jid_profiles(jid_key) on delete cascade, raw_message_id bigint references raw_messages(id) on delete cascade, group_name text default '', timestamp timestamptz, message_kind text, residential_commercial text, transaction_type text, locality text, building_name text)")
    cur.execute((ROOT / "supabase/migrations_draft/delete_workspace_atomic.sql").read_text())
    cur.execute("select public.install_org_guards(%s::jsonb)", (json.dumps(ad.TABLES),))
    for o, dev, b in ((O1, DEV1, B1), (O2, DEV2, B2)):
        cur.execute("insert into organizations values (%s)", (o,))
        for t, cols in ad.TABLES.items():
            cur.execute(f'insert into "{t}"(id,{",".join(cols)}) values (%s,{",".join(["%s"]*len(cols))})', [RAW[o] if t == "raw_messages" else GC[o] if t == "organization_group_connections" else rid(t, o)] + [o] * len(cols))
        cur.execute("insert into org_whatsapp_connections values (%s,%s,%s)", (rid("c", o), o, b))
        cur.execute("insert into billing_subscriptions values (%s,%s)", (rid("b", o), o))
        cur.execute("insert into whatsmeow_device values (%s)", (dev,))
        cur.execute("insert into whatsmeow_contacts values (%s,'x')", (dev,))
        cur.execute("insert into whatsmeow_privacy_tokens values (%s,'x')", (dev,))
        cur.execute("insert into broker_whatsapp_devices values (%s,%s)", (b, dev))
        cur.execute("insert into broker_whatsapp_device_history(whatsapp_connection_key,device_jid) values (%s,%s)", (b, dev))
        cur.execute("insert into whatsapp_webhook_outbox(broker_id) values (%s)", (b,))
        cur.execute("insert into whatsapp_conversations(id,tenant_id,conversation_jid) values (%s,%s,%s)", (rid("wc", o), o, "g-own-" + o[:4])) if False else None
        cur.execute("insert into user_profiles values (%s,%s,%s)", (rid("u", o), USER if o == O1 else OTHER, o))
    cur.execute("update organization_group_connections set group_name='Kept Group' where id=%s", (GC[O2],))
    cur.execute("insert into broker_market_source_consents(group_connection_id) values (%s)", (GC[O2],))
    yield uri
    c.close()


def call(cur, dry=False):
    cur.execute("select public.delete_workspace_atomic(%s,%s,%s::jsonb,%s,%s,%s)",
                (O1, USER, json.dumps(ad.TABLES), [B1], [DEV1], dry))
    return cur.fetchone()[0]


def n(cur, sql, *a):
    cur.execute(sql, a); return cur.fetchone()[0]


def test_atomic_delete_scope_and_device_cleanup(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("insert into jid_profiles(jid_key,last_message_id) values ('shared-contact',%s)", (RAW[O1],))
    call(cur)
    assert n(cur, "select count(*) from organizations where id=%s", O1) == 0
    assert n(cur, "select count(*) from organizations where id=%s", O2) == 1
    assert n(cur, "select count(*) from raw_messages where tenant_id=%s", O1) == 0
    assert n(cur, "select count(*) from raw_messages where tenant_id=%s", O2) == 1
    assert n(cur, "select count(*) from whatsmeow_device where jid=%s", DEV1) == 0
    assert n(cur, "select count(*) from whatsmeow_contacts where our_jid=%s", DEV1) == 0      # cascade
    assert n(cur, "select count(*) from whatsmeow_privacy_tokens where our_jid=%s", DEV1) == 0
    assert n(cur, "select count(*) from whatsmeow_device where jid=%s", DEV2) == 1            # other workspace's device kept
    assert n(cur, "select count(*) from whatsmeow_contacts where our_jid=%s", DEV2) == 1
    assert n(cur, "select count(*) from broker_whatsapp_devices") == 1 and n(cur, "select count(*) from broker_whatsapp_device_history") == 1
    assert n(cur, "select count(*) from whatsapp_webhook_outbox") == 1
    assert n(cur, "select count(*) from jid_profiles where jid_key='shared-contact' and last_message_id is null") == 1  # kept, pointer cleared
    assert n(cur, "select count(*) from user_profiles where tenant_id=%s", O2) == 1


def test_any_unhandled_block_rolls_back_everything(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("create table blocker(id serial primary key, rm bigint references raw_messages(id))")   # unknown NO ACTION ref
    cur.execute("insert into blocker(rm) values (%s)", (RAW[O1],))
    with pytest.raises(psycopg2.Error) as e:
        call(cur)
    assert "purge_incomplete" in str(e.value)
    assert n(cur, "select count(*) from organizations where id=%s", O1) == 1                    # nothing deleted
    assert n(cur, "select count(*) from raw_messages where tenant_id=%s", O1) == 1
    assert n(cur, "select count(*) from whatsmeow_device where jid=%s", DEV1) == 1
    assert n(cur, "select count(*) from broker_whatsapp_devices where whatsapp_connection_key=%s", B1) == 1


def test_transfer_required_and_user_reference_blockers_and_dry_run(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("insert into organization_members(organization_id,user_id) values (%s,%s)", (O1, str(uuid.uuid4())))
    with pytest.raises(psycopg2.Error) as e:
        call(cur, dry=True)
    assert "transfer_required" in str(e.value)
    cur.execute("delete from organization_members")
    cur.execute("insert into consent_like(tenant_id,confirmed_by) values (%s,%s)", (O2, USER))   # user's row in ANOTHER workspace
    assert precheck(cur, USER, [O1]) == ["consent_like"]
    assert n(cur, "select count(*) from organizations where id=%s", O1) == 1                    # nothing changed
    cur.execute("delete from consent_like")
    assert precheck(cur, USER, [O1]) == []
    assert call(cur, dry=True)["ok"] is True and n(cur, "select count(*) from organizations where id=%s", O1) == 1


def test_barrier_blocks_new_member_new_message_and_no_fk_writer_until_commit(dsn):
    a = psycopg2.connect(dsn); a.autocommit = False; ca = a.cursor()
    ca.execute("select public.delete_workspace_atomic(%s,%s,%s::jsonb,%s,%s,false)",
               (O1, USER, json.dumps(ad.TABLES), [B1], [DEV1]))            # transaction left OPEN: locks held
    res = {}
    def attempt(name, sql, args):
        b = psycopg2.connect(dsn); b.autocommit = True; cb = b.cursor()
        cb.execute("set lock_timeout = '1500ms'")
        try:
            cb.execute(sql, args); res[name] = "inserted"
        except psycopg2.Error as e:
            res[name] = type(e).__name__ + ":" + str(e).splitlines()[0]
        b.close()
    cases = {
        "member": ("insert into organization_members(organization_id,user_id) values (%s,%s)", (O1, str(uuid.uuid4()))),
        "message": ("insert into raw_messages(id,tenant_id) values (%s,%s)", (987654, O1)),
        "no_fk_table": ("insert into commercial_rent_requirements(id,tenant_id) values (%s,%s)", (str(uuid.uuid4()), O1)),
    }
    ts = [threading.Thread(target=attempt, args=(k, *v)) for k, v in cases.items()]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert all("LockNotAvailable" in v for v in res.values()), res       # all blocked while the delete transaction is open
    a.commit()
    # after commit: FK writers AND guarded no-FK tables fail (org gone): no orphan rows.
    for k in ("member", "message", "no_fk_table"):
        attempt(k, *cases[k])
        assert "ForeignKeyViolation" in res[k], res


def test_unguarded_no_fk_table_fails_closed_at_runtime_and_drift_detected(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("drop trigger zz_org_guard_tenant_id on commercial_rent_requirements")
    with pytest.raises(psycopg2.Error) as e:
        call(cur, dry=True)
    assert "unguarded_tables" in str(e.value) and "commercial_rent_requirements" in str(e.value)
    assert n(cur, "select count(*) from organizations where id=%s", O1) == 1
    # registry drift: a column that no longer exists in the live table also refuses
    cur.execute("select public.install_org_guards(%s::jsonb)", (json.dumps(ad.TABLES),))
    t = next(iter(ad.TABLES)); bad = {**ad.TABLES, t: ad.TABLES[t] + ["ghost_col"]}
    with pytest.raises(psycopg2.Error) as e:
        cur.execute("select public.delete_workspace_atomic(%s,%s,%s::jsonb,%s,%s,true)", (O1, USER, json.dumps(bad), [B1], [DEV1]))
    assert "unguarded_tables" in str(e.value) and "ghost_col:missing" in str(e.value)


def test_group_bookkeeping_jid_profiles_and_oauth_codes(dsn):
    import base64
    def jwt(sub): return "h." + base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode()).decode().rstrip("=") + ".s"
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("insert into whatsapp_conversations(id,tenant_id,conversation_jid) values (%s,%s,'g-own'),(%s,%s,'g-shared'),(%s,%s,'g-shared')",
                (rid("w1"), O1, rid("w2"), O1, rid("w3"), O2))
    for tbl, col in (("sync_jobs", "group_id"), ("source_sync_jobs", "group_id"), ("sync_checkpoints", "group_jid")):
        cur.execute(f"insert into {tbl}({col}) values ('g-own'),('g-shared'),('g-orphan-unowned')")
    cur.execute("insert into jid_profiles(jid_key,message_count) values ('only-mine',1)")
    cur.execute("insert into jid_aliases(jid_key) values ('only-mine')")
    cur.execute("insert into jid_message_index(jid_key,raw_message_id) values ('only-mine',%s)", (RAW[O1],))
    cur.execute("insert into mcp_oauth_codes values ('c1',%s),('c2',%s),('c3','garbage')", (jwt(USER), jwt(OTHER)))
    call(cur)
    for tbl in ("sync_jobs", "source_sync_jobs"):
        assert n(cur, f"select count(*) from {tbl} where group_id='g-own'") == 0
        assert n(cur, f"select count(*) from {tbl} where group_id in ('g-shared','g-orphan-unowned')") == 2
    assert n(cur, "select count(*) from sync_checkpoints where group_jid='g-own'") == 0
    assert n(cur, "select count(*) from jid_profiles where jid_key='only-mine'") == 0
    assert n(cur, "select count(*) from jid_aliases where jid_key='only-mine'") == 0
    assert n(cur, "select count(*) from mcp_oauth_codes where code='c1'") == 0
    assert n(cur, "select count(*) from mcp_oauth_codes where code in ('c2','c3')") == 2


def test_shared_contact_profile_is_rebuilt_only_from_remaining_messages(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    m1, m2 = RAW[O1], RAW[O2]
    cur.execute("update raw_messages set sender='SECRET-NAME-FROM-DELETED-WS', group_name='SECRET-GROUP-DELETED', \"timestamp\"='2026-01-01' where id=%s", (m1,))
    cur.execute("update raw_messages set sender='Rahul K', group_name='Kept Group', \"timestamp\"='2026-02-01' where id=%s", (m2,))
    cur.execute("insert into jid_profiles(jid_key,display_name,message_count,top_groups,top_localities,profile_json,last_message_id) values ('shared','SECRET-NAME-FROM-DELETED-WS',2,'[{\"value\":\"SECRET-GROUP-DELETED\",\"count\":1}]','[{\"value\":\"SECRET-LOC\",\"count\":1}]','{\"x\":\"SECRET\"}',%s)", (m1,))
    cur.execute("insert into jid_aliases(jid_key,alias,observation_count) values ('shared','SECRET-NAME-FROM-DELETED-WS',1),('shared','Rahul K',1)")
    cur.execute("insert into jid_message_index(jid_key,raw_message_id,group_name,\"timestamp\",message_kind,residential_commercial,transaction_type,locality,building_name) values "
                "('shared',%s,'SECRET-GROUP-DELETED','2026-01-01','listing','residential','sale','SECRET-LOC','SECRET-BLDG'),"
                "('shared',%s,'Kept Group','2026-02-01','requirement','commercial','rental','Andheri','Tower A')", (m1, m2))
    assert call(cur, dry=True)["ok"] is True
    call(cur)
    cur.execute("select to_jsonb(p)::text from jid_profiles p where jid_key='shared'")
    prof = cur.fetchone()[0]
    cur.execute("select coalesce(string_agg(alias,','),'') from jid_aliases where jid_key='shared'")
    aliases = cur.fetchone()[0]
    assert "SECRET" not in prof and "SECRET" not in aliases, (prof, aliases)
    cur.execute("select display_name,message_count,group_count,listing_count,requirement_count,commercial_count,rental_count,sale_count,top_localities::text,top_groups::text,last_message_id from jid_profiles where jid_key='shared'")
    r = cur.fetchone()
    assert r[0] == "Rahul K" and r[1] == 1 and r[2] == 1 and r[3] == 0 and r[4] == 1 and r[5] == 1 and r[6] == 1 and r[7] == 0
    assert "Andheri" in r[8] and "Kept Group" in r[9] and r[10] == m2
    assert aliases == "Rahul K"
    assert n(cur, "select count(*) from organizations where id=%s", O2) == 1


def test_new_unregistered_org_keyed_table_is_detected_live(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("create table brand_new_feature(id serial primary key, tenant_id uuid)")      # no FK, not in registry
    with pytest.raises(psycopg2.Error) as e:
        call(cur, dry=True)
    assert "brand_new_feature.tenant_id:unregistered" in str(e.value)
    cur.execute("drop table brand_new_feature")
    cur.execute("create table brand_new_ok(id serial primary key, organization_id uuid references organizations(id) on delete cascade)")
    assert call(cur, dry=True)["ok"] is True                                                    # cascade FK is safe, not flagged
    cur.execute("create table brand_new_noaction(id serial primary key, org_id uuid references organizations(id))")
    with pytest.raises(psycopg2.Error) as e:
        call(cur, dry=True)
    assert "brand_new_noaction.org_id:unregistered" in str(e.value)


def test_guard_overhead_and_null_and_update_paths(dsn):
    import time
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("create table bench_plain(id serial primary key, tenant_id uuid)")
    cur.execute("create table bench_guard(id serial primary key, tenant_id uuid)")
    cur.execute("create trigger g before insert or update of tenant_id on bench_guard for each row execute function public._require_org_exists('tenant_id')")
    res = {}
    for t in ("bench_plain", "bench_guard"):
        t0 = time.time()
        cur.execute(f"insert into {t}(tenant_id) select %s from generate_series(1,100000)", (O2,))
        res[t] = time.time() - t0
    print("guard overhead per 100k single-org rows (s):", res)
    assert res["bench_guard"] < res["bench_plain"] * 6 + 2
    # legacy null key rows are allowed, update paths are guarded
    cur.execute("insert into bench_guard(tenant_id) values (null)")
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("insert into bench_guard(tenant_id) values (%s)", (str(uuid.uuid4()),))
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("update bench_guard set tenant_id=%s where tenant_id is null", (str(uuid.uuid4()),))


def test_contact_identifiers_come_only_from_remaining_messages(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    m1, m2 = RAW[O1], RAW[O2]
    cur.execute("update raw_messages set sender_jid='SECRETJID@lid', sender_phone='+91 99999 11111' where id=%s", (m1,))
    cur.execute("update raw_messages set group_name='Kept Group', sender_jid='kept@s.whatsapp.net', sender_phone='+91 9000000000' where id=%s", (m2,))
    cur.execute("insert into jid_profiles(jid_key,jid,phone) values ('c','SECRETJID@lid','9999911111')")
    cur.execute("insert into jid_message_index(jid_key,raw_message_id) values ('c',%s),('c',%s)", (m1, m2))
    call(cur)
    cur.execute("select jid,phone from jid_profiles where jid_key='c'")
    assert cur.fetchone() == ("kept@s.whatsapp.net", "9000000000")


def test_retry_after_reset_removed_mapping_still_deletes_device_via_history_but_not_relinked_numbers(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    # simulate: /reset already removed the mapping, device row survived a timed-out delete; history still names it
    cur.execute("delete from broker_whatsapp_devices where whatsapp_connection_key=%s", (B1,))
    cur.execute("insert into whatsmeow_device values ('777:1@s.whatsapp.net'),('888:1@s.whatsapp.net')")
    cur.execute("insert into whatsmeow_privacy_tokens values ('777:1@s.whatsapp.net','x'),('888:1@s.whatsapp.net','x')")
    cur.execute("insert into broker_whatsapp_device_history(whatsapp_connection_key,device_jid) values (%s,'777:1@s.whatsapp.net'),(%s,'888:1@s.whatsapp.net')", (B1, B1))
    cur.execute("insert into broker_whatsapp_devices values ('phone-other','888:1@s.whatsapp.net')")   # number re-linked to another workspace
    cur.execute("select public.delete_workspace_atomic(%s,%s,%s::jsonb,%s,%s,false)", (O1, USER, json.dumps(ad.TABLES), [B1], []))   # caller passes NO jids
    assert n(cur, "select count(*) from whatsmeow_device where jid='777:1@s.whatsapp.net'") == 0
    assert n(cur, "select count(*) from whatsmeow_privacy_tokens where our_jid='777:1@s.whatsapp.net'") == 0
    assert n(cur, "select count(*) from whatsmeow_device where jid='888:1@s.whatsapp.net'") == 1
    assert n(cur, "select count(*) from whatsmeow_privacy_tokens where our_jid='888:1@s.whatsapp.net'") == 1
    assert n(cur, "select count(*) from whatsmeow_device where jid=%s", DEV1) == 0


def test_profile_rebuild_only_uses_market_consented_group_sources(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    m1, m2 = RAW[O1], RAW[O2]
    cur.execute("update raw_messages set group_name='Kept Group', sender='Rahul K' where id=%s", (m2,))
    cur.execute("insert into jid_profiles(jid_key,display_name) values ('p','Rahul K')")
    cur.execute("insert into jid_message_index(jid_key,raw_message_id,group_name,message_kind) values ('p',%s,'x','listing'),('p',%s,'Kept Group','listing')", (m1, m2))
    for label, sql in (("revoked", "update broker_market_source_consents set revoked_at=now()"),
                       ("opted_out", "update organization_group_connections set opted_out=true"),
                       ("not_public", "update organization_group_connections set public_market_source=false"),
                       ("inactive", "update organization_group_connections set is_active=false"),
                       ("dm", "update raw_messages set is_group=false where id=%s")):
        cur.execute("begin")
        cur.execute(sql, (m2,) if "%s" in sql else None)
        call(cur)
        assert n(cur, "select count(*) from jid_profiles where jid_key='p'") == 0, label     # nothing eligible remains: profile removed
        cur.execute("rollback")
    # a same-named ineligible sibling connection excludes the group (narrowing only)
    cur.execute("insert into organization_group_connections(id,organization_id,group_name,public_market_source) values (9999,%s,'Kept Group',false)", (O2,))
    call(cur)
    assert n(cur, "select count(*) from jid_profiles where jid_key='p'") == 0


def test_guard_trigger_works_for_a_restricted_writer_role_under_rls(dsn):
    """An API-role writer with no access to organizations (RLS, no grant) must not get a false 'workspace no longer exists'."""
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("create table rls_guard(id serial primary key, tenant_id uuid)")
    cur.execute("create trigger g before insert on rls_guard for each row execute function public._require_org_exists('tenant_id')")
    cur.execute("grant insert on rls_guard to authenticated; grant usage on sequence rls_guard_id_seq to authenticated")
    cur.execute("revoke all on organizations from authenticated, anon; alter table organizations enable row level security")
    cur.execute("set role authenticated")
    cur.execute("insert into rls_guard(tenant_id) values (%s)", (O2,))
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("insert into rls_guard(tenant_id) values (%s)", (str(uuid.uuid4()),))
    cur.execute("reset role")


def test_helpers_are_not_callable_by_api_roles(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    for fn in ("public._jwt_sub('x')", "public._recompute_jid_profile('x')", "public.install_org_guards('{}'::jsonb)"):
        cur.execute("set role anon")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute("select " + fn)
        cur.execute("reset role")


def test_rollback_removes_every_guard_trigger_and_function(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    assert n(cur, "select count(*) from pg_trigger where tgname like 'zz_org_guard_%%'") > 0
    cur.execute((ROOT / "supabase/rollback/20261130000000_delete_workspace_atomic_rollback.sql").read_text())
    assert n(cur, "select count(*) from pg_trigger where tgname like 'zz_org_guard_%%'") == 0
    assert n(cur, "select count(*) from pg_proc where proname in ('delete_workspace_atomic','install_org_guards','_require_org_exists','_recompute_jid_profile','_jwt_sub')") == 0
    cur.execute("insert into organization_members(organization_id,user_id) values (%s,%s)", (O2, OTHER))  # normal writes still work


def test_guard_installer_skips_missing_objects_and_text_columns_accept_non_uuid_values(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("create table txt_guard(id serial primary key, tenant_id text)")
    cur.execute("select public.install_org_guards(%s::jsonb)", (json.dumps({"txt_guard": ["tenant_id", "no_such_col"], "no_such_table": ["tenant_id"]}),))
    assert cur.fetchone()[0] == 1
    cur.execute("insert into txt_guard(tenant_id) values ('not-a-uuid'), (NULL), (%s)", (O2,))
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("insert into txt_guard(tenant_id) values (%s)", (str(uuid.uuid4()),))


def test_guard_rejects_every_uuid_spelling_of_a_deleted_org(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    cur.execute("create table spell_guard(id serial primary key, tenant_id text)")
    cur.execute("select public.install_org_guards(%s::jsonb)", (json.dumps({"spell_guard": ["tenant_id"]}),))
    gone = str(uuid.uuid4())
    for form in (gone, gone.upper(), gone.replace("-", ""), "{" + gone + "}"):
        with pytest.raises(psycopg2.errors.ForeignKeyViolation):
            cur.execute("insert into spell_guard(tenant_id) values (%s)", (form,))
    cur.execute("insert into spell_guard(tenant_id) values ('not-a-uuid')")


# ---------------------------------------------------------------------------------------------------------------
# End to end through the REAL route (routers.auth_org.delete_account) and the REAL dependency builder, against the
# scratch Postgres with the real delete_workspace_atomic function. Only the network edges are fakes: the Supabase
# auth admin API (in memory), Razorpay and the ingestor (recorded). No production system is contacted.
class _Res:
    def __init__(self, data): self.data = data


class _Q:
    def __init__(self, cx, tbl): self.cx, self.t, self.f, self.op, self.val, self.cols, self.lim = cx, tbl, [], "select", None, "*", None
    def select(self, cols="*"): self.cols = cols; return self
    def eq(self, c, v): self.f.append((c, "=", v)); return self
    def in_(self, c, vs): self.f.append((c, "in", list(vs))); return self
    def limit(self, n_): self.lim = n_; return self
    def update(self, d): self.op, self.val = "update", d; return self
    def delete(self): self.op = "delete"; return self
    def _where(self):
        parts, args = [], []
        for c, o, v in self.f:
            if o == "=": parts.append(f'"{c}" = %s'); args.append(v)
            else: parts.append(f'"{c}" = any(%s)'); args.append(v)
        return (" where " + " and ".join(parts)) if parts else "", args
    def execute(self):
        w, a = self._where(); cur = self.cx.cursor()
        if self.op == "select":
            cols = self.cols if self.cols != "*" else "*"
            cur.execute(f'select {cols} from "{self.t}"{w}' + (f" limit {self.lim}" if self.lim else ""), a)
            names = [d[0] for d in cur.description]
            return _Res([dict(zip(names, (str(x) if isinstance(x, uuid.UUID) else x for x in r))) for r in cur.fetchall()])
        if self.op == "update":
            sets = ", ".join(f'"{k}" = %s' for k in self.val)
            cur.execute(f'update "{self.t}" set {sets}{w}', list(self.val.values()) + a); return _Res([])
        cur.execute(f'delete from "{self.t}"{w}', a); return _Res([])


class _Rpc:
    def __init__(self, cx, name, params): self.cx, self.name, self.p = cx, name, params
    def execute(self):
        cur = self.cx.cursor()
        if self.name == "account_deletion_user_precheck":
            cur.execute("select public.account_deletion_user_precheck(%s::uuid, %s::uuid[])", (self.p["p_user"], self.p["p_owned"]))
            return _Res(cur.fetchone()[0])
        assert self.name == "delete_workspace_atomic"
        cur.execute("select public.delete_workspace_atomic(%s,%s,%s::jsonb,%s,%s,%s)",
                    (self.p["p_org"], self.p["p_user"], json.dumps(self.p["p_tables"]), self.p["p_broker_ids"], self.p["p_device_jids"], self.p["p_dry_run"]))
        return _Res(cur.fetchone()[0])


class _Resp:
    def __init__(self, code, js=None): self.status_code, self._js = code, js or {}
    def json(self): return self._js


class _Admin:
    """In-memory Supabase auth admin API. fail_delete makes the final login delete fail once."""
    def __init__(self, cx): self.cx, self.meta, self.events, self.fail_delete = cx, {}, [], False
    def put(self, url, json=None, timeout=None):
        uid = url.rsplit("/", 1)[-1]; m = self.meta.setdefault(uid, {"provider": "email", "providers": ["email"]})
        for k, v in json["app_metadata"].items():  # GoTrue UpdateAppMetaData: merge keys, nil deletes
            if v is None: m.pop(k, None)
            else: m[k] = v
        self.events.append("barrier" if json["app_metadata"].get("account_deletion_started") else "barrier_cleared"); return _Resp(200)
    def get(self, url, timeout=None):
        uid = url.rsplit("/", 1)[-1]
        cur = self.cx.cursor(); cur.execute("select count(*) from auth.users where id=%s", (uid,))
        if cur.fetchone()[0] == 0: return _Resp(404)
        return _Resp(200, {"app_metadata": self.meta.get(uid, {})})
    def delete(self, url, timeout=None):
        uid = url.rsplit("/", 1)[-1]
        if self.fail_delete: self.fail_delete = False; self.events.append("auth_delete_failed"); return _Resp(500)
        self.cx.cursor().execute("delete from auth.users where id=%s", (uid,)); self.events.append("auth_deleted"); return _Resp(200)


def _e2e_app(monkeypatch, dsn):
    import time as _t
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import routers.auth_org as ao, routers.common as common, routers.billing as billing
    cx = psycopg2.connect(dsn); cx.autocommit = True; cur = cx.cursor()
    cur.execute("alter table organization_members add column if not exists role_id text")
    cur.execute("alter table billing_subscriptions add column if not exists razorpay_subscription_id text, add column if not exists status text")
    cur.execute("insert into organization_members(organization_id,user_id,role_id) values (%s,%s,'owner'),(%s,%s,'owner')", (O1, USER, O2, OTHER))
    cur.execute("update billing_subscriptions set razorpay_subscription_id='sub_o1', status='active' where organization_id=%s", (O1,))
    cur.execute("update billing_subscriptions set razorpay_subscription_id='sub_o2', status='active' where organization_id=%s", (O2,))
    admin = _Admin(cx)
    client = type("C", (), {})()
    client.table = lambda t: _Q(cx, t)
    client.rpc = lambda name, params: _Rpc(cx, name, params)
    client._http, client._base_url = admin, "http://auth.invalid"
    storage = type("S", (), {})()
    storage.client = client
    storage.get_system_role = lambda name: {"id": "owner"}
    storage.list_org_whatsapp_connections = lambda oid: [dict(id=r[0], broker_id=r[1]) for r in (cx.cursor().__enter__().execute or (lambda *a: None), None)[1:] ] if False else _conns(cx, oid)
    monkeypatch.setattr(ao, "storage", storage)
    net = {"cancel": [], "reset": []}
    def post(url, **kw):
        if "razorpay" in url: net["cancel"].append(url.split("/")[-2]); return _Resp(200)
        net["reset"].append(kw["headers"].get("X-Broker-Id")); return _Resp(200, {"credentials_deleted": True, "mapping_deleted": True, "whatsapp_unlinked": True})
    monkeypatch.setattr(ao.httpx, "post", post)
    monkeypatch.setattr(ao.httpx, "get", lambda *a, **k: _Resp(200, {"status": "cancelled"}))
    monkeypatch.setattr(billing, "_config", lambda: ("k", "s"))
    monkeypatch.setattr(ao, "_ingestor_urls", lambda: ["http://ingestor.invalid"])
    monkeypatch.setattr(ao, "_ingestor_auth_headers", lambda: {})
    app = FastAPI(); app.include_router(ao.router)
    app.dependency_overrides[common.require_user] = lambda: {"id": USER, "email": "x@y.z"}
    monkeypatch.setattr(common, "verify_supabase_token", lambda t: {"sub": USER, "amr": [{"method": "password", "timestamp": _t.time() - 5}]})
    return TestClient(app), cx, admin, net


def _conns(cx, oid):
    cur = cx.cursor(); cur.execute("select id, broker_id from org_whatsapp_connections where organization_id=%s", (oid,))
    return [{"id": str(r[0]), "broker_id": r[1]} for r in cur.fetchall()]


def test_route_end_to_end_deletes_only_callers_workspace_and_retry_converges(dsn, monkeypatch):
    c, cx, admin, net = _e2e_app(monkeypatch, dsn); cur = cx.cursor()
    H = {"Authorization": "Bearer t"}
    # 1st attempt: everything works up to the final login delete, which fails once (partial state).
    admin.fail_delete = True
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers=H)
    assert r.status_code >= 400, r.text
    assert admin.events[0] == "barrier"                       # barrier written before anything irreversible
    assert net["cancel"] == ["sub_o1"] and net["reset"] == [B1]
    assert n(cur, "select count(*) from organizations where id=%s", O1) == 0                  # workspace is gone
    assert n(cur, "select count(*) from organization_members where user_id=%s", USER) == 0     # no membership left
    assert admin.meta[USER]["account_deletion_started"] is True
    # Partial state: the login still exists but owns nothing. Other workspace untouched.
    assert n(cur, "select count(*) from auth.users where id=%s", USER) == 1
    assert n(cur, "select count(*) from organizations where id=%s", O2) == 1
    assert n(cur, "select count(*) from raw_messages where tenant_id=%s", O2) >= 1
    # A late writer cannot resurrect rows for the deleted workspace (FK table and a no-FK guarded table).
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("insert into raw_messages(id,tenant_id) values (987654,%s)", (O1,))
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        cur.execute("insert into leads(id,tenant_id) values (%s,%s)", (str(uuid.uuid4()), O1))
    # Old token, partial state: the real resolver must not provision a workspace or return any organization.
    import routers.common as common
    cur.execute("select count(*) from organizations"); orgs_before = cur.fetchone()[0]
    st = common.storage
    monkeypatch.setattr(common, "storage", type("S2", (), {
        "client": storage_client(c), "get_user_organizations": staticmethod(lambda uid: [dict(id=str(r[0])) for r in _rows(cx, "select organization_id from organization_members where user_id=%s", uid)]),
        "is_client_account": staticmethod(lambda uid: False), "list_org_whatsapp_connections": staticmethod(lambda oid: [])}))
    common._USER_STATE_CACHE.clear()
    assert common._resolve_user_organization_id({"id": USER, "email": "x@y.z"}) is None
    assert common._auth_user_state(USER, fresh=True) == "deleting"
    cur.execute("select count(*) from organizations"); assert cur.fetchone()[0] == orgs_before
    # Retry converges: same route, same caller, nothing left to delete except profile and login.
    r2 = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers=H)
    assert r2.status_code == 200, r2.text
    assert n(cur, "select count(*) from auth.users where id=%s", USER) == 0
    assert n(cur, "select count(*) from user_profiles where auth_user_id=%s", USER) == 0
    assert net["cancel"] == ["sub_o1"]                          # subscription cancelled once, not repeated
    # Other workspace: data, members, subscription row, profile all intact.
    assert n(cur, "select count(*) from organization_members where user_id=%s", OTHER) == 1
    assert n(cur, "select count(*) from user_profiles where auth_user_id=%s", OTHER) == 1
    assert n(cur, "select count(*) from billing_subscriptions where organization_id=%s", O2) == 1


def _rows(cx, sql, *a):
    cur = cx.cursor(); cur.execute(sql, a); return cur.fetchall()


def storage_client(test_client):
    import routers.auth_org as ao
    return ao.storage.client


def precheck(cur, user, owned):
    cur.execute("select public.account_deletion_user_precheck(%s::uuid, %s::uuid[])", (user, owned))
    return cur.fetchone()[0]


def test_precheck_real_consent_shape_own_workspace_cascades_foreign_blocks_and_member_only_is_checked(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    # exact live shape: confirmed_by -> auth.users NO ACTION, group_connection_id -> organization_group_connections CASCADE, no org column
    cur.execute("insert into broker_market_source_consents(group_connection_id, confirmed_by) values (%s,%s)", (GC[O1], USER))
    assert precheck(cur, USER, [O1]) == []                      # own workspace row cascades: not a blocker
    cur.execute("update broker_market_source_consents set confirmed_by=%s where group_connection_id=%s", (USER, GC[O2]))
    assert precheck(cur, USER, [O1]) == ["broker_market_source_consents"]   # row in someone else's workspace blocks
    assert precheck(cur, USER, []) == ["broker_market_source_consents"]     # member-only user (owns nothing) is checked too
    assert precheck(cur, USER, [O1, O2]) == []                   # owning both: everything cascades
    cur.execute("select has_function_privilege('anon','public.account_deletion_user_precheck(uuid,uuid[])','execute'), has_function_privilege('authenticated','public.account_deletion_user_precheck(uuid,uuid[])','execute')")
    assert cur.fetchone() == (False, False)


def test_activity_log_rows_of_this_workspaces_team_members_no_longer_block_purge(dsn):
    c = psycopg2.connect(dsn); c.autocommit = True; cur = c.cursor()
    tm1, tm2 = str(uuid.uuid4()), str(uuid.uuid4())
    cur.execute("insert into team_members(id, organization_id) values (%s,%s),(%s,%s)", (tm1, O1, tm2, O2))
    cur.execute("insert into activity_log(team_member_id, action) values (%s,'a'),(%s,'b')", (tm1, tm2))
    call(cur)
    assert n(cur, "select count(*) from team_members where organization_id=%s", O1) == 0
    assert n(cur, "select count(*) from activity_log where team_member_id=%s", tm1) == 0
    assert n(cur, "select count(*) from activity_log where team_member_id=%s", tm2) == 1   # other workspace untouched


def test_route_billing_abort_before_irreversible_clears_barrier_and_fresh_state_recovers(dsn, monkeypatch):
    import time as _t
    import routers.auth_org as ao, routers.common as common
    c, cx, admin, net = _e2e_app(monkeypatch, dsn); cur = cx.cursor()
    monkeypatch.setattr(ao.httpx, "post", lambda url, **kw: _Resp(500))   # Razorpay refuses the cancel
    monkeypatch.setattr(ao.httpx, "get", lambda *a, **k: _Resp(200, {"status": "active"}))
    common._USER_STATE_CACHE.clear()
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 502 and r.json()["detail"]["code"] == "billing_cancel_failed", r.text
    assert admin.events == ["barrier", "barrier_cleared"]
    assert "account_deletion_started" not in admin.meta[USER] and admin.meta[USER]["provider"] == "email"   # other keys preserved
    assert n(cur, "select count(*) from organizations where id=%s", O1) == 1 and n(cur, "select count(*) from auth.users where id=%s", USER) == 1
    # a worker that cached 'deleting' must not keep refusing: fresh lookup re-reads the (cleared) flag
    common._USER_STATE_CACHE[USER] = ("deleting", _t.time())
    monkeypatch.setattr(common, "storage", type("S2", (), {"client": ao.storage.client}))
    assert common._auth_user_state(USER, fresh=True) == "exists"
    # while a real, still-set flag keeps reading 'deleting'
    admin.meta[USER]["account_deletion_started"] = True
    assert common._auth_user_state(USER, fresh=True) == "deleting"


def test_route_member_only_user_is_prechecked_before_barrier_and_clean_when_no_blockers(dsn, monkeypatch):
    c, cx, admin, net = _e2e_app(monkeypatch, dsn); cur = cx.cursor()
    H = {"Authorization": "Bearer t"}
    cur.execute("delete from organization_members where user_id=%s", (USER,))                    # USER owns nothing ...
    cur.execute("insert into organization_members(organization_id,user_id,role_id) values (%s,%s,'member')", (O2, USER))   # ... member of O2
    cur.execute("update broker_market_source_consents set confirmed_by=%s where group_connection_id=%s", (USER, GC[O2]))   # real shape
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers=H)
    assert r.status_code == 409, r.text
    assert admin.events == [] and net["cancel"] == [] and net["reset"] == []                    # refused before barrier / anything irreversible
    assert n(cur, "select count(*) from organization_members where user_id=%s", USER) == 1
    assert n(cur, "select count(*) from auth.users where id=%s", USER) == 1
    cur.execute("update broker_market_source_consents set confirmed_by=null where group_connection_id=%s", (GC[O2],))
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers=H)
    assert r.status_code == 200, r.text
    assert n(cur, "select count(*) from auth.users where id=%s", USER) == 0
    assert n(cur, "select count(*) from organizations where id=%s", O2) == 1                    # someone else's workspace untouched
    assert n(cur, "select count(*) from organization_members where organization_id=%s and user_id=%s", O2, OTHER) == 1
