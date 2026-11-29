import importlib
from types import SimpleNamespace
import pytest

infra = importlib.import_module("routers.infra")


class FakeClient:
    def __init__(self, fail=False, status="applied"):
        self.calls, self.fail, self.status = [], fail, status

    def rpc(self, name, params, **k):
        self.calls.append((name, params))
        if self.fail:
            raise RuntimeError("db error")
        # chunks report "applied" (with skipped counts when stale rows were ignored); only finalize says stale
        return {"status": self.status if name == "finalize_group_snapshot" else "applied"}


def _setup(monkeypatch, client, flag="1"):
    st = SimpleNamespace(client=client, _normalize_phone=lambda v: v)
    monkeypatch.setattr(infra, "storage", st)
    monkeypatch.setattr(infra, "get_bus", lambda: SimpleNamespace(publish=lambda *a, **k: None))
    monkeypatch.setenv("PROPAI_GROUP_DIRECTORY_RPC", flag)


SNAP = {"groups": [{"id": "g1@g.us", "name": "A", "participants": [{"id": "1@s.whatsapp.net", "is_admin": True}]}],
        "data": {"broker_id": "b1"}, "snapshot_seq": 123}


def test_full_snapshot_one_rpc_with_seq(monkeypatch):
    c = FakeClient(); _setup(monkeypatch, c)
    infra._handle_system_event("group", "GROUPS_REFRESHED", SNAP, "inst", "t1")
    assert [n for n, _ in c.calls] == ["apply_group_chunk", "finalize_group_snapshot"]
    assert c.calls[0][1]["p_seq"] == 123 and c.calls[0][1]["p_groups"][0]["participants"][0]["is_admin"] is True
    assert c.calls[1][1]["p_jids"] == ["g1@g.us"]


def test_large_snapshot_is_chunked_and_finalized_once(monkeypatch):
    c = FakeClient(); _setup(monkeypatch, c); monkeypatch.setenv("PROPAI_GROUP_DIRECTORY_CHUNK", "10")
    snap = {"groups": [{"id": f"g{i}@g.us", "name": "n", "participants": []} for i in range(25)], "data": {"broker_id": "b1"}, "snapshot_seq": 5}
    infra._handle_system_event("group", "GROUPS_REFRESHED", snap, "inst", "t1")
    names = [n for n, _ in c.calls]
    assert names == ["apply_group_chunk"] * 3 + ["finalize_group_snapshot"]
    assert len(c.calls[-1][1]["p_jids"]) == 25


def test_chunk_failure_never_finalizes(monkeypatch):
    class Fail(FakeClient):
        def rpc(self, name, params, **k):
            self.calls.append((name, params))
            if len(self.calls) == 2: raise RuntimeError("db")
            return {"status": "applied"}
    c = Fail(); _setup(monkeypatch, c); monkeypatch.setenv("PROPAI_GROUP_DIRECTORY_CHUNK", "1")
    snap = {"groups": [{"id": f"g{i}@g.us", "name": "n"} for i in range(3)], "data": {"broker_id": "b1"}}
    with pytest.raises(RuntimeError):
        infra._handle_system_event("group", "GROUPS_REFRESHED", snap, "inst", "t1")
    assert "finalize_group_snapshot" not in [n for n, _ in c.calls]


def test_rpc_failure_raises_for_503_retry(monkeypatch):
    _setup(monkeypatch, FakeClient(fail=True))
    with pytest.raises(RuntimeError):
        infra._handle_system_event("group", "GROUPS_REFRESHED", SNAP, "inst", "t1")


def test_stale_is_success_noop(monkeypatch):
    _setup(monkeypatch, FakeClient(status="stale"))
    infra._handle_system_event("group", "GROUPS_REFRESHED", SNAP, "inst", "t1")


def test_empty_payload_makes_no_rpc(monkeypatch):
    c = FakeClient(); _setup(monkeypatch, c)
    infra._handle_system_event("group", "GROUPS_REFRESHED", {"groups": [], "data": {"broker_id": "b1"}}, "inst", "t1")
    assert c.calls == []


def test_single_group_event_uses_event_rpc_without_prune(monkeypatch):
    c = FakeClient(); _setup(monkeypatch, c)
    infra._handle_system_event("group", "GROUP_UPDATE", {"data": {"id": "g2@g.us", "name": "B", "broker_id": "b1"}}, "inst", "t1")
    assert [n for n, _ in c.calls] == ["apply_group_chunk"]


def test_flag_off_uses_legacy_path(monkeypatch):
    c = FakeClient(); _setup(monkeypatch, c, flag="")
    try:
        infra._handle_system_event("group", "GROUPS_REFRESHED", SNAP, "inst", "t1")
    except Exception:
        pass
    assert c.calls == []
