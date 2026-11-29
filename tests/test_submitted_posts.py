import asyncio

import pytest
from fastapi import HTTPException

import submitted_posts as sp
from routers import external_agent


class Q:
    def __init__(self, db, table):
        self.db, self.table, self.mode, self.payload, self.filters = db, table, None, None, {}

    def select(self, *_a, **_k):
        self.mode = "select"; return self

    def insert(self, payload):
        self.mode, self.payload = "insert", payload; return self

    def update(self, payload):
        self.mode, self.payload = "update", payload; return self

    def eq(self, col, val):
        self.filters[col] = val; return self

    def order(self, *_a, **_k): return self
    def limit(self, *_a, **_k): return self

    def execute(self):
        db = self.db
        if self.table == "external_agent_write_audit_log":
            if self.mode == "insert":
                db.audit.append(self.payload); return type("R", (), {"data": [{"id": "a1"}]})()
            return type("R", (), {"data": []})()
        if self.mode == "insert":
            row = {**self.payload, "id": 501}
            db.rows.append(row); return type("R", (), {"data": [row]})()
        data = [r for r in db.rows if all(r.get(k) == v for k, v in self.filters.items())]
        return type("R", (), {"data": data})()


class DB:
    def __init__(self):
        self.rows, self.audit = [], []

    def table(self, name):
        return Q(self, name)


@pytest.fixture
def db(monkeypatch):
    d = DB()
    monkeypatch.setattr(external_agent, "storage", type("S", (), {"client": d})())
    return d


KEY = {"tenant_id": "t1", "label": "assistant", "scopes": ["raw_messages:submit", "raw_messages:read"], "id": "k1"}
TEXT = "2BHK for rent Bandra West, 85k, furnished. Call for details."


def run(coro):
    return asyncio.run(coro)


def test_build_row_is_private_unextracted_not_group():
    row = sp.build_row("t1", TEXT, poster_name="Raj", poster_phone="98200 00000", key_label="x")
    assert row["source"] == "BROKER_SUBMITTED" and row["is_group"] is False
    assert row["extraction_suppressed"] is True and row["processed"] is False
    assert row["raw_payload"]["share_scope"] == "private"
    assert "sender_phone" not in row  # claimed phone is never stored as a verified sender
    assert row["raw_payload"]["claimed_poster_phone"] == "98200 00000"


def test_build_row_rejects_empty_and_huge():
    with pytest.raises(ValueError):
        sp.build_row("t1", "hi")
    with pytest.raises(ValueError):
        sp.build_row("t1", "x" * 9000)


def test_hash_is_tenant_scoped_and_whitespace_insensitive():
    assert sp.text_hash("t1", TEXT) == sp.text_hash("t1", "  " + TEXT.replace(" ", "  ") + "\n")
    assert sp.text_hash("t1", TEXT) != sp.text_hash("t2", TEXT)


def test_submit_requires_scope_and_confirmation(db):
    body = external_agent.SubmittedPostCreate(text=TEXT, confirmed=True)
    with pytest.raises(HTTPException) as e:
        run(external_agent.external_submit_post(body, {**KEY, "scopes": ["raw_messages:read"]}))
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        run(external_agent.external_submit_post(external_agent.SubmittedPostCreate(text=TEXT), KEY))
    assert e.value.status_code == 409
    assert db.rows == []


def test_submit_saves_private_row_then_dedupes(db):
    body = external_agent.SubmittedPostCreate(text=TEXT, poster_name="Raj", confirmed=True)
    out = run(external_agent.external_submit_post(body, KEY))
    assert out["ok"] and out["idempotent_replay"] is False
    assert out["post"]["private"] is True and out["post"]["extraction"] == "off"
    assert len(db.rows) == 1 and db.rows[0]["tenant_id"] == "t1"
    assert "text" not in out["post"]
    # audit holds length and hash only, never the post text
    assert TEXT not in str(db.audit)
    again = run(external_agent.external_submit_post(body, KEY))
    assert again["idempotent_replay"] is True and len(db.rows) == 1


def test_list_is_own_tenant_and_submitted_only(db):
    run(external_agent.external_submit_post(external_agent.SubmittedPostCreate(text=TEXT, confirmed=True), KEY))
    db.rows.append({"id": 9, "tenant_id": "t1", "source": "WHATSAPP", "message": "group post", "sender": "g"})
    db.rows.append({"id": 10, "tenant_id": "t2", "source": "BROKER_SUBMITTED", "message": "other", "sender": "o"})
    out = run(external_agent.external_list_submitted_posts(20, KEY))
    assert out["count"] == 1 and out["posts"][0]["text"] == TEXT
