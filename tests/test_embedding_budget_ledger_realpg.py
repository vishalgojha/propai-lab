"""Ledger behaviour on a real scratch Postgres: concurrency, replay, clamping, restart persistence, no calendar reset."""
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
    pg.psql("insert into embedding_budget_grants values ('g','sarvam',1000,2,0,'t');")
    yield pg.get_uri()
    pg.cleanup()


def run(uri, sql, *args):
    c = psycopg2.connect(uri); c.autocommit = True
    try:
        cur = c.cursor(); cur.execute(sql, args)
        return cur.fetchall() if cur.description else None
    finally:
        c.close()


def committed(uri):
    return run(uri, "select committed_micro_inr from embedding_budget_grants where grant_id='g'")[0][0]


def test_concurrent_reserves_never_exceed_ceiling(uri):
    results = []
    def worker():
        results.append(run(uri, "select reserve_embedding_budget('g', 10)")[0][0])
    ts = [threading.Thread(target=worker) for _ in range(80)]  # 80 x 20 = 1600 > 1000
    [t.start() for t in ts]; [t.join() for t in ts]
    ok = [r for r in results if r is not None]
    assert len(ok) == 50 and committed(uri) == 1000
    assert run(uri, "select reserve_embedding_budget('g', 1)")[0][0] is None  # full: fails closed


def test_settle_clamps_replays_and_invalid_usage(uri):
    ids = [r[0] for r in run(uri, "select id from embedding_budget_reservations order by id limit 4")]
    before = committed(uri)
    run(uri, "select settle_embedding_budget(%s, 3)", ids[0])          # refund (10-3)*2 = 14
    assert committed(uri) == before - 14
    run(uri, "select settle_embedding_budget(%s, 3)", ids[0])          # replay: no second refund
    assert committed(uri) == before - 14
    run(uri, "select settle_embedding_budget(%s, 99999)", ids[1])      # over-report clamps to reserved: no refund, no extra charge
    assert committed(uri) == before - 14
    run(uri, "select settle_embedding_budget(%s, -5)", ids[2])         # negative clamps to 0: refund full 20
    assert committed(uri) == before - 14 - 20
    run(uri, "select settle_embedding_budget(%s, NULL)", ids[3])       # missing usage: stays fully counted
    assert committed(uri) == before - 14 - 20
    run(uri, "select settle_embedding_budget(999999, 1)")              # unknown reservation: no-op
    assert committed(uri) == before - 14 - 20


def test_new_connection_sees_state_and_no_time_reset(uri):
    # state lives in tables only: a fresh connection (process restart) sees it, and nothing keys on date
    n = committed(uri)
    run(uri, "update embedding_budget_reservations set created_at = created_at - interval '400 days'")
    assert committed(uri) == n
    assert run(uri, "select reserve_embedding_budget('g', 100000)")[0][0] is None
