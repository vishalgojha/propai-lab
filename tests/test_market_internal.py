import asyncio
import pytest
from types import SimpleNamespace
from fastapi import HTTPException
from routers import market_internal as mi, broker_market


class Q:
    def __init__(self, rows): self.rows = rows
    def select(self, *a): return self
    def eq(self, *a): return self
    def limit(self, *a): return self
    @property
    def not_(self): return self
    def is_(self, *a): return self
    def execute(self): return SimpleNamespace(data=self.rows)


def setup(monkeypatch, member=True, revoked=False):
    monkeypatch.setenv("PROPAI_INTERNAL_TOKEN", "tok")
    monkeypatch.setenv("BROKER_PROPERTY_CROSS_SEARCH_ENABLED", "true")
    def table(name):
        if name == "organization_members": return Q([{"user_id": "u"}] if member else [])
        return Q([{"revoked_at": "x"}] if revoked else [])
    monkeypatch.setattr(mi, "storage", SimpleNamespace(client=SimpleNamespace(table=table)))
    seen = {}
    async def fake_search(body, key, initiator):
        seen["key"] = key; seen["body"] = body
        return {"results": []}
    monkeypatch.setattr(broker_market, "search", fake_search)
    return seen


def req(token="tok"):
    return SimpleNamespace(headers={"x-propai-internal-token": token})


def run(body, token="tok"):
    return asyncio.run(mi.pool_search(req(token), body))


def test_all_members_can_search_and_key_is_scoped(monkeypatch):
    seen = setup(monkeypatch)
    run({"tenant_id": "t", "user_id": "u", "criteria": {"locality": "Bandra"}})
    assert seen["key"]["tenant_id"] == "t" and seen["key"]["id"] == "u"


def test_requires_token_membership_and_respects_optout(monkeypatch):
    setup(monkeypatch)
    with pytest.raises(HTTPException) as e: run({"tenant_id": "t", "user_id": "u", "criteria": {"locality": "Bandra"}}, token="bad")
    assert e.value.status_code == 401
    setup(monkeypatch, member=False)
    with pytest.raises(HTTPException) as e: run({"tenant_id": "t", "user_id": "u", "criteria": {"locality": "Bandra"}})
    assert e.value.status_code == 403
    setup(monkeypatch, revoked=True)
    with pytest.raises(HTTPException) as e: run({"tenant_id": "t", "user_id": "u", "criteria": {"locality": "Bandra"}})
    assert e.value.status_code == 403


def test_general_browsing_is_refused(monkeypatch):
    setup(monkeypatch)
    with pytest.raises(HTTPException) as e: run({"tenant_id": "t", "user_id": "u", "criteria": {}})
    assert e.value.status_code == 400
