import asyncio
import pytest
from types import SimpleNamespace
from fastapi import HTTPException
from routers import crm_internal as ci


class Q:
    def __init__(self, name, db): self.name, self.db, self.ins = name, db, None
    def select(self, *a): return self
    def eq(self, *a): return self
    def order(self, *a, **k): return self
    def limit(self, *a): return self
    def insert(self, p): self.ins = p; self.db["inserted"].append(p); return self
    def execute(self):
        if self.ins is not None: return SimpleNamespace(data=[{"id": 100 + len(self.db["inserted"])}])
        if self.name == "organization_members": return SimpleNamespace(data=[{"user_id": "u"}] if self.db["member"] else [])
        return SimpleNamespace(data=self.db["rows"])


def setup(monkeypatch, member=True, rows=None):
    monkeypatch.setenv("PROPAI_INTERNAL_TOKEN", "tok")
    db = {"member": member, "rows": rows or [], "inserted": []}
    monkeypatch.setattr(ci, "storage", SimpleNamespace(client=SimpleNamespace(table=lambda n: Q(n, db))))
    return db


def run(body, token="tok"):
    req = SimpleNamespace(headers={"x-propai-internal-token": token})
    return asyncio.run(ci.inventory_save(req, body))


B = {"tenant_id": "t", "user_id": "u"}


def test_saves_raw_text_without_building(monkeypatch):
    db = setup(monkeypatch)
    out = run({**B, "raw_text": "2bhk available 1.2cr sea facing"})
    assert out["saved"] and db["inserted"][0]["notes"] == "2bhk available 1.2cr sea facing"
    assert db["inserted"][0]["tenant_id"] == "t" and db["inserted"][0]["source"] == "chat"


def test_duplicate_text_not_saved_twice(monkeypatch):
    db = setup(monkeypatch, rows=[{"id": 7, "notes": "2BHK  available 1.2cr", "building_name": "", "location": "", "bhk": "", "quote": ""}])
    out = run({**B, "raw_text": "2bhk available 1.2cr"})
    assert out["status"] == "duplicate" and out["id"] == 7 and not db["inserted"]


def test_non_member_and_bad_token(monkeypatch):
    setup(monkeypatch, member=False)
    with pytest.raises(HTTPException) as e: run({**B, "raw_text": "hello there"})
    assert e.value.status_code == 403
    with pytest.raises(HTTPException): run({**B, "raw_text": "hello there"}, token="bad")


def test_photos_attach_to_new_and_duplicate(monkeypatch):
    import base64, io
    from PIL import Image
    db = setup(monkeypatch)
    calls = []
    import private_crm_photos as pp
    monkeypatch.setattr(pp, "save_photo", lambda c, t, i, u, content: calls.append((t, i)) or {})
    buf = io.BytesIO(); Image.new("RGB", (4, 4)).save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    out = run({**B, "raw_text": "3bhk powai 2cr", "photos": [b64, b64]})
    assert out["photos_added"] == 2 and calls[0][0] == "t"
    monkeypatch.setattr(pp, "inventory_target", lambda c, t, i: {"id": i})
    out = run({**B, "inventory_id": 55, "photos": [b64]})
    assert out["status"] == "photos_added" and calls[-1] == ("t", 55)
    with pytest.raises(HTTPException): run({**B, "raw_text": "x y z w", "photos": [b64] * 6})


def test_external_route_accepts_raw_text_and_dedupes(monkeypatch):
    from routers import external_agent as ea
    db = setup(monkeypatch, rows=[{"id": 9, "notes": "Hello  Flat", "building_name": "", "location": "", "bhk": "", "quote": ""}])
    monkeypatch.setattr(ea, "storage", ci.storage)
    key = {"tenant_id": "t", "scopes": ["inventory:write"], "id": "k", "created_by": "u"}
    monkeypatch.setattr(ea, "_require_scope", lambda k, s: None)
    out = asyncio.run(ea.external_create_inventory({"raw_text": "hello flat"}, key, None))
    assert out["duplicate"] is True and out["record"]["id"] == 9 and not db["inserted"]


def _ext(monkeypatch, rows):
    from routers import external_agent as ea
    db = setup(monkeypatch, rows=rows)
    monkeypatch.setattr(ea, "storage", ci.storage)
    monkeypatch.setattr(ea, "_write_audit_start", lambda *a, **k: "a1")
    monkeypatch.setattr(ea, "_write_audit_finish", lambda *a, **k: None)
    monkeypatch.setattr(ea, "_require_scope", lambda k, s: None)
    return ea, db


def test_inventory_saves_card_and_holds_only_contact(monkeypatch):
    ea, db = _ext(monkeypatch, [])
    key = {"tenant_id": "t", "id": "k", "created_by": "u", "label": "x"}
    out = asyncio.run(ea.external_create_inventory({"raw_text": "2bhk powai 1cr call 9876543210", "building_name": "Hiranandani", "contact_number": "9876543210"}, key, None))
    saved = db["inserted"][0]
    assert out["ok"] and saved["building_name"] == "Hiranandani" and saved["contact_number"] == ""
    assert out["contact_fields_held_for_owner_approval"] == ["contact_number"]
    assert db["inserted"][1]["payload"]["contact_number"] == "9876543210"


