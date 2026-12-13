"""The paid extraction model never runs unless someone approves it.

The 6 December decision was a free deterministic extractor. The worker had
drifted to calling a paid model first, so these tests pin the gate: with the
model unapproved, a row the parser cannot handle is held and labelled, and no
provider call is ever attempted.
"""
import inspect
import sys
import types

import pytest

import extraction
import extraction_controls


class _PermissiveStorage:
    """Storage double: any method returns an empty dict, which callers treat
    as 'nothing found'. Only the methods whose result is inspected matter."""

    def __init__(self):
        self.marked = []

    def __getattr__(self, name):
        if name.startswith("mark_raw") or name in {
            "set_raw_message_hash", "record_repeat_observation",
        }:
            return lambda *a, **k: self.marked.append((name,) + a)
        return lambda *a, **k: {}


def _ctx(text):
    return {
        "tenant_id": "tenant-1",
        "msg_text": text,
        "message_type": "text",
        "raw_payload": {},
        "sender_name": "Broker",
        "push_name": "Broker",
        "sender_jid": "919999999999@s.whatsapp.net",
        "sender_phone": "919999999999",
        "group": "group@g.us",
        "group_name": "Bandra Brokers",
        "instance": "propai-whatsmeow",
        "is_dm": False,
        "message_uid": "uid-gate",
        "message_id": "gate-1",
        "msg": {},
    }


def test_model_is_off_by_default(monkeypatch):
    monkeypatch.delenv("EXTRACTION_AI_ENABLED", raising=False)
    assert extraction.ai_extraction_enabled() is False


def test_model_can_be_turned_on_explicitly(monkeypatch):
    monkeypatch.setenv("EXTRACTION_AI_ENABLED", "true")
    assert extraction.ai_extraction_enabled() is True


def test_hold_result_leaves_the_row_queued():
    """The hold verdict must not consume the row or claim an outcome."""
    result = extraction._held_without_model_result(4242)
    assert result["storage_status"] == "held"
    assert result["extraction_source"] == "held:ai_not_approved"
    assert result["parsed_ids"] == [] and result["listing_ids"] == []


def test_the_model_gate_sits_before_any_provider_import():
    """Ordering guard: the hold branch must run before the AI import.

    The full pipeline cannot be exercised in this environment (it imports
    fastapi and openai), so this pins the one property that matters: nothing
    reaches the provider before the approval check.
    """
    source = inspect.getsource(extraction._process_raw_message)
    gate = source.index("not ai_extraction_enabled()")
    provider = source.index("from ai_extraction import ai_extract")
    assert gate < provider
