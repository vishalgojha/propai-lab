import importlib
from types import SimpleNamespace

infra = importlib.import_module("routers.infra")


class FakeStorage:
    def __init__(self, fail_members=False):
        self.fail_members = fail_members
        self.pruned = []
        self.upserts = []

    def _normalize_phone(self, v):
        return v

    def upsert_sync_job(self, **kw):
        pass

    def upsert_group_members(self, *a, **k):
        if self.fail_members:
            raise RuntimeError("db down")

    def prune_group_members(self, **k):
        self.pruned.append(("members", k["group_id"]))
        return 0

    def upsert_whatsapp_conversations(self, tenant, broker, instance, rows):
        self.upserts.append([r["jid"] for r in rows])
        return len(rows)

    def prune_whatsapp_conversations(self, **k):
        self.pruned.append(("conversations", sorted(k["keep_jids"])))
        return 0

    def prune_sync_jobs(self, **k):
        self.pruned.append(("jobs", sorted(k["keep_jids"])))
        return 0


def _payload():
    return {"groups": [{"id": "g1@g.us", "name": "A", "participants": [{"id": "1@s.whatsapp.net"}]},
                       {"id": "g2@g.us", "name": "B", "participants": []}],
            "data": {"broker_id": "b1"}}


def _run(monkeypatch, st):
    monkeypatch.setattr(infra, "storage", st)
    monkeypatch.setattr(infra, "get_bus", lambda: SimpleNamespace(publish=lambda *a, **k: None))
    infra._handle_system_event("group", "GROUPS_REFRESHED", _payload(), "inst", "t1")


def test_complete_snapshot_prunes_and_persists(monkeypatch):
    st = FakeStorage()
    _run(monkeypatch, st)
    assert st.upserts == [["g1@g.us", "g2@g.us"]]
    assert ("conversations", ["g1@g.us", "g2@g.us"]) in st.pruned


def test_partial_persistence_does_not_prune_and_raises(monkeypatch):
    st = FakeStorage(fail_members=True)
    try:
        _run(monkeypatch, st)
        raised = False
    except RuntimeError:
        raised = True
    assert raised
    assert not any(kind in {"conversations", "jobs"} for kind, _ in st.pruned)
    assert not any(kind == "members" for kind, _ in st.pruned)


def test_retry_of_same_snapshot_is_idempotent(monkeypatch):
    st = FakeStorage()
    _run(monkeypatch, st)
    _run(monkeypatch, st)
    assert st.upserts[0] == st.upserts[1]


def test_empty_snapshot_never_prunes(monkeypatch):
    st = FakeStorage()
    monkeypatch.setattr(infra, "storage", st)
    monkeypatch.setattr(infra, "get_bus", lambda: SimpleNamespace(publish=lambda *a, **k: None))
    infra._handle_system_event("group", "GROUPS_REFRESHED", {"groups": [], "data": {"broker_id": "b1"}}, "inst", "t1")
    assert st.pruned == []

