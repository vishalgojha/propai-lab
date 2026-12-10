"""Typed error contract and resumable paging on the external agent API.

These tests pin the behaviour a connected assistant depends on:
- every failure on /api/external/v1 carries code, retryable, next_step and
  request_id beside the unchanged detail key, and no internal text;
- a search timeout is distinguishable from an empty result;
- paging is stable and resumable through next_cursor.
"""
import asyncio
import base64
import json

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from routers import external_agent as ea
from services import api_errors
from storage.base import StorageError


KEY = {"tenant_id": "11111111-1111-1111-1111-111111111111", "scopes": ["raw_messages:read"], "id": "key-1"}


def _client():
    app = FastAPI()
    api_errors.install(app)

    @app.get("/api/external/v1/boom")
    async def boom():
        raise api_errors.ApiError(
            503, "search_timeout", "too slow",
            retryable=True, next_step="narrow the window",
            extra={"suggested_window_days": 7},
        )

    @app.get("/api/external/v1/plain")
    async def plain():
        raise HTTPException(403, "Token does not have raw_messages:read scope")

    @app.get("/api/external/v1/crash")
    async def crash():
        raise RuntimeError("postgres://user:secret@host/db exploded")

    @app.get("/api/external/v1/needs-param")
    async def needs_param(limit: int = 0):
        return {"limit": limit}

    @app.get("/internal/crash")
    async def internal_crash():
        raise RuntimeError("legacy body kept")

    @app.exception_handler(Exception)
    async def _global(request, exc):
        if api_errors.is_external(request.url.path):
            return api_errors.external_internal_error_response(exc)
        from starlette.responses import JSONResponse
        return JSONResponse(status_code=500, content={"error": str(exc)[:200], "line": ""})

    return TestClient(app, raise_server_exceptions=False)


def test_typed_error_carries_code_retry_flag_next_step_and_request_id():
    response = _client().get("/api/external/v1/boom")
    body = response.json()
    assert response.status_code == 503
    assert body["detail"] == "too slow"
    assert body["code"] == "search_timeout"
    assert body["retryable"] is True
    assert body["next_step"] == "narrow the window"
    assert body["suggested_window_days"] == 7
    assert response.headers["x-propai-error-code"] == "search_timeout"
    assert body["request_id"] == response.headers["x-request-id"]


def test_plain_http_exception_gains_a_code_without_losing_detail():
    response = _client().get("/api/external/v1/plain")
    body = response.json()
    assert response.status_code == 403
    assert body["detail"] == "Token does not have raw_messages:read scope"
    assert body["code"] == "missing_scope"
    assert body["retryable"] is False
    assert body["next_step"]


def test_unhandled_error_never_leaks_internal_text_on_external_paths():
    response = _client().get("/api/external/v1/crash")
    text = response.text
    assert response.status_code == 500
    assert "postgres://" not in text
    assert "exploded" not in text
    body = response.json()
    assert body["code"] == "internal_error"
    assert body["retryable"] is True
    assert body["request_id"]


def test_internal_paths_keep_their_existing_error_body():
    response = _client().get("/internal/crash")
    assert response.status_code == 500
    assert response.json()["error"].startswith("legacy body kept")


def test_validation_error_keeps_detail_and_adds_code():
    response = _client().get("/api/external/v1/needs-param?limit=abc")
    body = response.json()
    assert response.status_code == 422
    assert isinstance(body["detail"], list)
    assert body["code"] == "invalid_request"
    assert body["retryable"] is False


def test_error_catalogue_is_served_and_covers_the_documented_codes():
    catalogue = {item["code"]: item for item in ea.ERROR_CATALOGUE}
    for code in {
        "invalid_token", "token_expired", "missing_scope", "rate_limited",
        "search_timeout", "upstream_unavailable", "search_failed",
        "search_window_too_wide", "cursor_invalid", "market_not_enabled",
        "internal_error",
    }:
        assert code in catalogue
        assert catalogue[code]["next_step"]
        assert isinstance(catalogue[code]["retryable"], bool)


def test_errors_endpoint_publishes_the_envelope_and_codes():
    payload = asyncio.run(ea.external_agent_errors())
    assert payload["contract"] == "propai.external-agent"
    assert "retry_after_seconds" in payload["envelope"]
    assert any(item["code"] == "search_timeout" for item in payload["codes"])


