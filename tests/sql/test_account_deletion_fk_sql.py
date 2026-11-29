"""Purge-isolation test on a LOCAL scratch Postgres built from production schema METADATA (table/column names,
FK targets and delete actions read read-only 2026-11-30; no production data). Never touches production.
Run: /tmp/pgv/bin/python -m pytest tests/sql/test_account_deletion_fk_sql.py -q"""
import pathlib, random, uuid
import pytest

pgserver = pytest.importorskip("pgserver")
psycopg2 = pytest.importorskip("psycopg2")
import account_deletion as ad

FIX = pathlib.Path(__file__).resolve().parents[1] / "fixtures"
LIVE, ORGFK = {}, {}
for tok in (FIX / "live_schema_meta_20261130.txt").read_text().split():
    p = tok.split("|")
    if len(p) == 4:
        LIVE[p[0]] = p[1].split(",") if p[1] else []
        ORGFK[p[0]] = [x for x in p[2].split(",") if "->organizations:" in x]
EDGES = []
for tok in (FIX / "live_fk_meta_20261130.txt").read_text().split(" @@ ")[2].split():
    if ">" in tok and "." in tok:
        child, rest = tok.split(">")
        parent, act = rest.rsplit(":", 1)
        t, cols = child.split(".", 1)
        EDGES.append((t, cols, parent, act))
O1, O2, USER = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
ACT = {"a": "NO ACTION", "c": "CASCADE", "n": "SET NULL", "r": "RESTRICT", "d": "SET DEFAULT"}


def rid(t, o):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{t}/{o}"))


@pytest.fixture()
def con(tmp_path_factory):
    srv = pgserver.get_server(tmp_path_factory.mktemp("pg"))
    conn = psycopg2.connect(srv.get_uri()); conn.autocommit = True
    cur = conn.cursor()
    cur.execute("create table organizations(id uuid primary key)")
    cur.execute("create table user_profiles(id uuid primary key, auth_user_id uuid, tenant_id uuid)")
    tabs = {t: cols for t, cols in ad.TABLES.items()}
    for t, cols in tabs.items():
        cs = ", ".join(f'"{x}" uuid' for x in cols)
        cur.execute(f'create table "{t}"(id uuid primary key, {cs})')
    for t in ad.BROKER_TABLES:
        cur.execute(f'create table if not exists "{t}"(id uuid primary key, broker_id text)')
    cur.execute("create table org_whatsapp_connections(id uuid primary key, organization_id uuid, broker_id text)")
    cur.execute("create table billing_subscriptions(id uuid primary key, organization_id uuid)")
    edge_cols = {}
    for t, cols, parent, act in EDGES:
        if t in tabs and parent in tabs and "+" not in cols:
            cur.execute(f'alter table "{t}" add column if not exists "{cols}" uuid')
            edge_cols[(t, cols)] = (parent, act)
    # data: one row per table per org; FK columns point at the same org's parent row
    for o in (O1, O2):
        cur.execute("insert into organizations values (%s)", (o,))
        for t, cols in tabs.items():
            vals = [o] * len(cols)
            ec = [(c, rid(p, o)) for (tt, c), (p, a) in edge_cols.items() if tt == t]
            names = ", ".join(['id'] + [f'"{c}"' for c in cols] + [f'"{c}"' for c, _ in ec])
            cur.execute(f'insert into "{t}"({names}) values ({", ".join(["%s"] * (1 + len(cols) + len(ec)))})',
                        [rid(t, o)] + vals + [v for _, v in ec])
        cur.execute("insert into org_whatsapp_connections values (%s,%s,%s)", (rid("c", o), o, "b-" + o[:4]))
        cur.execute("insert into billing_subscriptions values (%s,%s)", (rid("b", o), o))
        for t in ad.BROKER_TABLES:
            cur.execute(f'insert into "{t}" values (%s,%s)', (rid(t, o), "b-" + o[:4]))
        cur.execute("insert into user_profiles values (%s,%s,%s)", (rid("u", o), USER if o == O1 else str(uuid.uuid4()), o))
    # now add the real FKs (after data) so delete order matters
    for t, cs in ORGFK.items():
        for x in cs:
            col, rest = x.split("->")
            act = ACT[rest.split(":")[1]]
            if t in tabs and col in tabs[t]:
                cur.execute(f'alter table "{t}" add foreign key ("{col}") references organizations(id) on delete {act}')
    cur.execute("alter table user_profiles add foreign key (tenant_id) references organizations(id)")
    for (t, c), (p, a) in edge_cols.items():
        cur.execute(f'alter table "{t}" add foreign key ("{c}") references "{p}"(id) on delete {ACT[a]}')
    yield conn


