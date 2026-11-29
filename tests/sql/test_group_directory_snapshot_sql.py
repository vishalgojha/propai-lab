"""Runs the draft migration on a LOCAL scratch Postgres (pgserver). Never touches production.
Run: /tmp/pgv/bin/python -m pytest tests/sql -q   (needs: pip install pgserver psycopg2-binary)"""
import json, pathlib, threading, uuid
import pytest

pgserver = pytest.importorskip("pgserver")
psycopg2 = pytest.importorskip("psycopg2")
ROOT = pathlib.Path(__file__).resolve().parents[2]
T = str(uuid.uuid4())


@pytest.fixture(scope="module")
def dsn(tmp_path_factory):
    srv = pgserver.get_server(tmp_path_factory.mktemp("pg"))
    uri = srv.get_uri()
    con = psycopg2.connect(uri); con.autocommit = True
    cur = con.cursor()
    for r in ("anon", "authenticated", "service_role"):
        cur.execute(f"do $$ begin if not exists (select 1 from pg_roles where rolname='{r}') then create role {r} nologin; end if; end $$")
    cur.execute("alter default privileges in schema public grant execute on functions to anon, authenticated, service_role")
    cur.execute("grant usage on schema public to anon, authenticated, service_role")
    cur.execute("create table organizations(id uuid primary key)")
    # Minimal copies of the real tables (columns/constraints from supabase/migrations/20260722032226 and 20260722040000);
    # the real files need Supabase-only objects (auth.uid, roles) that a plain Postgres lacks.
    cur.execute("""create table public.whatsapp_conversations (
        id bigint generated always as identity primary key,
        tenant_id uuid not null references organizations(id) on delete cascade,
        broker_id text not null, instance text not null default '', conversation_jid text not null,
        conversation_type text not null check (conversation_type in ('group','broadcast','direct')),
        display_name text not null default '', unread_count integer not null default 0, message_count integer not null default 0,
        last_message_at timestamptz, last_seen_at timestamptz not null default now(), source text not null default 'live',
        metadata jsonb not null default '{}'::jsonb, created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
        unique (tenant_id, broker_id, conversation_jid))""")
    cur.execute("""create table public.group_members (
        id bigint generated always as identity primary key, tenant_id uuid not null, group_id text not null, member_jid text not null,
        member_phone text, display_name text, is_admin boolean default false, first_seen_at timestamptz not null default now(),
        last_seen_at timestamptz not null default now(), unique (tenant_id, group_id, member_jid))""")
    cur.execute((ROOT / "supabase/migrations_draft/group_directory_snapshot.sql").read_text())
    cur.execute("insert into organizations values (%s)", (T,))
    yield uri
    con.close()


def call(uri, fn, *args):
    con = psycopg2.connect(uri); cur = con.cursor()
    cur.execute(f"select public.{fn}(%s::uuid,'b1',%s::bigint,'i',%s::jsonb)", (T, args[0], json.dumps(args[1])))
    r = cur.fetchone()[0]; con.commit(); con.close(); return r


def grp(jid, *members, name=None):
    return {"jid": jid, "name": name or jid, "metadata": {}, "participants": [{"member_jid": m} for m in members]}


def rows(uri, q):
    con = psycopg2.connect(uri); cur = con.cursor(); cur.execute(q); r = cur.fetchall(); con.close(); return r


def test_apply_stale_empty_and_prune(dsn):
    assert call(dsn, "apply_group_directory_snapshot", 100, [grp("a@g.us", "m1", "m2"), grp("b@g.us", "m3")])["status"] == "applied"
    assert call(dsn, "apply_group_directory_snapshot", 90, [grp("c@g.us", "m9")])["status"] == "stale"
    assert call(dsn, "apply_group_directory_snapshot", 110, [])["status"] == "empty_ignored"
    assert {r[0] for r in rows(dsn, "select conversation_jid from whatsapp_conversations")} == {"a@g.us", "b@g.us"}
    call(dsn, "apply_group_directory_snapshot", 120, [grp("a@g.us", "m1")])
    assert {r[0] for r in rows(dsn, "select conversation_jid from whatsapp_conversations")} == {"a@g.us"}
    assert {r[0] for r in rows(dsn, "select member_jid from group_members where group_id='a@g.us'")} == {"m1"}


def test_concurrent_old_and_new_snapshot_never_lets_old_win(dsn):
    out = {}
    def run(seq, jid):
        out[seq] = call(dsn, "apply_group_directory_snapshot", seq, [grp(jid, "mx")])
    ts = [threading.Thread(target=run, args=(s, j)) for s, j in [(300, "old@g.us"), (400, "new@g.us")]]
    [t.start() for t in ts]; [t.join() for t in ts]
    jids = {r[0] for r in rows(dsn, "select conversation_jid from whatsapp_conversations")}
    assert jids == {"new@g.us"}  # whichever ran first, the newer snapshot's directory is the final state


def test_single_group_event_ordering(dsn):
    assert call(dsn, "apply_group_event", 350, grp("late@g.us", "m1"))["status"] == "stale"      # older than snapshot, not listed
    assert call(dsn, "apply_group_event", 500, grp("new@g.us", "m1", "m2"))["status"] == "applied"
    assert call(dsn, "apply_group_event", 450, grp("new@g.us", "zz", name="OLD NAME"))["status"] == "applied"  # no-op: row newer
    assert rows(dsn, "select display_name from whatsapp_conversations where conversation_jid='new@g.us'")[0][0] == "new@g.us"
    assert {r[0] for r in rows(dsn, "select member_jid from group_members where group_id='new@g.us'")} == {"m1", "m2"}


