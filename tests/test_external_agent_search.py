import asyncio

import pytest
from fastapi import FastAPI, HTTPException

from routers import external_agent


class Query:
    def __init__(self):
        self.filters = []

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, field, value):
        self.filters.append((field, value))
        return self

    def ilike(self, *_args):
        return self

    def like(self, *_args):
        return self

    def or_(self, expression):
        self.or_expression = expression
        return self

    def gte(self, *_args):
        return self

    def lte(self, *_args):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, *_args):
        return self

    def offset(self, *_args):
        return self

    def execute(self):
        return type("Result", (), {"data": []})()


class Client:
    def __init__(self):
        self.query = Query()
        self.rpc_calls = []

    def table(self, _table):
        return self.query

    def rpc(self, name, params=None):
        self.rpc_calls.append((name, params or {}))
        return []


def test_dms_search_is_rejected_before_query(monkeypatch):
    client = Client()
    monkeypatch.setattr(external_agent, "storage", type("Storage", (), {"client": client})())
    with pytest.raises(HTTPException, match="private messages are unavailable"):
        asyncio.run(external_agent.external_raw_message_search(
            scope="dms", limit=25, offset=0,
            key={"tenant_id": "tenant-1", "scopes": ["raw_messages:read", "raw_messages:dms"]},
        ))
    assert client.query.filters == []


def test_dms_search_cannot_query_legacy_rows(monkeypatch):
    client = Client()
    monkeypatch.setattr(external_agent, "storage", type("Storage", (), {"client": client})())
    with pytest.raises(HTTPException, match="private messages are unavailable"):
        asyncio.run(external_agent.external_raw_message_search(
            scope="dms", limit=25, offset=0,
            key={
                "tenant_id": "tenant-1",
                "scopes": ["raw_messages:read", "raw_messages:dms"],
                "external_agent_dms_enabled": True,
            },
        ))
    assert client.query.filters == []


def test_group_search_remains_group_only(monkeypatch):
    client = Client()
    monkeypatch.setattr(external_agent, "storage", type("Storage", (), {"client": client})())
    monkeypatch.setattr(external_agent, "_record_assistant_trial_start", lambda _tenant_id: None)
    monkeypatch.setattr("usage_events.record_search_usage", lambda **_kwargs: None)
    asyncio.run(external_agent.external_raw_message_search.__wrapped__(
        scope="groups", limit=25, offset=0,
        key={"tenant_id": "tenant-1", "scopes": ["raw_messages:read"]},
    ))
    # Group-only is enforced inside the SQL function the route calls; the route
    # itself must never fall back to a table read that could carry a DM row.
    search_calls = [params for name, params in client.rpc_calls if name == "external_raw_message_search"]
    assert search_calls, client.rpc_calls
    assert search_calls[0]["p_tenant_id"] == "tenant-1"
    assert client.query.filters == []


def test_dm_identity_search_is_rejected(monkeypatch):
    client = Client()
    monkeypatch.setattr(external_agent, "storage", type("Storage", (), {"client": client})())
    with pytest.raises(HTTPException, match="private messages are unavailable"):
        asyncio.run(external_agent.external_raw_message_search(
            q="Testperson", scope="dms", limit=25, offset=0,
            key={"tenant_id": "tenant-1", "scopes": ["raw_messages:read"]},
        ))


def test_dm_conversation_context_is_rejected(monkeypatch):
    class ConversationQuery(Query):
        calls = 0

        def execute(self):
            self.calls += 1
            if self.calls == 1:
                return type("Result", (), {"data": [{"id": 42, "is_group": False, "message_uid": "tenant:chat-1:message-42"}]})()
            return type("Result", (), {"data": []})()

    query = ConversationQuery()
    client = type("Client", (), {"query": query, "table": lambda self, _: query})()
    monkeypatch.setattr(external_agent, "storage", type("Storage", (), {"client": client})())
    with pytest.raises(HTTPException, match="not supported"):
        asyncio.run(external_agent.external_raw_message_conversation(
            raw_message_id=42,
            key={"tenant_id": "tenant-1", "scopes": ["raw_messages:read"]},
        ))
    assert client.query.filters == []


def test_search_rejects_unknown_scope(monkeypatch):
    app = FastAPI()
    app.include_router(external_agent.router)
    scope_parameter = next(
        parameter
        for parameter in app.openapi()["paths"]["/api/external/v1/messages/search"]["get"]["parameters"]
        if parameter["name"] == "scope"
    )
    assert scope_parameter["schema"]["pattern"] == "^groups$"


def test_raw_message_window_defaults_to_recent_30_days_and_caps_history():
    start, end = external_agent._raw_message_window("", "")
    parsed_start = external_agent.datetime.fromisoformat(start)
    parsed_end = external_agent.datetime.fromisoformat(end)
    assert (parsed_end.date() - parsed_start.date()).days == 30

    with pytest.raises(HTTPException, match="90-day window"):
        external_agent._raw_message_window("2026-01-01T00:00:00Z", "2026-04-02T00:00:00Z")


def test_raw_message_window_rejects_invalid_or_reversed_dates():
    with pytest.raises(HTTPException, match="valid ISO date"):
        external_agent._raw_message_window("not-a-date", "")
    with pytest.raises(HTTPException, match="earlier"):
        external_agent._raw_message_window("2026-11-10T00:00:00Z", "2026-11-09T00:00:00Z")


def test_raw_message_window_accepts_window_days_for_external_clients():
    start, end = external_agent._raw_message_window("", "", window_days=7)
    parsed_start = external_agent.datetime.fromisoformat(start)
    parsed_end = external_agent.datetime.fromisoformat(end)
    assert (parsed_end.date() - parsed_start.date()).days == 7

    with pytest.raises(HTTPException, match="window_days or since/until"):
        external_agent._raw_message_window("2026-12-01T00:00:00Z", "", window_days=7)


def test_public_agent_guide_is_fetchable_without_a_key():
    response = asyncio.run(external_agent.external_agent_docs())
    guide = response.body.decode("utf-8")
    normalized_guide = " ".join(guide.split())
    assert response.media_type == "text/plain"
    assert "GET https://api.propai.live/api/external/v1/docs" in guide
    assert "contract/manifest" in guide
    assert "Private messages are" in normalized_guide
    assert "ppai_" not in guide


def test_standing_search_creation_requires_explicit_confirmation():
    with pytest.raises(HTTPException, match="explicit confirmation"):
        asyncio.run(external_agent.external_create_standing_search(
            external_agent.StandingSearchCreate(
                name="Bandra rentals", query_text="3 BHK rent Bandra", confirmed=False,
            ),
            key={"tenant_id": "tenant-1", "scopes": ["standing_searches:write"]},
        ))


def test_followup_write_is_private_and_never_outbound(monkeypatch):
    class InsertQuery:
        def insert(self, payload):
            self.payload = payload
            return self

        def execute(self):
            return type("Result", (), {"data": [{"id": 8, **self.payload}]})()

    query = InsertQuery()
    monkeypatch.setattr(external_agent, "storage", type("Storage", (), {
        "client": type("Client", (), {"table": lambda self, _: query})(),
    })())
    result = asyncio.run(external_agent.external_create_followup(
        external_agent.FollowupCreate(title="Review match", due_date="2026-11-13"),
        key={"tenant_id": "tenant-1", "scopes": ["followups:write"]},
    ))
    assert query.payload["tenant_id"] == "tenant-1"
    assert query.payload["status"] == "pending"
    assert result["outbound_sent"] is False