def counts(con, o):
    cur = con.cursor(); n = 0
    for t, cols in ad.TABLES.items():
        cur.execute(f'select count(*) from "{t}" where "{cols[0]}"=%s', (o,)); n += cur.fetchone()[0]
    return n


def deps(con, fail=None, shuffle=None):
    cur = con.cursor()
    def purge(t, col, v):
        if fail and fail(t):
            raise RuntimeError("injected")
        cur.execute(f'delete from "{t}" where "{col}"=%s', (v,))
    d = ad.Deps(user_id=USER, memberships=[{"organization_id": O1, "role_id": 1}],
                members_by_org={O1: [{"user_id": USER, "role_id": 1}]}, owner_role_ids={1},
                connections_by_org={O1: [{"id": 1, "broker_id": "b-" + O1[:4]}]},
                subscription_for_org=lambda o: None, cancel_subscription=lambda s: True,
                reset_whatsapp=lambda b: {"credentials_deleted": True, "mapping_deleted": True},
                purge_table=purge,
                detach_profiles=lambda o: cur.execute("update user_profiles set tenant_id=null where tenant_id=%s", (o,)),
                delete_org=lambda o: cur.execute("delete from organizations where id=%s", (o,)),
                remove_membership=lambda o, u: None,
                delete_profile=lambda u: cur.execute("delete from user_profiles where auth_user_id=%s", (u,)),
                delete_auth_user=lambda u: None)
    return d


def test_full_purge_deletes_only_caller_org_and_org_row_delete_succeeds(con):
    before2 = counts(con, O2)
    assert counts(con, O1) >= len(ad.TABLES) and before2 >= len(ad.TABLES)
    ad.run_account_deletion(deps(con), "DELETE")
    cur = con.cursor()
    assert counts(con, O1) == 0
    cur.execute("select count(*) from organizations where id=%s", (O1,)); assert cur.fetchone()[0] == 0
    assert counts(con, O2) == before2                      # other tenant untouched
    cur.execute("select count(*) from organizations where id=%s", (O2,)); assert cur.fetchone()[0] == 1
    cur.execute("select count(*) from user_profiles where tenant_id=%s", (O2,)); assert cur.fetchone()[0] == 1
    for t in ad.BROKER_TABLES + ["org_whatsapp_connections", "billing_subscriptions"]:
        cur.execute(f'select count(*) from "{t}"'); assert cur.fetchone()[0] == 1   # only O2's remain


def test_partial_failure_keeps_org_and_login_then_retry_completes(con):
    cur = con.cursor()
    auth_deleted = []
    d = deps(con, fail=lambda t: t == "raw_messages")
    d.delete_auth_user = lambda u: auth_deleted.append(u)
    with pytest.raises(ad.DeletionError) as e:
        ad.run_account_deletion(d, "DELETE")
    assert e.value.code == "purge_incomplete" and "raw_messages" in e.value.receipt["failed"]
    cur.execute("select count(*) from organizations where id=%s", (O1,)); assert cur.fetchone()[0] == 1   # org kept
    assert not auth_deleted                                                                              # login kept
    d2 = deps(con)
    ad.run_account_deletion(d2, "DELETE")                                                                # retry on partial state
    assert counts(con, O1) == 0
    cur.execute("select count(*) from organizations where id=%s", (O1,)); assert cur.fetchone()[0] == 0


def test_reversed_and_shuffled_registry_order_still_completes(con, monkeypatch):
    items = list(ad.TABLES.items()); random.Random(3).shuffle(items)
    monkeypatch.setattr(ad, "TABLES", dict(reversed(items)))
    ad.run_account_deletion(deps(con), "DELETE")
    assert counts(con, O1) == 0