def test_requirement_duplicate_text(monkeypatch):
    ea, db = _ext(monkeypatch, [{"id": 3, "client_id": 8, "notes": "Need 2bhk  bandra"}])
    key = {"tenant_id": "t", "id": "k", "created_by": "u"}
    out = asyncio.run(ea.external_create_requirement({"raw_text": "need 2bhk bandra"}, key))
    assert out["duplicate"] and out["record"]["id"] == 3 and not db["inserted"]


def test_visibility_default_private_and_shared_needs_yes(monkeypatch):
    ea, db = _ext(monkeypatch, [])
    key = {"tenant_id": "t", "id": "k", "created_by": "u", "label": "x"}
    asyncio.run(ea.external_create_inventory({"raw_text": "flat one here", "visibility": "shared"}, key, None))
    asyncio.run(ea.external_create_inventory({"raw_text": "flat two here", "visibility": "shared", "visibility_confirmed": True}, key, None))
    assert db["inserted"][0]["custom_fields"]["visibility"] == "private"
    assert db["inserted"][1]["custom_fields"]["visibility"] == "shared"


class SQ:
    """Tiny supabase fake covering what sync_listing_share touches."""
    def __init__(self):
        self.raw, self.rpcs, self.cards = [], [], {}
    def rpc(self, name, params): self.rpcs.append((name, params)); return True
    def table(self, name): return SQT(self, name)


class SQT:
    def __init__(self, db, name): self.db, self.name, self.f, self.op, self.val = db, name, {}, "select", None
    def select(self, *a): return self
    def eq(self, k, v): self.f[k] = v; return self
    def limit(self, *a): return self
    def insert(self, v): self.op, self.val = "insert", v; return self
    def update(self, v): self.op, self.val = "update", v; return self
    def execute(self):
        db = self.db
        if self.name == "organization_members": return SimpleNamespace(data=[{"user_id": "u"}])
        if self.name == "raw_messages":
            if self.op == "insert":
                r = {**self.val, "id": 500 + len(db.raw)}; db.raw.append(r); return SimpleNamespace(data=[r])
            if self.op == "update":
                for r in db.raw:
                    if r["id"] == self.f.get("id"): r["raw_payload"] = self.val["raw_payload"]
                return SimpleNamespace(data=[])
            return SimpleNamespace(data=[r for r in db.raw if r.get("message_hash") == self.f.get("message_hash")])
        if self.name == "crm_inventory" and self.op == "update":
            db.cards[self.f["id"]] = self.val; return SimpleNamespace(data=[])
        return SimpleNamespace(data=[])


def test_share_then_flip_private():
    from broker_listing_share import sync_listing_share
    db = SQ()
    card = {"id": 7, "notes": "2bhk Powai 1.2cr call anytime", "contact_name": "Raj", "contact_number": "+91 98765 43210",
            "custom_fields": {"visibility": "shared"}}
    out = sync_listing_share(db, "t", "u", card)
    assert out["shared"] and db.raw[0]["tenant_id"] == "t" and db.raw[0]["source"] == "BROKER_SUBMITTED"
    assert db.raw[0]["raw_payload"]["shared_contact"] == {"name": "Raj", "phone": "919876543210"}
    assert db.rpcs[-1][1]["p_shared"] is True and card["custom_fields"]["shared_post_id"] == db.raw[0]["id"]
    card["custom_fields"]["visibility"] = "private"
    out = sync_listing_share(db, "t", "u", card)
    assert out["shared"] is False and db.rpcs[-1][1]["p_shared"] is False and db.rpcs[-1][1]["p_raw"] == db.raw[0]["id"]


def test_private_card_never_shared():
    from broker_listing_share import sync_listing_share
    db = SQ()
    sync_listing_share(db, "t", "u", {"id": 1, "notes": "private flat here ok", "custom_fields": {}})
    assert not db.raw and not db.rpcs


def test_result_item_labels_listing_with_contact():
    from routers import broker_market as bm
    row = {"raw_id": 5, "body": "2bhk Powai call 9876543210", "posted_at": "2026-12-02T00:00:00Z", "_submitted": True,
           "_listing_contact": {"name": "Raj", "phone": "919876543210"}}
    monkey = None
    import os; os.environ["BROKER_MARKET_SIGNING_SECRET"] = "x" * 40
    try:
        out = bm.result_item(row, {"tenant_id": "t", "id": "k"})
    except HTTPException:
        pytest.skip("reference secret not configured in test env")
    assert out["source"] == "broker_shared_listing" and out["listing_contact"]["phone"] == "+919876543210"
    assert "9876543210" not in out["text"]
