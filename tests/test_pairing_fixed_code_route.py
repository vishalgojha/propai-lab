import asyncio
import importlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import pairing_fixed_code as pfc
import pairing_ownership_proof as pop

ws = importlib.import_module("routers.whatsapp_sync")


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(pfc, "controls", pfc.FixedCodeControls())
    monkeypatch.setattr(pop, "proofs", pop.OwnershipProofs())
    monkeypatch.setenv("PROPAI_FIXED_PAIRING_CODE_API", "1")
    monkeypatch.setenv("WABA_PHONE_NUMBER", "+1 555 000 1111")
    yield


def run(coro):
    return asyncio.run(coro)


def set_cards(monkeypatch, rows):
    monkeypatch.setattr(ws, "storage", SimpleNamespace(list_all_whatsapp_connections=lambda: rows))


def prove(phone="919000000000", card=7):
    token = pop.proofs.issue(card_id=card, org_id="o1", user_id="u1", phone=phone)
    assert pop.proofs.observe_inbound(sender=phone, text=token)


def authorize(**kw):
    a = dict(user={"id": "u1"}, org_id="o1", phone_id=7, broker_id="b1", normalized_phone="919000000000")
    a.update(kw)
    return run(ws._authorize_fixed_pairing_code(**a))


def test_proof_then_allowed(monkeypatch):
    set_cards(monkeypatch, [])
    prove()
    assert authorize() is True


def test_no_proof_refused_and_pending_released(monkeypatch):
    set_cards(monkeypatch, [])
    with pytest.raises(HTTPException) as e:
        authorize()
    assert e.value.status_code == 403
    prove()
    assert authorize(user={"id": "u2"}, broker_id="b2", org_id="o2", phone_id=7) is True


def test_other_org_holder_refused(monkeypatch):
    set_cards(monkeypatch, [{"organization_id": "o9", "phone_number": "+91 9000000000"}])
    prove()
    with pytest.raises(HTTPException) as e:
        authorize()
    assert e.value.status_code == 409


def test_same_org_card_does_not_block(monkeypatch):
    set_cards(monkeypatch, [{"organization_id": "o1", "phone_number": "919000000000"}])
    prove()
    assert authorize() is True


def test_lookup_error_fails_closed_not_random(monkeypatch):
    def boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(ws, "storage", SimpleNamespace(list_all_whatsapp_connections=boom))
    prove()
    with pytest.raises(HTTPException) as e:
        authorize()
    assert e.value.status_code == 503


def test_webhook_hook_records_only_matching_token(monkeypatch):
    token = pop.proofs.issue(card_id=7, org_id="o1", user_id="u1", phone="919000000000")
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"type": "text", "from": "918779250260", "text": {"body": token}},
        {"type": "image", "from": "919000000000", "text": {"body": token}},
    ]}}]}]}
    ws._observe_ownership_proofs(payload)
    assert pop.proofs.consume(card_id=7, phone="919000000000") is False
    payload["entry"][0]["changes"][0]["value"]["messages"] = [{"type": "text", "from": "919000000000", "text": {"body": f"x {token}"}}]
    ws._observe_ownership_proofs(payload)
    assert pop.proofs.consume(card_id=7, phone="919000000000") is True


def test_webhook_hook_off_by_default(monkeypatch):
    monkeypatch.delenv("PROPAI_FIXED_PAIRING_CODE_API")
    token = pop.proofs.issue(card_id=7, org_id="o1", user_id="u1", phone="919000000000")
    ws._observe_ownership_proofs({"entry": [{"changes": [{"value": {"messages": [
        {"type": "text", "from": "919000000000", "text": {"body": token}}]}}]}]})
    assert pop.proofs.consume(card_id=7, phone="919000000000") is False
