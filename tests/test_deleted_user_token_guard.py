import asyncio
import pytest
from fastapi.security import HTTPAuthorizationCredentials
import routers.common as common


class Resp:
    def __init__(self, code, body=None, bad=False): self.status_code, self.body, self.bad = code, body or {}, bad
    def json(self):
        if self.bad: raise ValueError('x')
        return self.body


class Http:
    def __init__(self, code=None, exc=None, body=None, bad=False): self.code, self.exc, self.calls, self.body, self.bad = code, exc, 0, body, bad
    def get(self, *a, **k):
        self.calls += 1
        if self.exc: raise self.exc
        return Resp(self.code, self.body, self.bad)


def _storage(http):
    class C: _http = http; _base_url = "https://x"
    class S: client = C()
    return S()


@pytest.fixture(autouse=True)
def clear():
    common._USER_STATE_CACHE.clear(); yield; common._USER_STATE_CACHE.clear()


def _user(monkeypatch, http, sub="u1"):
    monkeypatch.setattr(common, "storage", _storage(http))
    monkeypatch.setattr(common, "verify_supabase_token", lambda t: {"sub": sub, "email": "a@b.c"})
    return asyncio.run(common.get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials="tok")))


def test_valid_token_of_deleted_login_is_rejected_on_every_endpoint(monkeypatch):
    assert _user(monkeypatch, Http(404)) is None


def test_existing_login_passes_and_is_cached(monkeypatch):
    h = Http(200)
    assert _user(monkeypatch, h)["id"] == "u1"
    assert _user(monkeypatch, h)["id"] == "u1" and h.calls == 1


def test_supabase_outage_does_not_lock_everyone_out_but_blocks_provisioning(monkeypatch):
    h = Http(exc=RuntimeError("down"))
    assert _user(monkeypatch, h)["id"] == "u1"
    assert common._auth_user_exists("u1") is False


def test_deleted_state_is_sticky(monkeypatch):
    h = Http(404)
    assert _user(monkeypatch, h) is None
    h.code = 200
    assert _user(monkeypatch, h) is None and h.calls == 1


def test_no_provisioning_for_deleted_login(monkeypatch):
    called = []
    class S:
        client = _storage(Http(404)).client
        def get_user_organizations(self, uid): return []
        def is_client_account(self, uid): return False
        def __getattr__(self, n): return lambda *a, **k: called.append(n)
    monkeypatch.setattr(common, "storage", S())
    assert common._resolve_user_organization_id({"id": "u1", "email": "a@b.c", "user_metadata": {}}) is None
    assert called == []


DELETING = {"app_metadata": {"account_deletion_started": True}}


def test_login_with_deletion_started_never_provisions_but_can_still_authenticate_to_retry(monkeypatch):
    called = []
    class S:
        client = _storage(Http(200, body=DELETING)).client
        def get_user_organizations(self, uid): return []
        def is_client_account(self, uid): return False
        def __getattr__(self, n): return lambda *a, **k: called.append(n)
    monkeypatch.setattr(common, "storage", S())
    assert common._resolve_user_organization_id({"id": "u1", "email": "a@b.c", "user_metadata": {}}) is None
    assert called == []
    assert _user(monkeypatch, Http(200, body=DELETING))["id"] == "u1"  # retry of DELETE /api/account stays reachable


def test_provisioning_check_bypasses_a_stale_exists_cache(monkeypatch):
    h = Http(200)
    assert _user(monkeypatch, h)["id"] == "u1" and common._USER_STATE_CACHE["u1"][0] == "exists"
    h.body = DELETING                       # another worker started the deletion within the cache TTL
    assert common._auth_user_exists("u1") is False and h.calls == 2


def test_unreadable_admin_answer_fails_closed_for_provisioning(monkeypatch):
    monkeypatch.setattr(common, "storage", _storage(Http(200, bad=True)))
    assert common._auth_user_exists("u1") is False
