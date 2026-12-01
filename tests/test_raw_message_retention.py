import logging
from datetime import datetime, timedelta, timezone

import scheduler


NOW = datetime.now(timezone.utc)
OLD = (NOW - timedelta(days=45)).isoformat()
FRESH = (NOW - timedelta(days=5)).isoformat()


class Query:
    def __init__(self, client, table, select_args, select_kwargs=None):
        self.client = client
        self.table = table
        self.select_args = select_args
        self.select_kwargs = select_kwargs or {}
        self._lt = None
        self._gt = None
        self._range = None
        self._delete_ids = None

    def select(self, *a, **k):
        return self

    def lt(self, field, value):
        self._lt = (field, value)
        return self

    def gt(self, field, value):
        self._gt = (field, value)
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, n):
        self._range = (0, n - 1)
        return self

    def range(self, a, b):
        self._range = (a, b)
        return self

    def in_(self, _field, ids):
        self._delete_ids = list(ids)
        return self

    def delete(self):
        return self

    def execute(self):
        if self.client.deleting and self._delete_ids is not None:
            self.client.deleted.extend(self._delete_ids)
            return type("Result", (), {"data": []})()
        field, value = self._lt
        rows = [r for r in self.client.rows if str(r.get(field) or "") < value]
        if self._gt:
            gfield, gvalue = self._gt
            rows = [r for r in rows if (r.get(gfield) or 0) > gvalue]
        rows = sorted(rows, key=lambda r: r.get("id") or 0)
        a, b = self._range or (0, len(rows) - 1)
        page = rows[a:b + 1]
        cols = self.select_args[0] if self.select_args else "id"
        wanted = [c.strip() for c in cols.split(",")]
        count = len(rows) if self.select_kwargs.get("count") == "exact" else None
        return type("Result", (), {
            "data": [{k: r.get(k) for k in wanted} for r in page],
            "count": count,
        })()


class Client:
    def __init__(self, rows):
        self.rows = rows
        self.deleted = []
        self.deleting = False

    def table(self, name):
        assert name == "raw_messages"
        client = self

        class T:
            def select(self, *a, **k):
                return Query(client, name, a, k)

            def delete(self):
                client.deleting = True
                return Query(client, name, ("id",))

        return T()


def _runner(client, monkeypatch, env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(scheduler, "get_app_storage", lambda: type("S", (), {"client": client})())
    return scheduler.RawMessageRetentionRunner()


def _rows():
    return [
        {"id": 1, "tenant_id": "t-a", "created_at": OLD, "timestamp": OLD},
        {"id": 2, "tenant_id": "t-a", "created_at": OLD, "timestamp": FRESH},
        {"id": 3, "tenant_id": "t-b", "created_at": OLD, "timestamp": OLD},
        {"id": 4, "tenant_id": "t-b", "created_at": FRESH, "timestamp": FRESH},
    ]


def test_dry_run_reports_and_never_deletes(monkeypatch, caplog):
    client = Client(_rows())
    runner = _runner(client, monkeypatch, {"RAW_MESSAGE_RETENTION_BATCH": "2"})
    with caplog.at_level(logging.INFO):
        runner._run_cycle()
    assert client.deleted == []
    text = caplog.text
    assert "dry-run" in text
    assert "3 rows older than 30d" in text  # created_at: ids 1,2,3
    assert "2 by message timestamp" in text  # timestamp: ids 1,3
    assert "2 tenants" in text
    assert "'t-a': 2" in text and "'t-b': 1" in text


def test_delete_path_gated_and_batched(monkeypatch, caplog):
    client = Client(_rows())
    runner = _runner(client, monkeypatch, {
        "RAW_MESSAGE_RETENTION_DELETE_ENABLED": "true",
        "RAW_MESSAGE_RETENTION_BATCH": "100",
    })
    with caplog.at_level(logging.INFO):
        runner._run_cycle()
    assert sorted(client.deleted) == [1, 2, 3]
    assert "DELETE ENABLED" in caplog.text


def test_runner_disabled_by_env(monkeypatch):
    client = Client(_rows())
    runner = _runner(client, monkeypatch, {"RAW_MESSAGE_RETENTION_ENABLED": "false"})
    runner.start()
    assert runner._thread is None
