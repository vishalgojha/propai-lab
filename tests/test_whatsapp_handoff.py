"""One-tap WhatsApp handoff: original post, then reply, prefilled. Nothing is sent."""
import asyncio
import urllib.parse

import pytest
from fastapi import HTTPException

import routers.external_agent as ea
from routers.external_agent import WhatsAppHandoffRequest, build_whatsapp_handoff

ROW = {"id": 7, "sender_phone": "+91 93261 88289", "message": "Need ground floor, 800 sq ft, budget 15L, gas required"}


def _body(link):
    return urllib.parse.unquote(link.split("?text=", 1)[1])


def test_link_has_original_then_reply_and_is_not_sent():
    out = build_whatsapp_handoff(ROW, "Still available at 700/sq ft")
    assert out["whatsapp_link"].startswith("https://wa.me/919326188289?text=")
    body = _body(out["whatsapp_link"])
    assert body == out["prefilled_text"]
    assert body.index("Need ground floor") < body.index("Still available")
    assert out["sent"] is False and out["original_truncated"] is False and out["to"] == "+919326188289"


def test_original_words_are_not_altered_and_long_original_is_truncated_visibly():
    long_row = {**ROW, "message": "x" * 5000}
    out = build_whatsapp_handoff(long_row, "ok")
    assert out["original_truncated"] is True
    assert len(out["prefilled_text"]) <= 1800
    assert out["prefilled_text"].rstrip().endswith("ok")


def test_no_phone_no_link():
    for phone in (None, "", "12345", "abc@lid"):
        with pytest.raises(HTTPException) as exc:
            build_whatsapp_handoff({**ROW, "sender_phone": phone}, "hi")
        assert exc.value.status_code == 422


def test_country_code_number_is_kept():
    out = build_whatsapp_handoff({**ROW, "sender_phone": "+971501234567"}, "hi")
    assert out["whatsapp_link"].startswith("https://wa.me/971501234567?text=")


class _Q:
    def __init__(self, rows):
        self.rows, self.f = rows, []

    def select(self, *_):
        return self

    def eq(self, k, v):
        self.f.append((k, v))
        return self

    def limit(self, *_):
        return self

    def execute(self):
        data = [r for r in self.rows if all(str(r.get(k)) == str(v) for k, v in self.f)]
        return type("R", (), {"data": data})()


class _Storage:
    def __init__(self, rows):
        self.client = type("C", (), {"table": lambda s, name: _Q(rows)})()


def _call(monkeypatch, rows, key, raw_id=7):
    monkeypatch.setattr(ea, "storage", _Storage(rows))
    monkeypatch.setattr(ea, "_require_scope", lambda k, s: None)
    return asyncio.run(ea.external_raw_message_whatsapp_link(raw_id, WhatsAppHandoffRequest(reply="hello"), key))


def test_route_is_tenant_scoped_and_group_only(monkeypatch):
    rows = [{**ROW, "tenant_id": "t1", "is_group": True}, {**ROW, "id": 8, "tenant_id": "t1", "is_group": False}]
    out = _call(monkeypatch, rows, {"tenant_id": "t1"})
    assert out["raw_message_id"] == 7 and out["sent"] is False
    with pytest.raises(HTTPException) as exc:
        _call(monkeypatch, rows, {"tenant_id": "t2"})
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        _call(monkeypatch, rows, {"tenant_id": "t1"}, raw_id=8)
    assert exc.value.status_code == 404
