"""Capture-paused status surfacing: endpoint pass-through and fail-closed errors.

GET /api/onboarding/capture-status is the app banner's source of truth for
"capture is paused pending Allow + group selection". It reads the shared
whatsapp_capture_attention database function so the app, the external API and
MCP never disagree about whether a feed is stale. The endpoint itself holds
no logic: these tests pin pass-through, and that lookup failures become a
clean 503 rather than a half-built status.
"""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from routers import whatsapp_group_controls as wgc


class _FakeClient:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def rpc(self, name, params):
        self.calls.append((name, params))
        if self.error is not None:
            raise self.error
        return self.result


def _run(coro):
    return asyncio.run(coro)


def test_capture_status_passes_through_the_shared_read(monkeypatch):
    state = {
        "status": "pending_confirmation",
        "capture_paused": True,
        "connection_id": 7,
        "confirmation_complete": False,
        "capture_consent_active": False,
        "selected_group_count": 0,
        "message": "WhatsApp group capture is paused.",
    }
    client = _FakeClient(result=state)
    monkeypatch.setattr(wgc, "storage", SimpleNamespace(client=client))

    out = _run(wgc.capture_status(user={"id": "u1"}, tenant_id="org-1"))

    assert out == state
    assert client.calls == [("whatsapp_capture_attention", {"p_tenant": "org-1"})]


def test_capture_status_503_on_lookup_failure(monkeypatch):
    monkeypatch.setattr(wgc, "storage", SimpleNamespace(client=_FakeClient(error=RuntimeError("db down"))))
    with pytest.raises(HTTPException) as exc:
        _run(wgc.capture_status(user={"id": "u1"}, tenant_id="org-1"))
    assert exc.value.status_code == 503


def test_capture_status_503_on_malformed_result(monkeypatch):
    monkeypatch.setattr(wgc, "storage", SimpleNamespace(client=_FakeClient(result=["not-a-dict"])))
    with pytest.raises(HTTPException) as exc:
        _run(wgc.capture_status(user={"id": "u1"}, tenant_id="org-1"))
    assert exc.value.status_code == 503
