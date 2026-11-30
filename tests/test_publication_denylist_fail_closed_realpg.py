"""Disposable-Postgres coverage for fail-closed publication denylist checks.

public_market_publication_denylist holds the 414 raw messages from the
2026-11-13 pilot overshoot, blocked from public listings with owner approval
on 2026-11-17.

Production (verified live 2026-11-30 via pg_get_functiondef) already carries
the denylist guard in all three publication-path functions, but no repo
migration records that guard: a fresh replay of the repo migrations
(20261112120000, 20261113110000) installs versions WITHOUT it. The draft at
supabase/migrations_draft/20261130120000_publication_denylist_fail_closed.sql records
the production definitions so the guard cannot be silently lost; it changes
no production semantics (two payload paths plus group_name matching, no
nested {data,key,remoteJid} path).

These tests first pin that a fresh repo-migration replay leaks (denylisted
rows publish), then apply the draft and pin the closed production behavior on
insert, update, re-extract, manual sync, and the anonymous gate itself, and
pin that nested-only payloads remain unmatched exactly as in production.
"""
import uuid
from pathlib import Path

import psycopg2
import pytest
from psycopg2 import sql

TABLES = [a + '_' + b + '_' + d for a in ('residential', 'commercial') for b in ('sale', 'rent') for d in ('listings', 'requirements')]
DRAFT_MIGRATION = 'supabase/migrations_draft/20261130120000_publication_denylist_fail_closed.sql'


def _fn(migration, name):
    text = Path(migration).read_text()
    marker = 'create or replace function public.' + name
    start = text.index(marker)
    end = text.index('$fn$;', start) + len('$fn$;')
    return text[start:end]


# Repo migration versions: what a fresh replay installs (no denylist guard).
REPO_GATE = _fn('supabase/migrations/20261113110000_instinct_connection_publication_gate.sql', 'raw_message_has_public_group_source')
REPO_TRIGGER = _fn('supabase/migrations/20261112120000_group_public_market_boundary.sql', 'apply_raw_market_visibility')
REPO_SYNC = _fn('supabase/migrations/20261112120000_group_public_market_boundary.sql', 'sync_group_market_visibility')


@pytest.fixture(scope='module')
def db():
    admin = psycopg2.connect(host='/dev/shm/denylist-pg/socket', port=55442, dbname='postgres', user='postgres')
    admin.autocommit = True
    name = 'denylist_fc_' + uuid.uuid4().hex[:10]
    with admin.cursor() as q:
        q.execute(sql.SQL('create database {}').format(sql.Identifier(name)))
    c = psycopg2.connect(host='/dev/shm/denylist-pg/socket', port=55442, dbname=name, user='postgres')
    c.autocommit = True
    with c.cursor() as q:
        q.execute("""do $$ begin
            create role anon; exception when duplicate_object then null; end $$;
            do $$ begin create role authenticated; exception when duplicate_object then null; end $$;
            do $$ begin create role service_role; exception when duplicate_object then null; end $$;""")
        q.execute('''create table organizations(id uuid primary key);
         create table org_whatsapp_connections(id bigint primary key, organization_id uuid, is_active boolean);
         create table organization_group_connections(id bigserial primary key, organization_id uuid, whatsapp_connection_id bigint, group_jid text, group_name text, is_active boolean, opted_out boolean, public_market_source boolean);
         create table raw_messages(id bigint primary key, tenant_id uuid, group_name text, is_group boolean, raw_payload jsonb);
         create table public_market_publication_allowlist(tenant_id uuid primary key, whatsapp_connection_id bigint, enabled boolean);
         create table public_market_publication_denylist(raw_message_id bigint primary key);
        ''')
        for tb in TABLES:
            q.execute(sql.SQL('create table {}(id bigserial primary key, tenant_id uuid, raw_message_id bigint, visibility text, source_scope text)').format(sql.Identifier(tb)))
        # Fresh repo-migration replay state (no denylist guard) + triggers.
        q.execute(REPO_GATE)
        q.execute(REPO_TRIGGER)
        q.execute(REPO_SYNC)
        for tb in TABLES:
            q.execute(sql.SQL('create trigger {0} before insert or update of raw_message_id on public.{1} for each row execute function public.apply_raw_market_visibility()').format(sql.Identifier('trg_' + tb + '_market_visibility'), sql.Identifier(tb)))
    yield c
    c.close()
    with admin.cursor() as q:
        q.execute(sql.SQL('drop database {} with(force)').format(sql.Identifier(name)))
    admin.close()


