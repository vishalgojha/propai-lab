import asyncio
import importlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import pairing_fixed_code as pfc

ws = importlib.import_module("routers.whatsapp_sync")


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(pfc, "controls", pfc.FixedCodeControls())
    monkeypatch.setenv("PROPAI_FIXED_PAIRING_CODE_API", "1")
    yield


def run(coro):
    return asyncio.run(coro)


def set_cards(monkeypatch, rows):
    monkeypatch.setattr(ws, "storage", SimpleNamespace(list_all_whatsapp_connections=lambda: rows))


def authorize(**kw):
    a = dict(user={"id": "u1"}, org_id="o1", phone_id=7, broker_id="b1", normalized_phone="919000000000")
    a.update(kw)
    return run(ws._authorize_fixed_pairing_code(**a))


def test_allowed_without_proof_step(monkeypatch):
    set_cards(monkeypatch, [])
    assert authorize() is True


def test_other_org_holder_refused(monkeypatch):
    set_cards(monkeypatch, [{"organization_id": "o9", "phone_number": "+91 9000000000"}])
    with pytest.raises(HTTPException) as e:
        authorize()
    assert e.value.status_code == 409


def test_same_org_card_does_not_block(monkeypatch):
    set_cards(monkeypatch, [{"organization_id": "o1", "phone_number": "919000000000"}])
    assert authorize() is True


def test_lookup_error_fails_closed_not_random(monkeypatch):
    def boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(ws, "storage", SimpleNamespace(list_all_whatsapp_connections=boom))
    with pytest.raises(HTTPException) as e:
        authorize()
    assert e.value.status_code == 503
