import asyncio
import pytest
from fastapi import HTTPException

import routers.ads_internal as ai


class Req:
    def __init__(self, token): self.headers = {"x-propai-internal-token": token} if token is not None else {}


class FakeStorage:
    def get_my_deals(self, limit, tenant_id, team_member_id, user_id):
        assert tenant_id == "t1" and user_id == "u1"
        return [
            {"id": 5, "source_schema": "s", "message_type": "listing", "summary_title": "2BHK", "bhk": 2, "price": 1.2, "availability_status": "available", "broker_phone": "9999"},
            {"id": 6, "source_schema": "s", "message_type": "listing", "summary_title": "Old", "availability_status": "sold"},
        ]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "svc")
    monkeypatch.delenv("PROPAI_INTERNAL_TOKEN", raising=False)
    monkeypatch.setattr(ai, "storage", FakeStorage())


def run(coro): return asyncio.run(coro)


def test_requires_service_token():
    for tok in (None, "", "wrong"):
        with pytest.raises(HTTPException) as e:
            run(ai.ads_my_listings(Req(tok), {"tenant_id": "t1", "user_id": "u1"}))
        assert e.value.status_code == 401


def test_my_listings_open_only_no_contact():
    out = run(ai.ads_my_listings(Req("svc"), {"tenant_id": "t1", "user_id": "u1"}))
    assert out["count"] == 1 and "9999" not in str(out)


def test_brief_strict_own_listing():
    ok = run(ai.ads_listing_brief(Req("svc"), {"tenant_id": "t1", "user_id": "u1", "source_schema": "s", "source_id": 5}))
    assert ok["title"] == "2BHK" and "9999" not in str(ok)
    with pytest.raises(HTTPException) as e:
        run(ai.ads_listing_brief(Req("svc"), {"tenant_id": "t1", "user_id": "u1", "source_schema": "s", "source_id": 99}))
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        run(ai.ads_listing_brief(Req("svc"), {"tenant_id": "t1", "user_id": "u1", "source_schema": "s", "source_id": 6}))
    assert e.value.status_code == 409


def test_meta_read_not_connected_and_read_only(monkeypatch):
    monkeypatch.setattr(ai.meta_mcp_oauth, "access_token", lambda t: "")
    out = run(ai.ads_meta_read(Req("svc"), {"tenant_id": "t1", "user_id": "u1"}))
    assert out["connected"] is False
    monkeypatch.setattr(ai.meta_mcp_oauth, "access_token", lambda t: "tok")
    monkeypatch.setattr(ai.meta_mcp_oauth, "has_connection", lambda t: True)
    async def tools(tok): return [{"name": "get_campaigns", "description": "read"}]
    called = []
    async def call(name, args, tok): called.append(name); return {"content": "ok"}
    monkeypatch.setattr(ai.meta_mcp, "list_read_tools", tools)
    monkeypatch.setattr(ai.meta_mcp, "call_tool", call)
    assert run(ai.ads_meta_read(Req("svc"), {"tenant_id": "t1", "user_id": "u1"}))["tools"][0]["name"] == "get_campaigns"
    with pytest.raises(HTTPException):
        run(ai.ads_meta_read(Req("svc"), {"tenant_id": "t1", "user_id": "u1", "tool": "create_campaign"}))
    assert not called
    assert run(ai.ads_meta_read(Req("svc"), {"tenant_id": "t1", "user_id": "u1", "tool": "get_campaigns"}))["result"] == {"content": "ok"}