def test_cursor_round_trips_a_timestamp_and_id():
    token = ea._encode_message_cursor({"timestamp": "2026-12-10T05:04:59+00:00", "id": 2842546})
    at, row_id = ea._decode_message_cursor(token)
    assert row_id == 2842546
    assert at.startswith("2026-12-10T05:04:59")


def test_malformed_cursor_is_a_typed_400():
    with pytest.raises(api_errors.ApiError) as excinfo:
        ea._decode_message_cursor("not-a-cursor")
    assert excinfo.value.status_code == 400
    assert excinfo.value.code == "cursor_invalid"
    assert excinfo.value.next_step


def test_search_timeout_is_reported_as_retryable_with_a_smaller_window():
    error = ea._search_failure(StorageError("db", code="statement_timeout"), 30)
    assert error.status_code == 503
    assert error.code == "search_timeout"
    assert error.retryable is True
    assert error.extra["suggested_window_days"] == ea.RAW_MESSAGE_SAFE_WINDOW_DAYS
    assert "not an empty result" in error.next_step


def test_outage_is_distinguishable_from_a_timeout():
    error = ea._search_failure(StorageError("db", code="upstream_unavailable"), 30)
    assert error.code == "upstream_unavailable"
    assert error.retryable is True
    assert error.code != "search_timeout"


def _patch_search(monkeypatch, rows, captured=None):
    class Client:
        def rpc(self, name, params):
            if captured is not None:
                captured.update(params)
            return rows

    class Storage:
        client = Client()

    monkeypatch.setattr(ea, "storage", Storage())
    monkeypatch.setattr(ea, "_record_assistant_trial_start", lambda tenant: None)
    monkeypatch.setattr(ea, "_capture_status_field", lambda tenant: None)
    import usage_events
    monkeypatch.setattr(usage_events, "record_search_usage", lambda **kwargs: None)


def test_search_returns_a_cursor_and_keeps_offset_paging(monkeypatch):
    rows = [
        {"id": 30, "timestamp": "2026-12-10T05:00:00+00:00", "message": "a"},
        {"id": 29, "timestamp": "2026-12-10T05:00:00+00:00", "message": "b"},
        {"id": 28, "timestamp": "2026-12-09T05:00:00+00:00", "message": "c"},
    ]
    captured = {}
    _patch_search(monkeypatch, rows, captured)

    result = asyncio.run(ea.external_raw_message_search(
        q="Gokul", scope="groups", since="2026-12-01", until="2026-12-10", limit=2, offset=0, cursor="", key=KEY,
    ))

    assert result["count"] == 2
    assert result["next_offset"] == 2
    assert result["has_more"] is True
    assert result["next_cursor"]
    assert result["window"]["days"] >= 1
    # The keyset pair is passed through; no cursor means no keyset filter.
    assert captured["p_after_at"] is None
    assert captured["p_after_id"] is None
    assert captured["p_limit"] == 3
    at, row_id = ea._decode_message_cursor(result["next_cursor"])
    assert row_id == 29


def test_cursor_paging_sends_the_keyset_and_ignores_offset(monkeypatch):
    captured = {}
    _patch_search(monkeypatch, [{"id": 10, "timestamp": "2026-12-08T05:00:00+00:00", "message": "x"}], captured)
    token = ea._encode_message_cursor({"timestamp": "2026-12-08T06:00:00+00:00", "id": 11})

    result = asyncio.run(ea.external_raw_message_search(
        q="rent", scope="groups", since="2026-12-01", until="2026-12-10", limit=25, offset=0, cursor=token, key=KEY,
    ))

    assert captured["p_after_id"] == 11
    assert captured["p_after_at"].startswith("2026-12-08T06:00:00")
    assert result["has_more"] is False
    assert result["next_cursor"] is None


def test_cursor_with_offset_is_rejected(monkeypatch):
    _patch_search(monkeypatch, [])
    token = ea._encode_message_cursor({"timestamp": "2026-12-08T06:00:00+00:00", "id": 11})
    with pytest.raises(api_errors.ApiError) as excinfo:
        asyncio.run(ea.external_raw_message_search(
            q="rent", scope="groups", since="2026-12-01", until="2026-12-10", limit=25, offset=25, cursor=token, key=KEY,
        ))
    assert excinfo.value.code == "cursor_conflict"


