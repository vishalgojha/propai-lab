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