@pytest.fixture
def seed(db):
    a = str(uuid.uuid4())
    with db.cursor() as q:
        for tb in TABLES:
            q.execute(sql.SQL('truncate {}').format(sql.Identifier(tb)))
        q.execute('truncate organization_group_connections, raw_messages, public_market_publication_allowlist, public_market_publication_denylist, org_whatsapp_connections, organizations cascade')
        q.execute('insert into organizations values(%s)', (a,))
        q.execute('insert into org_whatsapp_connections values(226,%s,true)', (a,))
        # Group 1: property, publishable. Group 2: flag off (unclear/non-property shape).
        q.execute("insert into organization_group_connections(organization_id,whatsapp_connection_id,group_jid,group_name,is_active,opted_out,public_market_source) values(%s,226,'1@g.us','ZZ-QA Prop',true,false,true)", (a,))
        q.execute("insert into organization_group_connections(organization_id,whatsapp_connection_id,group_jid,group_name,is_active,opted_out,public_market_source) values(%s,226,'2@g.us','ZZ-QA Other',true,false,false)", (a,))
        # 101: normal message (legacy payload path). 102: denylisted (same group).
        # 103: flagless group. 104: nested-only payload path with a group_name
        # that matches nothing (production semantics must NOT match it).
        q.execute("insert into raw_messages values(101,%s,'ZZ-QA Prop',true,'{\"key\":{\"remoteJid\":\"1@g.us\"}}')", (a,))
        q.execute("insert into raw_messages values(102,%s,'ZZ-QA Prop',true,'{\"key\":{\"remoteJid\":\"1@g.us\"}}')", (a,))
        q.execute("insert into raw_messages values(103,%s,'ZZ-QA Other',true,'{\"key\":{\"remoteJid\":\"2@g.us\"}}')", (a,))
        q.execute("insert into raw_messages values(104,%s,'ZZ-QA Nomatch',true,'{\"data\":{\"key\":{\"remoteJid\":\"1@g.us\"}}}')", (a,))
        q.execute('insert into public_market_publication_denylist values(102)')
        q.execute('insert into public_market_publication_allowlist values(%s,226,true)', (a,))
    return db, a


def vis(seed, msg_id, tb='residential_rent_listings'):
    c, a = seed
    with c.cursor() as q:
        q.execute(sql.SQL('select visibility, source_scope from {} where tenant_id=%s and raw_message_id=%s').format(sql.Identifier(tb)), (a, msg_id))
        return q.fetchall()


def insert(seed, msg_id, tb='residential_rent_listings'):
    c, a = seed
    with c.cursor() as q:
        q.execute(sql.SQL('insert into {}(tenant_id,raw_message_id) values(%s,%s)').format(sql.Identifier(tb)), (a, msg_id))


def test_repo_replay_trigger_leaks_denylisted(seed):
    """A fresh replay of the repo migrations installs a trigger with no
    denylist guard: a denylisted message in a publishable group is marked
    shared_market on insert."""
    insert(seed, 102)
    assert vis(seed, 102) == [('shared_market', 'whatsapp_group_public')]


def test_repo_replay_sync_leaks_denylisted(seed):
    c, a = seed
    insert(seed, 102)
    with c.cursor() as q:
        q.execute("update residential_rent_listings set visibility='workspace_private', source_scope='whatsapp_private'")
        q.execute('select sync_group_market_visibility(%s,%s,%s,%s)', (a, '1@g.us', 'ZZ-QA Prop', True))
    assert vis(seed, 102) == [('shared_market', 'whatsapp_group_public')]


def test_repo_replay_gate_admits_denylisted(seed):
    c, _ = seed
    with c.cursor() as q:
        q.execute('select raw_message_has_public_group_source(102)')
        assert q.fetchone()[0] is True


