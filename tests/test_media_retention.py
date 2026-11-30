import os
from datetime import datetime, timedelta, timezone

import scheduler


NOW = datetime.now(timezone.utc)


class Query:
    def __init__(self, client, table):
        self.client = client
        self.table = table
        self.update_payload = None

    def select(self, *_a, **_k):
        return self

    def lt(self, field, value):
        self._lt = (field, value)
        return self

    def is_(self, field, value):
        return self

    def limit(self, *_a):
        return self

    def eq(self, *_a):
        return self

    def update(self, payload):
        self.update_payload = payload
        return self

    def execute(self):
        if self.update_payload is not None:
            self.client.updated.append(self.update_payload)
            return type("Result", (), {"data": []})()
        if self.table == "raw_messages" and hasattr(self, "_lt"):
            return type("Result", (), {"data": self.client.expired_rows})()
        if self.table == "org_whatsapp_connections":
            return type("Result", (), {"data": [{"broker_id": "broker-1"}, {"broker_id": "listing-uploads"}]})()
        return type("Result", (), {"data": []})()


class Bucket:
    def __init__(self, client):
        self.client = client

    def remove(self, paths):
        self.client.removed.extend(paths)
        return []

    def list(self, prefix, limit, offset):
        return self.client.listing.get(prefix, [])


class StorageNS:
    def __init__(self, client):
        self.client = client

    def from_(self, _bucket):
        return Bucket(self.client)


class Client:
    def __init__(self, expired_rows, listing):
        self.expired_rows = expired_rows
        self.listing = listing
        self.removed = []
        self.updated = []
        self.storage = StorageNS(self)

    def table(self, name):
        return Query(self, name)


def _runner(client, monkeypatch):
    monkeypatch.setattr(scheduler, "get_app_storage", lambda: type("S", (), {"client": client})())
    runner = scheduler.MediaRetentionRunner()
    return runner


def test_expired_media_deleted_and_marked(monkeypatch):
    row = {"id": 7, "attachments": [{"storage_path": "broker-1/1@g.us/M.jpg"}]}
    client = Client([row], {})
    runner = _runner(client, monkeypatch)
    runner._last_backstop = __import__("time").time()  # skip backstop this cycle
    runner._run_cycle()
    assert client.removed == ["broker-1/1@g.us/M.jpg"]
    assert client.updated and client.updated[0]["media_deleted_at"]


def test_backstop_deletes_only_stale_inbound_objects(monkeypatch):
    old = (NOW - timedelta(days=31)).isoformat()
    new = NOW.isoformat()
    listing = {
        "broker-1/": [{"name": "9@g.us"}, {"name": "listing-uploads"}],
        "broker-1/9@g.us/": [
            {"id": "a", "name": "old.jpg", "created_at": old},
            {"id": "b", "name": "new.jpg", "created_at": new},
        ],
        "listing-uploads/": [{"name": "x"}],
    }
    client = Client([], listing)
    runner = _runner(client, monkeypatch)
    runner._run_cycle()
    assert client.removed == ["broker-1/9@g.us/old.jpg"]


def test_backstop_respects_configured_max_age(monkeypatch):
    recent = (NOW - timedelta(minutes=5)).isoformat()
    listing = {
        "broker-1/": [{"name": "9@g.us"}],
        "broker-1/9@g.us/": [{"id": "a", "name": "fresh.jpg", "created_at": recent}],
    }
    client = Client([], listing)
    monkeypatch.setenv("MEDIA_BACKSTOP_MAX_AGE_SECONDS", "60")
    runner = _runner(client, monkeypatch)
    runner._run_cycle()
    assert client.removed == ["broker-1/9@g.us/fresh.jpg"]
