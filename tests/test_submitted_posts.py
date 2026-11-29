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
    def in_(self, col, vals):
        self.filters[col + '__in'] = list(vals); return self
    def ilike(self, col, pat):
        self.filters[col + '__ilike'] = pat.strip('%').lower(); return self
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
        def ok(r):
            for k, v in self.filters.items():
                if k.endswith('__in'):
                    if r.get(k[:-4]) not in v: return False
                elif k.endswith('__ilike'):
                    if v not in str(r.get(k[:-7]) or '').lower(): return False
                elif r.get(k) != v: return False
            return True
        if self.table == "broker_submitted_post_shares":
            return type("R", (), {"data": [r for r in db.shares if ok(r)]})()
        if self.table == "organization_members":
            return type("R", (), {"data": [{"user_id": "u1"}]})()
        data = [r for r in db.rows if ok(r)]
        return type("R", (), {"data": data})()


class DB:
    def __init__(self):
        self.rows, self.audit, self.shares, self.rpcs = [], [], [], []

    def table(self, name):
        return Q(self, name)


@pytest.fixture
def db(monkeypatch):
    d = DB()
    monkeypatch.setattr(external_agent, "storage", type("S", (), {"client": d})())
    return d


KEY = {"tenant_id": "t1", "label": "assistant", "scopes": ["raw_messages:submit", "raw_messages:read"], "id": "k1"}
TEXT = "2BHK for rent Bandra West, 85k, furnished. Call for details."


@pytest.fixture
def market(monkeypatch, db):
    from routers import broker_market
    monkeypatch.setattr(broker_market, "enabled", lambda: None)
    async def fake_rpc(name, params):
        db.rpcs.append((name, params))
        if name == "broker_submitted_post_set_share":
            db.shares[:] = [r for r in db.shares if r["raw_message_id"] != params["p_raw"]]
            db.shares.append({"raw_message_id": params["p_raw"], "organization_id": params["p_tenant"],
                              "revoked_at": None if params["p_shared"] else "now"})
        return True
    monkeypatch.setattr(broker_market, "rpc", fake_rpc)
    return db


KEY2 = {**KEY, "created_by": "u1"}


def run(coro):
    return asyncio.run(coro)


def test_build_row_is_private_unextracted_not_group():
    row = sp.build_row("t1", TEXT, poster_name="Raj", poster_phone="98200 00000", key_label="x")
    assert row["source"] == "BROKER_SUBMITTED" and row["is_group"] is False
    assert row["extraction_suppressed"] is True and row["processed"] is False
    assert "sender_phone" not in row  # claimed phone is never stored as a verified sender
    assert row["raw_payload"]["claimed_poster_phone"] == "98200 00000"


def test_build_row_has_unique_message_uid_required_by_live_table():
    a = sp.build_row("t1", TEXT)
    b = sp.build_row("t2", TEXT)
    assert a["message_uid"].startswith("BROKER_SUBMITTED::t1::")
    assert a["message_uid"] != b["message_uid"]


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
    out = run(external_agent.external_list_submitted_posts(20, "", KEY))
    assert out["count"] == 1 and out["posts"][0]["text"] == TEXT


def test_default_share_is_private_and_calls_no_share_rpc(db, market):
    out = run(external_agent.external_submit_post(external_agent.SubmittedPostCreate(text=TEXT, confirmed=True), KEY2))
    assert out["post"]["share_scope"] == "private" and market.rpcs == []


def test_share_with_brokers_records_the_share_for_this_post_only(db, market):
    body = external_agent.SubmittedPostCreate(text=TEXT, confirmed=True, share="brokers")
    out = run(external_agent.external_submit_post(body, KEY2))
    assert out["post"]["share_scope"] == "brokers" and out["post"]["private"] is False
    name, params = market.rpcs[0]
    assert name == "broker_submitted_post_set_share" and params["p_shared"] is True
    assert params["p_tenant"] == "t1" and params["p_raw"] == out["post"]["id"] and params["p_actor"] == "u1"
    assert params["p_version"] == "broker-submitted-post-share-v1"


def test_share_failure_leaves_post_private_and_says_so(db, market, monkeypatch):
    from routers import broker_market
    def off():
        raise HTTPException(503, "off")
    monkeypatch.setattr(broker_market, "enabled", off)
    body = external_agent.SubmittedPostCreate(text=TEXT, confirmed=True, share="brokers")
    with pytest.raises(HTTPException):
        run(external_agent.external_submit_post(body, KEY2))
    assert db.rows == []  # refused before saving anything


