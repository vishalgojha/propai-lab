"""Listings search must tell a timeout, an outage and a bad request apart.

Before this, every failure on GET /listings/search arrived as the same 503
"Listing search is temporarily unavailable", so a connected assistant could not
tell "ask for less" from "wait" and treated both as an empty result. These tests
pin the classification and the additive paging signal.
"""
import asyncio
import json

import pytest
from starlette.requests import Request

from routers import external_agent
from services import api_errors
from storage.base import (
    QUERY_TIMEOUT,
    STATEMENT_TIMEOUT,
    UPSTREAM_UNAVAILABLE,
    StorageError,
)

KEY = {"tenant_id": "tenant-1", "scopes": ["inventory:read", "requirements:read"]}


def _request(path="/api/external/v1/listings/search"):
    return Request({"type": "http", "method": "GET", "path": path, "headers": []})


def _patch(monkeypatch, *, rows=None, exc=None):
    async def fake_tenant_parsed(**_kwargs):
        if exc is not None:
            raise exc
        return rows or []

    monkeypatch.setattr(external_agent, "_tenant_parsed", fake_tenant_parsed)
    monkeypatch.setattr(external_agent, "_record_assistant_trial_start", lambda *_a, **_k: None)
    monkeypatch.setattr(external_agent, "_capture_status_field", lambda *_a, **_k: None)


def _search(**kwargs):
    params = {"q": "", "locality": "", "bhk": "", "transaction_type": "", "budget_max": None,
              "limit": 20, "offset": 0, "key": KEY, "x_propai_initiator": None}
    params.update(kwargs)
    return asyncio.run(external_agent.external_listing_search(**params))


def test_statement_timeout_is_search_timeout_with_a_narrower_request(monkeypatch):
    _patch(monkeypatch, exc=StorageError("Database query failed", code=STATEMENT_TIMEOUT, upstream_status=500))
    with pytest.raises(api_errors.ApiError) as caught:
        _search()
    error = caught.value
    assert error.status_code == 503
    assert error.code == "search_timeout"
    assert error.retryable is True
    # The listing endpoint has no date window, so the advice must not be
    # "shorten the window"; it has to be narrower filters or a smaller page.
    assert "narrower" in error.next_step.lower()
    assert "window" not in error.next_step.lower().replace("no date window", "")
    assert "never report it as no inventory" in error.next_step.lower()


def test_client_side_timeout_is_also_search_timeout(monkeypatch):
    _patch(monkeypatch, exc=StorageError("Database query timed out", code=QUERY_TIMEOUT))
    with pytest.raises(api_errors.ApiError) as caught:
        _search()
    assert caught.value.code == "search_timeout"


def test_unavailable_store_is_retryable_upstream_not_a_timeout(monkeypatch):
    _patch(monkeypatch, exc=StorageError("Database query failed", code=UPSTREAM_UNAVAILABLE, upstream_status=503))
    with pytest.raises(api_errors.ApiError) as caught:
        _search()
    error = caught.value
    assert error.code == "upstream_unavailable"
    assert error.retryable is True
    assert "timeout" not in error.message.lower()


def test_unclassified_failure_never_reads_as_an_empty_result(monkeypatch):
    _patch(monkeypatch, exc=RuntimeError("boom"))
    with pytest.raises(api_errors.ApiError) as caught:
        _search()
    error = caught.value
    assert error.code == "search_failed"
    assert "not an empty result" in error.message.lower()


def test_error_body_carries_the_code_and_no_upstream_text(monkeypatch):
    _patch(monkeypatch, exc=StorageError("Database query failed", code=STATEMENT_TIMEOUT))
    with pytest.raises(api_errors.ApiError) as caught:
        _search()
    api_errors.set_request_id("req_test_listing_timeout")
    response = asyncio.run(api_errors.external_http_exception_handler(_request(), caught.value))
    body = json.loads(response.body.decode("utf-8"))
    assert response.status_code == 503
    assert body["code"] == "search_timeout"
    assert body["retryable"] is True
    assert body["next_step"]
    assert body["request_id"] == response.headers["x-request-id"]
    # detail stays the plain sentence it always was, and nothing internal leaks.
    assert isinstance(body["detail"], str)
    assert "rest/v1" not in response.body.decode("utf-8").lower()
    assert "database query failed" not in response.body.decode("utf-8").lower()


def test_listing_page_says_whether_another_page_exists(monkeypatch):
    _patch(monkeypatch, rows=[{"id": index} for index in range(4)])
    body = _search(limit=3)
    assert body["count"] == 3
    assert body["has_more"] is True
    assert body["next_offset"] == 3
    assert body["offset"] == 0
    # The keys the endpoint already published are untouched.
    assert {"results", "count", "offset", "search_scope", "capture_status"} <= set(body)


def test_last_listing_page_is_marked_as_the_end(monkeypatch):
    _patch(monkeypatch, rows=[{"id": index} for index in range(3)])
    body = _search(limit=3)
    assert body["count"] == 3
    assert body["has_more"] is False
    assert body["next_offset"] is None


def test_listing_paging_note_points_at_next_offset(monkeypatch):
    _patch(monkeypatch, rows=[{"id": 1}])
    body = _search(limit=1)
    assert body["search_scope"]["exhaustive"] is False
    assert "next_offset" in body["search_scope"]["note"]


def test_requirements_paging_signal(monkeypatch):
    _patch(monkeypatch, rows=[{"id": index} for index in range(3)])
    body = asyncio.run(external_agent.external_requirements(limit=2, offset=0, key=KEY))
    assert body["count"] == 2
    assert body["has_more"] is True
    assert body["next_offset"] == 2
    assert {"results", "count", "offset"} <= set(body)


def test_capabilities_publish_the_listing_limits(monkeypatch):
    body = asyncio.run(external_agent.external_agent_capabilities(key=KEY))
    limits = body["limits"]
    assert limits["listing_search_max_page_size"] == 50
    assert limits["listing_search_exhaustive"] is False
    assert "next_offset" in limits["listing_search_paging"]
    assert "time limit" in limits["listing_search_timeout"].lower()
