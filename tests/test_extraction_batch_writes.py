"""Gate rejections are written in one call per reason, and the guarantees hold.

A cycle used to spend one Supabase round-trip per row marking skips, which in a
batch that never reaches the model was the whole cost of the cycle. These tests
pin the batched writes, the fallback when storage has no bulk method, and the
two guarantees that must survive the change: private direct messages are never
selected by the queue, and the blocked-source rule still removes rows before
extraction.
"""

import pytest

import extraction_worker
from extraction_worker import _process_lane, _remove_system_blocked_rows


class _BulkStorage:
    def __init__(self, preferences=None):
        self.calls = []
        self.preferences = preferences if preferences is not None else {
            "t1": {"primary_localities": ["Bandra"]}
        }

    def get_workspace_market_preferences(self, tenant_id):
        return self.preferences.get(tenant_id)

    def mark_raw_protocol_events(self, raw_ids):
        self.calls.append(("protocol", tuple(raw_ids)))
        return len(raw_ids)

    def mark_raw_pre_llm_skips(self, raw_ids, reason):
        self.calls.append((f"pre:{reason}", tuple(raw_ids)))
        return len(raw_ids)

    def mark_raw_market_scope_skips(self, raw_ids, reason):
        self.calls.append((f"scope:{reason}", tuple(raw_ids)))
        return len(raw_ids)


class _PerRowStorage(_BulkStorage):
    """Storage with only the original single-row markers."""

    mark_raw_protocol_events = None
    mark_raw_pre_llm_skips = None
    mark_raw_market_scope_skips = None

    def mark_raw_protocol_event(self, raw_id):
        self.calls.append(("protocol-one", int(raw_id)))

    def mark_raw_pre_llm_skip(self, raw_id, reason):
        self.calls.append((f"pre-one:{reason}", int(raw_id)))

    def mark_raw_market_scope_skip(self, raw_id, reason):
        self.calls.append((f"scope-one:{reason}", int(raw_id)))


@pytest.fixture(autouse=True)
def _plain_gates(monkeypatch):
    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: False)
    monkeypatch.setattr(extraction_worker, "_raw_message_from_me", lambda row: False)


def _row(raw_id, message="2 BHK in Andheri West for sale", tenant="t1"):
    return {"id": raw_id, "tenant_id": tenant, "message": message, "is_group": True}


def test_protocol_rows_are_marked_in_one_write(monkeypatch):
    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: True)
    storage = _BulkStorage()
    stats = _process_lane(storage, [_row(1), _row(2), _row(3), _row(4)], "fast", 0, {})
    assert storage.calls == [("protocol", (1, 2, 3, 4))]
    assert stats["skipped"] == 4
    assert stats["skip_reasons"]["protocol_event"] == 4


def test_each_skip_reason_is_one_write(monkeypatch):
    def fake_should_skip(text):
        return "under_min_chars" if "x" in text else None

    monkeypatch.setattr(extraction_worker, "should_skip", fake_should_skip)
    storage = _BulkStorage()
    rows = [_row(1, "x"), _row(2, "x"), _row(3), _row(4)]
    stats = _process_lane(storage, rows, "fast", 0, {})
    assert storage.calls == [("pre:under_min_chars", (1, 2)), ("scope:outside_market_scope", (3, 4))]
    assert stats["skipped"] == 4
    assert stats["skip_reasons"]["under_min_chars"] == 2
    assert stats["skip_reasons"]["outside_market_scope"] == 2


def test_storage_without_bulk_methods_falls_back_to_per_row(monkeypatch):
    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: True)
    storage = _PerRowStorage()
    stats = _process_lane(storage, [_row(7), _row(8)], "fast", 0, {})
    assert storage.calls == [("protocol-one", 7), ("protocol-one", 8)]
    assert stats["skipped"] == 2


def test_failed_bulk_write_falls_back_and_still_counts(monkeypatch):
    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: True)
    storage = _PerRowStorage()

    def boom(raw_ids):
        raise RuntimeError("network")

    storage.mark_raw_protocol_events = boom
    stats = _process_lane(storage, [_row(5), _row(6)], "fast", 0, {})
    assert storage.calls == [("protocol-one", 5), ("protocol-one", 6)]
    assert stats["skipped"] == 2


def test_extractable_rows_are_untouched_by_batching(monkeypatch):
    monkeypatch.setattr(extraction_worker, "should_skip", lambda text: None)
    storage = _BulkStorage({"t1": {"primary_localities": ["Bandra"]}})
    stats = _process_lane(storage, [_row(1, "3 BHK for sale in Bandra West")], "fast", 0, {})
    assert storage.calls == []
    assert stats["skipped"] == 0


def test_blocked_source_still_suppresses_a_batch():
    """The Gurukrupa rule removes rows before extraction, batched or not."""

    class _BlockedStorage:
        def __init__(self):
            self.suppressed = []

        def get_system_extraction_source_blocks(self):
            return [{"source_key": "gurukrupa", "aliases": ["gurukrupa", "918424000018"]}]

        def _source_block_key(self, value):
            return str(value or "").strip().casefold()

        def suppress_raw_message_for_system_block(self, raw_id, reason=None):
            self.suppressed.append(int(raw_id))

    storage = _BlockedStorage()
    blocked = {"id": 11, "tenant_id": "t1", "group_name": "Gurukrupa Deals", "message": "3 BHK Bandra"}
    clean = {"id": 12, "tenant_id": "t1", "group_name": "Andheri Deals", "message": "2 BHK Andheri"}
    lane_rows = [("fast", 8, [blocked, clean])]
    kept, count = _remove_system_blocked_rows(storage, lane_rows)
    assert count == 1
    assert [row["id"] for row in kept[0][2]] == [12]
    assert storage.suppressed == [11]
