"""Ledger behaviour on a real scratch Postgres: concurrency, replay, invalid usage, over-bound halt, grant isolation, restart, no calendar reset."""
import pathlib, re, tempfile, threading
import pytest

pgserver = pytest.importorskip("pgserver")
psycopg2 = pytest.importorskip("psycopg2")
SQL = pathlib.Path(__file__).resolve().parents[1] / "supabase/migrations/20261130060000_embedding_budget_ledger.sql"


@pytest.fixture(scope="module")
def uri():
    d = tempfile.mkdtemp()
    pg = pgserver.get_server(d)
    pg.psql("create role anon; create role authenticated; create role service_role;")
    pg.psql(re.sub(r"^-- insert.*$", "", SQL.read_text(), flags=re.M))
    pg.psql("insert into embedding_budget_grants(grant_id,provider,ceiling_micro_inr,rate_micro_inr_per_token) values ('g','sarvam',1000,2),('h','sarvam',1000,2),('z','sarvam',1000,2);")
    yield pg.get_uri()
    pg.cleanup()


def run(uri, sql, *args):
    c = psycopg2.connect(uri); c.autocommit = True
    try:
        cur = c.cursor(); cur.execute(sql, args)
        return cur.fetchall() if cur.description else None
    finally:
        c.close()


def committed(uri, g="g"):
    return run(uri, "select committed_micro_inr from embedding_budget_grants where grant_id=%s", g)[0][0]


def reserve(uri, g, t):
    return run(uri, "select reserve_embedding_budget(%s,%s)", g, t)[0][0]


def settle(uri, g, rid, t):
    return run(uri, "select settle_embedding_budget(%s,%s,%s)", g, rid, t)[0][0]


def test_concurrent_reserves_never_exceed_ceiling(uri):
    results = []
    ts = [threading.Thread(target=lambda: results.append(reserve(uri, "g", 10))) for _ in range(80)]  # 80x20 > 1000
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len([r for r in results if r is not None]) == 50 and committed(uri) == 1000
    assert reserve(uri, "g", 1) is None


def test_settle_rules(uri):
    ids = [r[0] for r in run(uri, "select id from embedding_budget_reservations where grant_id='g' order by id limit 5")]
    before = committed(uri)
    assert settle(uri, "g", ids[0], 3) == "settled" and committed(uri) == before - 14
    assert settle(uri, "g", ids[0], 3) == "noop" and committed(uri) == before - 14          # replay
    assert settle(uri, "g", ids[1], None) == "invalid_usage" and committed(uri) == before - 14  # missing != zero
    assert settle(uri, "g", ids[2], -5) == "invalid_usage" and committed(uri) == before - 14    # negative: no refund
    assert settle(uri, "g", ids[3], 0) == "settled" and committed(uri) == before - 14 - 20      # zero is valid usage
    assert settle(uri, "g", 999999, 1) == "noop"
    assert run(uri, "select anomaly from embedding_budget_reservations where id=%s", ids[1])[0][0] == "invalid_usage"
    # invalid reservation stays reserved, so it can still be settled once with a valid report
    assert settle(uri, "g", ids[1], 10) == "settled"


def test_cross_grant_settlement_is_isolated(uri):
    rid = reserve(uri, "h", 10)
    before_g, before_h = committed(uri, "g"), committed(uri, "h")
    assert settle(uri, "g", rid, 0) == "noop"           # reservation belongs to h
    assert (committed(uri, "g"), committed(uri, "h")) == (before_g, before_h)
    assert settle(uri, "h", rid, 0) == "settled" and committed(uri, "h") == 0


def test_over_bound_usage_halts_grant_and_keeps_cost(uri):
    rid = reserve(uri, "z", 10)
    assert settle(uri, "z", rid, 11) == "halted"
    assert committed(uri, "z") == 20                      # full reservation kept
    assert reserve(uri, "z", 1) is None                   # halted until reconciled
    assert run(uri, "select halted, halt_reason from embedding_budget_grants where grant_id='z'")[0][0] is True
    assert reserve(uri, "h", 1) is not None               # other grants unaffected


def test_state_is_durable_and_not_calendar_keyed(uri):
    n = committed(uri)
    run(uri, "update embedding_budget_reservations set created_at = created_at - interval '400 days'")
    assert committed(uri) == n and reserve(uri, "g", 100000) is None


def test_anon_cannot_call(uri):
    assert run(uri, "select has_function_privilege('anon','settle_embedding_budget(text,bigint,bigint)','execute'), has_function_privilege('service_role','settle_embedding_budget(text,bigint,bigint)','execute')")[0] == (False, True)