def apply_draft(db):
    with db.cursor() as q:
        q.execute(Path(DRAFT_MIGRATION).read_text())


def test_draft_closes_insert_update_reextract(seed):
    c, a = seed
    apply_draft(c)
    # Existing shared row for the denylisted message closes on the next
    # raw_message_id write (re-extract shape).
    insert(seed, 102)
    with c.cursor() as q:
        q.execute("update residential_rent_listings set visibility='shared_market', source_scope='whatsapp_group_public' where tenant_id=%s", (a,))
        q.execute('update residential_rent_listings set raw_message_id=102 where tenant_id=%s', (a,))
    assert set(vis(seed, 102)) == {('workspace_private', 'whatsapp_private')}
    # New insert for the denylisted message stays private.
    insert(seed, 102, 'commercial_sale_listings')
    assert vis(seed, 102, 'commercial_sale_listings') == [('workspace_private', 'whatsapp_private')]
    # The normal message in the same group still publishes.
    insert(seed, 101)
    assert vis(seed, 101) == [('shared_market', 'whatsapp_group_public')]
    # Re-extract flipping raw_message_id private->public and public->private.
    with c.cursor() as q:
        q.execute('update residential_rent_listings set raw_message_id=102 where tenant_id=%s and raw_message_id=101', (a,))
    assert set(vis(seed, 102)) == {('workspace_private', 'whatsapp_private')}
    with c.cursor() as q:
        q.execute('update residential_rent_listings set raw_message_id=101 where tenant_id=%s and raw_message_id=102', (a,))
    assert ('shared_market', 'whatsapp_group_public') in vis(seed, 101)


def test_draft_gate_excludes_denylisted(seed):
    c, _ = seed
    apply_draft(c)
    with c.cursor() as q:
        q.execute('select raw_message_has_public_group_source(102), raw_message_has_public_group_source(101)')
        assert q.fetchone() == (False, True)


def test_draft_sync_skips_denylisted_and_other_groups_untouched(seed):
    c, a = seed
    apply_draft(c)
    insert(seed, 101)
    insert(seed, 102)
    insert(seed, 103)
    with c.cursor() as q:
        q.execute('select sync_group_market_visibility(%s,%s,%s,%s)', (a, '1@g.us', 'ZZ-QA Prop', True))
    assert ('shared_market', 'whatsapp_group_public') in vis(seed, 101)
    assert vis(seed, 102) == [('workspace_private', 'whatsapp_private')]
    # Group 2's row was not in scope of this sync call.
    assert vis(seed, 103) == [('workspace_private', 'whatsapp_private')]


def test_nested_payload_path_stays_unmatched(seed):
    """Production matching uses only the two flat payload paths plus
    group_name. A message whose group is reachable only through the nested
    {data,key,remoteJid} path must remain unpublished, exactly as before."""
    c, _ = seed
    apply_draft(c)
    with c.cursor() as q:
        q.execute('select raw_message_has_public_group_source(104)')
        assert q.fetchone()[0] is False
    insert(seed, 104)
    assert vis(seed, 104) == [('workspace_private', 'whatsapp_private')]


def test_allowlist_still_authoritative(seed):
    c, a = seed
    apply_draft(c)
    with c.cursor() as q:
        q.execute('update public_market_publication_allowlist set enabled=false')
    insert(seed, 101)
    assert vis(seed, 101) == [('workspace_private', 'whatsapp_private')]


def test_null_raw_message_id_untouched(seed):
    c, a = seed
    apply_draft(c)
    with c.cursor() as q:
        q.execute("insert into residential_rent_listings(tenant_id,raw_message_id,visibility,source_scope) values(%s,null,'team','manual')", (a,))
        q.execute('select visibility, source_scope from residential_rent_listings where tenant_id=%s', (a,))
        assert q.fetchone() == ('team', 'manual')


def test_flagless_group_never_publishes(seed):
    c, a = seed
    apply_draft(c)
    insert(seed, 103)
    assert vis(seed, 103) == [('workspace_private', 'whatsapp_private')]
