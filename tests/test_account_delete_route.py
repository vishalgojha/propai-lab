import time
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.auth_org as ao
import account_deletion as ad
from routers.common import require_user


def _client(monkeypatch, claims, runner=None):
    app = FastAPI()
    app.include_router(ao.router)
    app.dependency_overrides[require_user] = lambda: {"id": "u1", "email": "x@y.z"}
    import routers.common as common
    monkeypatch.setattr(common, "verify_supabase_token", lambda t: claims)
    monkeypatch.setattr(ao, "_build_account_deletion_deps", lambda uid: ("deps", uid))
    calls = []
    monkeypatch.setattr(ad, "run_account_deletion", lambda d, c: calls.append((d, c)) or {"account_deleted": True})
    return TestClient(app), calls


def fresh(sub="u1", age=10):
    return {"sub": sub, "amr": [{"method": "password", "timestamp": time.time() - age}]}


def test_requires_typed_delete(monkeypatch):
    c, calls = _client(monkeypatch, fresh())
    r = c.request("DELETE", "/api/account", json={"confirm": "delete"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 400 and not calls


def test_stale_signin_rejected_before_any_work(monkeypatch):
    c, calls = _client(monkeypatch, fresh(age=3600))
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "reauth_required" and not calls


def test_missing_amr_fails_closed(monkeypatch):
    c, calls = _client(monkeypatch, {"sub": "u1"})
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 403 and not calls


def test_token_subject_must_match_user(monkeypatch):
    c, calls = _client(monkeypatch, fresh(sub="someone-else"))
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 401 and not calls


def test_fresh_and_typed_runs_only_for_caller(monkeypatch):
    c, calls = _client(monkeypatch, fresh())
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE", "user_id": "victim"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 200 and calls == [(("deps", "u1"), "DELETE")]


def test_deletion_error_maps_status(monkeypatch):
    c, calls = _client(monkeypatch, fresh())
    def boom(d, conf): raise ad.DeletionError(409, "transfer_required", "Transfer first", {"x": 1})
    monkeypatch.setattr(ad, "run_account_deletion", boom)
    r = c.request("DELETE", "/api/account", json={"confirm": "DELETE"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "transfer_required"


def test_no_auth_returns_401():
    app = FastAPI(); app.include_router(ao.router)
    assert TestClient(app).request("DELETE", "/api/account", json={"confirm": "DELETE"}).status_code == 401