def test_replay_never_changes_sharing(db, market):
    run(external_agent.external_submit_post(external_agent.SubmittedPostCreate(text=TEXT, confirmed=True), KEY2))
    again = run(external_agent.external_submit_post(
        external_agent.SubmittedPostCreate(text=TEXT, confirmed=True, share="brokers"), KEY2))
    assert again["idempotent_replay"] is True and again["post"]["share_scope"] == "private" and market.rpcs == []


def test_share_endpoint_needs_scope_confirmation_and_own_post(db, market):
    run(external_agent.external_submit_post(external_agent.SubmittedPostCreate(text=TEXT, confirmed=True), KEY2))
    with pytest.raises(HTTPException) as e:
        run(external_agent.external_share_submitted_post(501, external_agent.SubmittedPostShare(shared=True), KEY2))
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        run(external_agent.external_share_submitted_post(
            501, external_agent.SubmittedPostShare(shared=True, confirmed=True), {**KEY2, "scopes": ["raw_messages:read"]}))
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        run(external_agent.external_share_submitted_post(
            501, external_agent.SubmittedPostShare(shared=True, confirmed=True), {**KEY2, "tenant_id": "t2"}))
    assert e.value.status_code == 404
    assert market.rpcs == []


def test_unshare_and_list_reflects_state(db, market):
    run(external_agent.external_submit_post(external_agent.SubmittedPostCreate(text=TEXT, confirmed=True, share="brokers"), KEY2))
    listed = run(external_agent.external_list_submitted_posts(20, "", KEY2))
    assert listed["posts"][0]["share_scope"] == "brokers"
    run(external_agent.external_share_submitted_post(501, external_agent.SubmittedPostShare(shared=False, confirmed=True), KEY2))
    assert db.rpcs[-1][1]["p_shared"] is False
    listed = run(external_agent.external_list_submitted_posts(20, "", KEY2))
    assert listed["posts"][0]["share_scope"] == "private"
    assert run(external_agent.external_list_submitted_posts(20, "bandra", KEY2))["count"] == 1
    assert run(external_agent.external_list_submitted_posts(20, "zzzz", KEY2))["count"] == 0


def test_market_result_labels_submitted_posts(db, monkeypatch):
    from routers import broker_market
    monkeypatch.setattr(broker_market, "storage", type("S", (), {"client": db})())
    db.rows.append({"id": 7, "tenant_id": "t9", "source": "BROKER_SUBMITTED", "message": "x"})
    db.rows.append({"id": 8, "tenant_id": "t9", "source": "WHATSAPP", "message": "y"})
    rows = run(broker_market.label_provenance([{"raw_id": 7}, {"raw_id": 8}]))
    assert rows[0]["_submitted"] is True and rows[1]["_submitted"] is False


def test_contact_route_refuses_shared_submitted_posts_and_keeps_group_policy(monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from routers import broker_market as market

    row = {"raw_id": 7, "body": "2BHK Bandra, call 98765 43210", "posted_at": "2026-11-29T00:00:00Z",
           "sender_phone": None, "sender_jid": None, "automatic_contacts": False}

    async def no_rate(*a, **k):
        return None

    async def fake_rpc(*a, **k):
        return [dict(row)]

    monkeypatch.setattr(market, "rate", no_rate)
    monkeypatch.setattr(market, "rpc", fake_rpc)
    monkeypatch.setattr(market, "reference", lambda *a, **k: {"id": 7, "hash": market.source_hash(row)})
    body = market.ContactRequest(option="x" * 40, broker_confirmed_this_option=True, broker_interest_quote="2BHK Bandra")

    async def submitted(rows):
        for r in rows:
            r["_submitted"] = True
        return rows

    async def group(rows):
        for r in rows:
            r["_submitted"] = False
        return rows

    monkeypatch.setattr(market, "label_provenance", submitted)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(market.contact_for_agent(body, {"tenant_id": "t", "id": "k"}))
    assert exc.value.status_code == 403

    # Group posts keep the existing interest-gated policy unchanged.
    monkeypatch.setattr(market, "label_provenance", group)
    out = asyncio.run(market.contact_for_agent(body, {"tenant_id": "t", "id": "k"}))
    assert out["phone"] == "+919876543210"
