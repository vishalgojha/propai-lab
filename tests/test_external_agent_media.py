import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from routers import external_agent


TENANT = "tenant-a"
NOW = datetime.now(timezone.utc)
FUTURE = (NOW + timedelta(hours=70)).isoformat()
PAST = (NOW - timedelta(hours=1)).isoformat()

MEDIA_ROW = {
    "id": 42,
    "tenant_id": TENANT,
    "message_type": "image",
    "attachments": json.dumps([{"storage_path": "broker-1/123@g.us/MSG1.jpg", "mime_type": "image/jpeg", "file_length": 12345}]),
    "media_caption": "2bhk in bandra",
    "media_text": None,
    "media_text_by": None,
    "media_expires_at": FUTURE,
    "media_deleted_at": None,
}

KEY = {"tenant_id": TENANT, "scopes": ["raw_messages:read"]}


class Query:
    def __init__(self, client, table):
        self.client = client
        self.table = table
        self.filters = {}
        self.update_payload = None

    def select(self, *_a, **_k):
        return self

    def eq(self, field, value):
        self.filters[field] = value
        return self

    def limit(self, *_a):
        return self

    def update(self, payload):
        self.update_payload = payload
        return self

    def execute(self):
        if self.update_payload is not None:
            self.client.updated.append((self.table, self.update_payload, dict(self.filters)))
            return type("Result", (), {"data": [self.update_payload]})()
        rows = self.client.rows.get(self.table, [])
        row_id = self.filters.get("id")
        if row_id is not None:
            rows = [r for r in rows if r["id"] == row_id]
        return type("Result", (), {"data": rows})()


class Bucket:
    def __init__(self, client):
        self.client = client

    def create_signed_url(self, path, expires_in):
        self.client.signed.append((path, expires_in))
        # Real storage3 returns the path relative to the storage API root
        # (no /storage/v1 prefix); the endpoint must add it.
        return {"signedURL": f"/object/sign/whatsapp-media/{path}?token=abc"}

    def remove(self, paths):
        self.client.removed.extend(paths)
        return []


class StorageNS:
    def __init__(self, client):
        self.client = client

    def from_(self, bucket):
        assert bucket == "whatsapp-media"
        return Bucket(self.client)


class Client:
    _base_url = "https://example.supabase.co"

    def __init__(self, rows=None):
        self.rows = rows or {}
        self.signed = []
        self.removed = []
        self.updated = []
        self.storage = StorageNS(self)

    def table(self, name):
        return Query(self, name)


def _storage(client):
    return type("Storage", (), {"client": client})()


def _run(coro):
    return asyncio.run(coro)


def test_media_returns_absolute_signed_url(monkeypatch):
    client = Client({"raw_messages": [dict(MEDIA_ROW)]})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    out = _run(external_agent.external_raw_message_media(42, KEY))
    assert out["ok"] is True
    assert out["url"].startswith("https://example.supabase.co/storage/v1/object/sign/whatsapp-media/broker-1/")
    assert out["expires_in"] == 300
    assert client.signed == [("broker-1/123@g.us/MSG1.jpg", 300)]


def test_media_wrong_tenant_is_403(monkeypatch):
    client = Client({"raw_messages": [dict(MEDIA_ROW)]})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    with pytest.raises(HTTPException) as err:
        _run(external_agent.external_raw_message_media(42, {**KEY, "tenant_id": "tenant-b"}))
    assert err.value.status_code == 403
    assert not client.signed


def test_media_missing_row_is_404(monkeypatch):
    client = Client({"raw_messages": []})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    with pytest.raises(HTTPException) as err:
        _run(external_agent.external_raw_message_media(99, KEY))
    assert err.value.status_code == 404


def test_media_deleted_is_410(monkeypatch):
    row = dict(MEDIA_ROW, media_deleted_at=NOW.isoformat())
    client = Client({"raw_messages": [row]})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    with pytest.raises(HTTPException) as err:
        _run(external_agent.external_raw_message_media(42, KEY))
    assert err.value.status_code == 410


def test_media_expired_is_410(monkeypatch):
    row = dict(MEDIA_ROW, media_expires_at=PAST)
    client = Client({"raw_messages": [row]})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    with pytest.raises(HTTPException) as err:
        _run(external_agent.external_raw_message_media(42, KEY))
    assert err.value.status_code == 410


def test_media_text_saves_and_deletes_object(monkeypatch):
    client = Client({"raw_messages": [dict(MEDIA_ROW)]})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    body = external_agent.MediaTextSave(text="2 BHK, 85L, Bandra West", by="instinct")
    out = _run(external_agent.external_raw_message_media_text(42, body, KEY))
    assert out["media_text_saved"] is True
    assert out["media_deleted"] is True
    assert client.removed == ["broker-1/123@g.us/MSG1.jpg"]
    table, payload, filters = client.updated[0]
    assert table == "raw_messages"
    assert payload["media_text"] == "2 BHK, 85L, Bandra West"
    assert payload["media_text_by"] == "instinct"
    assert payload["media_deleted_at"]
    assert filters == {"tenant_id": TENANT, "id": 42}


def test_media_text_wrong_tenant_is_403_and_deletes_nothing(monkeypatch):
    client = Client({"raw_messages": [dict(MEDIA_ROW)]})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    body = external_agent.MediaTextSave(text="text")
    with pytest.raises(HTTPException) as err:
        _run(external_agent.external_raw_message_media_text(42, body, {**KEY, "tenant_id": "tenant-b"}))
    assert err.value.status_code == 403
    assert not client.removed
    assert not client.updated


def test_media_text_no_media_is_404(monkeypatch):
    row = dict(MEDIA_ROW, attachments=json.dumps([{"image": True}]))
    client = Client({"raw_messages": [row]})
    monkeypatch.setattr(external_agent, "storage", _storage(client))
    body = external_agent.MediaTextSave(text="text")
    with pytest.raises(HTTPException) as err:
        _run(external_agent.external_raw_message_media_text(42, body, KEY))
    assert err.value.status_code == 404
