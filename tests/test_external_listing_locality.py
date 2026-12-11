"""A locality word in q must scope the search, not match a passing mention.

"powai office" used to return Bandra West rows because q was matched against
the whole source broadcast. Now an unambiguous locality word in q becomes the
locality filter; an ambiguous or unknown word stays literal text and the
response says which happened.
"""
import asyncio

import pytest

from routers import external_agent

KEY = {"tenant_id": "tenant-1", "scopes": ["inventory:read"]}

REFERENCE = [
    {"id": 5, "sub_locality": "Powai", "parent_locality": "Powai",
     "canonical_locality": "Powai", "alternate_names": [], "confidence": 1},
    {"id": 6, "sub_locality": "Bandra West", "parent_locality": "Bandra",
     "canonical_locality": "Bandra", "alternate_names": ["Bandra"], "confidence": 1},
    {"id": 7, "sub_locality": "Bandra East", "parent_locality": "Bandra",
     "canonical_locality": "Bandra", "alternate_names": ["Bandra"], "confidence": 1},
]


def _patch(monkeypatch, captured, rows=None):
    def fake_fetch_all(*_args, **_kwargs):
        return REFERENCE

    async def fake_tenant_parsed(**kwargs):
        captured.update(kwargs)
        return rows or []

    monkeypatch.setattr(external_agent, "storage", type("Storage", (), {"client": object()})())
    monkeypatch.setattr(external_agent, "_fetch_all", fake_fetch_all)
    monkeypatch.setattr(external_agent, "_tenant_parsed", fake_tenant_parsed)
    monkeypatch.setattr(external_agent, "_record_assistant_trial_start", lambda *_a, **_k: None)
    monkeypatch.setattr(external_agent, "_capture_status_field", lambda *_a, **_k: None)


def _search(**kwargs):
    params = {"q": "", "locality": "", "bhk": "", "transaction_type": "", "budget_max": None,
              "limit": 20, "offset": 0, "key": KEY, "x_propai_initiator": None}
    params.update(kwargs)
    return asyncio.run(external_agent.external_listing_search(**params))


def test_unambiguous_locality_word_scopes_the_search(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured)
    body = _search(q="powai office")
    scope = captured["assistant_search"]["locality_scope"]
    assert scope is not None
    assert "Powai" in scope.labels
    assert captured["search"] == "office"
    assert body["query"]["locality_from"] == "q_word"
    assert body["query"]["locality_word"] == "powai"
    assert body["query"]["text_terms"] == ["office"]
    assert body["query"]["raw"] == "powai office"


def test_multi_word_locality_phrase_is_scoped_whole(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured)
    body = _search(q="bandra west 2bhk")
    scope = captured["assistant_search"]["locality_scope"]
    assert scope is not None
    assert captured["search"] == "2bhk"
    assert body["query"]["locality_word"] == "bandra west"


def test_ambiguous_locality_word_falls_back_to_literal_text(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured)
    body = _search(q="bandra office")
    assert captured["assistant_search"]["locality_scope"] is None
    assert captured["search"] == "bandra office"
    assert body["query"]["locality_from"] == "q_word_ambiguous"
    assert body["query"]["locality_word"] is None
    assert body["query"]["text_terms"] == ["bandra", "office"]
    assert "no locality filter was applied" in body["query"]["note"]


def test_non_locality_query_is_unchanged(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured)
    body = _search(q="office 4000 sqft")
    assert captured["assistant_search"]["locality_scope"] is None
    assert captured["search"] == "office 4000 sqft"
    assert body["query"]["locality_from"] == "none"
    assert body["query"]["text_terms"] == ["office", "4000", "sqft"]


def test_locality_parameter_still_wins_and_keeps_q_literal(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured)
    body = _search(locality="Powai", q="office")
    scope = captured["assistant_search"]["locality_scope"]
    assert scope is not None
    assert captured["search"] == "office"
    assert body["query"]["locality_from"] == "parameter"
    assert body["query"]["locality_word"] is None


def test_existing_envelope_keys_are_kept(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured, rows=[{"id": 1}])
    body = _search(q="powai office")
    assert {"results", "count", "offset", "search_scope", "capture_status"} <= set(body)
    assert {"has_more", "next_offset", "query"} <= set(body)
    assert body["search_scope"]["exhaustive"] is False