def test_window_wider_than_ninety_days_is_a_typed_422():
    with pytest.raises(api_errors.ApiError) as excinfo:
        ea._raw_message_window("2026-01-01", "2026-12-10")
    assert excinfo.value.code == "search_window_too_wide"
    assert excinfo.value.extra["max_window_days"] == ea.RAW_MESSAGE_MAX_WINDOW_DAYS


def test_capabilities_publish_the_limits_a_client_needs():
    result = asyncio.run(ea.external_agent_capabilities(key={"tenant_id": "t", "scopes": ["raw_messages:read"]}))
    limits = result["limits"]
    assert limits["raw_message_max_window_days"] == 90
    assert limits["raw_message_safe_window_days"] == 7
    assert limits["requests_per_minute_per_process"]["search_and_market"] >= 1
    assert result["errors_url"].endswith("/api/external/v1/errors")


def test_max_page_size_still_probes_for_one_more_row(monkeypatch):
    """A full page must not report has_more=false.

    The route asks for limit+1 rows to learn whether another page exists, and
    the database function must allow that one extra row: clamped to 100, a
    caller asking for the documented maximum always got exactly 100 back with
    has_more=false, even with 84,719 rows in the window (found live on
    2026-12-10). That is the "sweep looks complete" failure this work removes.
    """
    captured = {}
    rows = [{"id": i, "timestamp": "2026-12-10T05:00:00+00:00", "message": "m"} for i in range(101, 0, -1)]
    _patch_search(monkeypatch, rows, captured)

    result = asyncio.run(ea.external_raw_message_search(
        q="", scope="groups", since="2026-12-01", until="2026-12-10", limit=100, offset=0, cursor="", key=KEY,
    ))

    assert captured["p_limit"] == 101
    assert result["count"] == 100
    assert result["has_more"] is True
    assert result["next_cursor"]


def test_query_is_split_into_terms_that_must_all_appear():
    assert ea._message_query_terms("unfurnished bandra") == ["unfurnished", "bandra"]
    assert ea._message_query_terms("2 bhk bandra west") == ["2", "bhk", "bandra", "west"]
    assert ea._message_query_terms("") == []
    assert ea._message_query_terms("   ") == []


def test_quoted_phrase_stays_one_adjacent_term():
    assert ea._message_query_terms('"gokul residency" bandra') == ["gokul residency", "bandra"]
    assert ea._message_query_terms('"Gokul Residency"') == ["Gokul Residency"]


def test_query_terms_are_deduplicated_capped_and_drop_punctuation():
    assert ea._message_query_terms("bandra Bandra BANDRA") == ["bandra"]
    assert ea._message_query_terms("2 bhk - west") == ["2", "bhk", "west"]
    many = " ".join(f"w{i}" for i in range(20))
    assert len(ea._message_query_terms(many)) == ea.RAW_MESSAGE_MAX_TERMS


def test_search_sends_the_terms_and_echoes_how_the_query_was_read(monkeypatch):
    captured = {}
    _patch_search(monkeypatch, [{"id": 1, "timestamp": "2026-12-09T05:00:00+00:00", "message": "x"}], captured)

    result = asyncio.run(ea.external_raw_message_search(
        q="2 bhk bandra west", scope="groups", since="2026-12-01", until="2026-12-10",
        limit=25, offset=0, cursor="", key=KEY,
    ))

    assert captured["p_terms"] == ["2", "bhk", "bandra", "west"]
    assert result["query"]["terms"] == ["2", "bhk", "bandra", "west"]
    assert result["query"]["mode"] == "all_terms"


def test_single_word_query_keeps_one_term_and_reports_term_mode(monkeypatch):
    captured = {}
    _patch_search(monkeypatch, [], captured)
    result = asyncio.run(ea.external_raw_message_search(
        q="unfurnished", scope="groups", since="2026-12-01", until="2026-12-10",
        limit=25, offset=0, cursor="", key=KEY,
    ))
    assert captured["p_terms"] == ["unfurnished"]
    assert result["query"]["mode"] == "term"