def test_failure_rolls_back_everything(dsn):
    before = rows(dsn, "select conversation_jid, directory_seq from whatsapp_conversations order by 1")
    bad = [grp("ok@g.us", "m1"), {"jid": "bad@g.us", "participants": [{"member_jid": "x", "is_admin": "notbool"}]}]
    with pytest.raises(Exception):
        call(dsn, "apply_group_directory_snapshot", 900, bad)
    assert rows(dsn, "select conversation_jid, directory_seq from whatsapp_conversations order by 1") == before
    assert rows(dsn, "select last_seq from group_snapshot_state")[0][0] == 400


def test_many_concurrent_snapshots_highest_seq_wins(dsn):
    import random
    seqs = list(range(1000, 1020)); random.shuffle(seqs)
    ts = [threading.Thread(target=lambda s=s: call(dsn, "apply_group_directory_snapshot", s, [grp(f"g{s}@g.us", f"m{s}")])) for s in seqs]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert {r[0] for r in rows(dsn, "select conversation_jid from whatsapp_conversations")} == {"g1019@g.us"}
    assert rows(dsn, "select last_seq from group_snapshot_state")[0][0] == 1019


import time

NOW_NS = lambda: time.time_ns()


def test_clock_ahead_beyond_limit_is_rejected_and_stores_nothing(dsn):
    before = rows(dsn, "select last_seq from group_snapshot_state")[0][0]
    r = call(dsn, "apply_group_directory_snapshot", NOW_NS() + 3600 * 10**9, [grp("future@g.us", "m")])
    assert r["status"] == "rejected_future"
    assert rows(dsn, "select last_seq from group_snapshot_state")[0][0] == before
    assert not rows(dsn, "select 1 from whatsapp_conversations where conversation_jid='future@g.us'")
    r = call(dsn, "apply_group_event", NOW_NS() + 3600 * 10**9, grp("future2@g.us", "m"))
    assert r["status"] == "rejected_future"


def test_clock_behind_after_step_back_is_ignored_without_deleting(dsn):
    good = NOW_NS()
    assert call(dsn, "apply_group_directory_snapshot", good, [grp("keep1@g.us", "m"), grp("keep2@g.us", "m")])["status"] == "applied"
    stepped_back = good - 10 * 10**9           # producer clock stepped back 10s, snapshot lacks keep2
    assert call(dsn, "apply_group_directory_snapshot", stepped_back, [grp("keep1@g.us", "m")])["status"] == "stale"
    assert {r[0] for r in rows(dsn, "select conversation_jid from whatsapp_conversations")} == {"keep1@g.us", "keep2@g.us"}
    # recovers once the producer clock passes the stored seq again
    assert call(dsn, "apply_group_directory_snapshot", good + 10**9, [grp("keep1@g.us", "m")])["status"] == "applied"


def test_ahead_within_limit_can_outrank_a_real_newer_snapshot_documented_bound(dsn):
    """Known bound: a producer clock <60s ahead can make its OLDER snapshot outrank a newer one from a
    differently-skewed producer. The ingestor is a single producer, so this needs two producers with skewed clocks."""
    base = NOW_NS()
    call(dsn, "apply_group_directory_snapshot", base + 30 * 10**9, [grp("skewA@g.us", "m")])          # ahead 30s
    r = call(dsn, "apply_group_directory_snapshot", base + 1 * 10**9, [grp("skewB@g.us", "m")])       # truly newer, ignored
    assert r["status"] == "stale"


def test_grants_only_service_role(dsn):
    con = psycopg2.connect(dsn); con.autocommit = True; cur = con.cursor()
    for fn in ("apply_group_directory_snapshot(uuid,text,bigint,text,jsonb)", "apply_group_event(uuid,text,bigint,text,jsonb)", "_apply_group_row(uuid,text,bigint,text,jsonb)"):
        cur.execute("select has_function_privilege('anon', %s, 'execute'), has_function_privilege('authenticated', %s, 'execute'), has_function_privilege('service_role', %s, 'execute')", (f"public.{fn}",) * 3)
        anon, auth, svc = cur.fetchone()
        assert not anon and not auth
        if not fn.startswith("_"):
            assert svc
    con.close()


def test_representative_volume(dsn):
    import time as t
    groups = [grp(f"vol{i}@g.us", *[f"p{i}_{j}@s.whatsapp.net" for j in range(200)]) for i in range(600)]  # 120k members
    seq = NOW_NS() + 50 * 10**9
    t0 = t.time(); r = call(dsn, "apply_group_directory_snapshot", seq, groups); first = t.time() - t0
    t0 = t.time(); r2 = call(dsn, "apply_group_directory_snapshot", seq + 1, groups); second = t.time() - t0
    n = rows(dsn, "select count(*) from group_members where group_id like 'vol%'")[0][0]
    print(f"VOLUME first={first:.1f}s rerun={second:.1f}s members={n} payload_mb={len(json.dumps(groups))/1e6:.1f}")
    assert r["status"] == "applied" and r2["status"] == "applied" and n == 120000
    assert first < 60 and second < 60
