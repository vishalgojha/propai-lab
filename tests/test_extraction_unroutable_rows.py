"""Rows that cannot be routed must not clog the lane, and must not be thrown away.

A row whose source cannot be matched stays queued, because a connection that is
switched off today may be switched on tomorrow. Only a row with no broker and no
instance has nothing to route on, and only that row is marked. The lane advances
past the rest on arrival order, never past anything younger than the floor, and
never on a cycle where the connection table could not be read.
"""

import datetime

import extraction_worker
from extraction_worker import _advance_lane_cursor, _process_lane, next_fast_batch
from storage.supabase import SupabaseStorage

NOW = datetime.datetime(2026, 12, 13, 20, 0, tzinfo=datetime.timezone.utc)


class _RecordingQuery:
    def __init__(self, log, body, count):
        self.log, self.body, self.count = log, body, count

    def select(self, *_a, **_k):
        self.log.append(("select", _a))
        return self

    def eq(self, column, value):
        self.log.append(("eq", column, value))
        return self

    def in_(self, column, values):
        self.log.append(("in", column, tuple(values)))
        return self

    def gt(self, column, value):
        self.log.append(("gt", column, value))
        return self

    def gte(self, column, value):
        self.log.append(("gte", column, value))
        return self

    def or_(self, expression):
        self.log.append(("or", expression))
        return self

    def order(self, column, **_k):
        self.log.append(("order", column))
        return self

    def limit(self, value):
        return self

    def update(self, payload):
        self.log.append(("update", tuple(sorted(payload))))
        return self

    def execute(self):
        return type("R", (), {"data": self.body, "count": self.count})()


class _Table:
    def __init__(self, log, body, count):
        self.log, self.body, self.count = log, body, count

    def __getattr__(self, name):
        return getattr(_RecordingQuery(self.log, self.body, self.count), name)


class _Client:
    def __init__(self, body, count=None):
        self.log, self.body, self.count = [], body, count

    def table(self, _name):
        return _Table(self.log, self.body, self.count)


def _storage(body, count=None):
    storage = SupabaseStorage.__new__(SupabaseStorage)
    storage._client = _Client(body, count)
    return storage


# --- counter -----------------------------------------------------------------

def test_counter_uses_the_rows_the_database_returned():
    assert _storage([{"id": 1}, {"id": 2}])._mark_raw_many([1, 2, 3], {"processed": True}) == 2


def test_counter_falls_back_to_the_reported_match_count():
    assert _storage(None, count=7)._mark_raw_many([1, 2, 3], {"processed": True}) == 7


def test_counter_never_reports_zero_when_no_body_came_back():
    assert _storage(None, count=None)._mark_raw_many([1, 2, 3], {"processed": True}) == 3


# --- arrival-order lane ------------------------------------------------------

def test_lane_walks_arrival_order_not_sender_time():
    storage = _storage([])
    storage.get_unprocessed_raw_messages_since("2026-12-13T00:00:00+00:00", limit=8)
    log = storage._client.log
    assert ("gte", "created_at", "2026-12-13T00:00:00+00:00") in log
    assert ("order", "created_at") in log
    assert ("order", "timestamp") not in log


def test_lane_resumes_after_an_arrival_position():
    storage = _storage([])
    storage.get_unprocessed_raw_messages_since(
        "2026-12-13T00:00:00+00:00", limit=8,
        after_created_at="2026-12-13T10:00:00+00:00", after_id=4242,
    )
    assert ("or", "created_at.gt.2026-12-13T10:00:00+00:00,"
                  "and(created_at.eq.2026-12-13T10:00:00+00:00,id.gt.4242)") in storage._client.log


def test_lane_falls_back_to_arrival_timestamp_only():
    storage = _storage([])
    storage.get_unprocessed_raw_messages_since(
        "2026-12-13T00:00:00+00:00", limit=8, after_created_at="2026-12-13T10:00:00+00:00"
    )
    assert ("gt", "created_at", "2026-12-13T10:00:00+00:00") in storage._client.log


# --- cursor ------------------------------------------------------------------

def _reset(monkeypatch, after=None, after_id=None):
    monkeypatch.setitem(extraction_worker._LANE_CURSOR, "after", after)
    monkeypatch.setitem(extraction_worker._LANE_CURSOR, "after_id", after_id)


def test_cursor_advances_past_held_rows(monkeypatch):
    _reset(monkeypatch)
    # held rows older than the floor: the cursor moves to the newest of them
    stats = [{"held": 3, "storage_error": False,
              "max_created_at": "2026-12-13T19:00:00+00:00", "max_id": 77}]
    _advance_lane_cursor(stats, now=NOW)
    assert extraction_worker._LANE_CURSOR == {"after": "2026-12-13T19:00:00+00:00", "after_id": 77}


def test_cursor_never_moves_past_the_floor(monkeypatch):
    """A late row must surface within half an hour, so the cursor lags."""
    _reset(monkeypatch)
    stats = [{"held": 2, "storage_error": False,
              "max_created_at": "2026-12-13T19:50:00+00:00", "max_id": 900}]
    _advance_lane_cursor(stats, now=NOW)
    assert extraction_worker._LANE_CURSOR["after"] == "2026-12-13T19:30:00+00:00"
    assert extraction_worker._LANE_CURSOR["after_id"] == 0


def test_cursor_does_not_advance_on_a_storage_error(monkeypatch):
    _reset(monkeypatch)
    stats = [{"held": 3, "storage_error": True,
              "max_created_at": "2026-12-13T18:00:00+00:00", "max_id": 77}]
    _advance_lane_cursor(stats, now=NOW)
    assert extraction_worker._LANE_CURSOR == {"after": None, "after_id": None}


def test_cursor_does_not_advance_without_held_rows(monkeypatch):
    _reset(monkeypatch)
    stats = [{"held": 0, "storage_error": False,
              "max_created_at": "2026-12-13T18:00:00+00:00", "max_id": 77}]
    _advance_lane_cursor(stats, now=NOW)
    assert extraction_worker._LANE_CURSOR == {"after": None, "after_id": None}


def test_cursor_keeps_id_ordering_inside_one_arrival_timestamp(monkeypatch):
    """A batch that ends inside one arrival timestamp must not drop the rest."""
    _reset(monkeypatch)
    stats = [{"held": 1, "storage_error": False,
              "max_created_at": "2026-12-13T19:00:00+00:00", "max_id": 40}]
    _advance_lane_cursor(stats, now=NOW)
    assert extraction_worker._LANE_CURSOR == {"after": "2026-12-13T19:00:00+00:00", "after_id": 40}


class _LaneStorage:
    def __init__(self):
        self.kwargs = None

    def get_unprocessed_raw_messages_since(self, cutoff, limit=100, tenant_ids=None,
                                           include_suppressed=False, after_created_at=None,
                                           after_id=None):
        self.kwargs = {"after_created_at": after_created_at, "after_id": after_id}
        return []


def test_next_fast_batch_passes_the_cursor(monkeypatch):
    storage = _LaneStorage()
    monkeypatch.setitem(extraction_worker._LANE_CURSOR, "after", "2026-12-13T09:00:00+00:00")
    monkeypatch.setitem(extraction_worker._LANE_CURSOR, "after_id", 99)
    next_fast_batch(storage, "2026-12-12T00:00:00+00:00", limit=8)
    assert storage.kwargs == {"after_created_at": "2026-12-13T09:00:00+00:00", "after_id": 99}
    _reset(monkeypatch)


# --- the routing verdict -----------------------------------------------------

class _WorkerStorage:
    def __init__(self):
        self.marked = []
        self.pre_llm = []

    def mark_raw_pre_llm_skips(self, raw_ids, reason):
        self.pre_llm.append((tuple(raw_ids), reason))
        return len(raw_ids)

    def mark_raw_unroutable(self, raw_id, reason):
        self.marked.append((int(raw_id), reason))

    def get_workspace_market_preferences(self, tenant_id):
        return {"primary_localities": ["Bandra"]}


def _row(raw_id=1, routing=None):
    payload = {"data": {"key": {"fromMe": False}}}
    payload["data"].update(routing or {})
    return {"id": raw_id, "tenant_id": "t1", "is_group": True,
            "message": "3 BHK for sale in Bandra West, carpet 900 sqft",
            "timestamp": "2026-12-13T10:00:00+00:00",
            "created_at": "2026-12-13T19:00:00+00:00", "raw_payload": payload}


def _deny(monkeypatch):
    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: False)
    monkeypatch.setattr(extraction_worker, "_raw_message_from_me", lambda row: False)
    monkeypatch.setattr(extraction_worker, "should_skip", lambda text: None)
    monkeypatch.setattr(extraction_worker, "extraction_allowed", lambda *a, **k: False)
    monkeypatch.setattr(extraction_worker, "context_from_raw", lambda row: dict(row))


def test_row_with_no_source_identity_is_marked(monkeypatch):
    _deny(monkeypatch)
    storage = _WorkerStorage()
    stats = _process_lane(storage, [_row(51)], "fast", 8, {})
    assert storage.marked == [(51, "no_source_identity")]
    assert stats["skip_reasons"]["unroutable:no_source_identity"] == 1
    assert stats["held"] == 0


def test_routable_but_denied_row_is_held_not_marked(monkeypatch):
    _deny(monkeypatch)
    storage = _WorkerStorage()
    stats = _process_lane(storage, [_row(52, {"broker_id": "phone-3b14d9d14094"})], "fast", 8, {})
    assert storage.marked == []
    assert stats["held"] == 1
    assert stats["skip_reasons"]["held:awaiting_source_routing"] == 1


def test_lane_reports_the_newest_arrival_it_saw(monkeypatch):
    _deny(monkeypatch)
    storage = _WorkerStorage()
    stats = _process_lane(storage, [_row(53, {"broker_id": "phone-x"})], "fast", 8, {})
    assert stats["max_created_at"] == "2026-12-13T19:00:00+00:00"
    assert stats["max_id"] == 53


def test_unreadable_control_plane_marks_the_cycle(monkeypatch):
    """A denial that came from a failed read must not let the cursor move."""
    _deny(monkeypatch)

    class _Blind(_WorkerStorage):
        def extraction_control_plane_ok(self):
            return False

    stats = _process_lane(_Blind(), [_row(55, {"broker_id": "phone-x"})], "fast", 8, {})
    assert stats["held"] == 1
    assert stats["storage_error"] is True


def test_probe_runs_once_per_lane_not_once_per_row(monkeypatch):
    _deny(monkeypatch)
    calls = []

    class _Counting(_WorkerStorage):
        def extraction_control_plane_ok(self):
            calls.append(1)
            return True

    rows = [_row(60 + i, {"broker_id": "phone-x"}) for i in range(6)]
    _process_lane(_Counting(), rows, "fast", 8, {})
    assert len(calls) == 1


def test_mark_failure_sets_the_storage_error_flag(monkeypatch):
    """An intermittent write failure must not let the cursor move past real rows."""
    _deny(monkeypatch)

    class _Failing(_WorkerStorage):
        def mark_raw_unroutable(self, raw_id, reason):
            raise RuntimeError("timeout")

    storage = _Failing()
    stats = _process_lane(storage, [_row(54)], "fast", 8, {})
    assert stats["storage_error"] is True

# --- sender-age guard --------------------------------------------------------

def _age_row(raw_id, sent, arrived):
    return {"id": raw_id, "tenant_id": "t1", "is_group": True,
            "message": "3 BHK for sale in Bandra West, carpet 900 sqft",
            "timestamp": sent, "created_at": arrived,
            "raw_payload": {"data": {"key": {"fromMe": False}}}}


def test_sender_age_guard_flags_a_week_of_skew(monkeypatch):
    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: False)
    monkeypatch.setattr(extraction_worker, "_raw_message_from_me", lambda row: False)
    monkeypatch.setattr(extraction_worker, "should_skip", lambda text: None)
    storage = _WorkerStorage()
    row = _age_row(70, "2026-12-06T10:00:00+00:00", "2026-12-13T19:00:00+00:00")
    stats = _process_lane(storage, [row], "fast", 0, {})
    assert stats["skip_reasons"]["sender_time_older_than_retry_window"] == 1
    assert stats["skipped"] == 1


def test_sender_age_guard_allows_normal_lag(monkeypatch):
    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: False)
    monkeypatch.setattr(extraction_worker, "_raw_message_from_me", lambda row: False)
    monkeypatch.setattr(extraction_worker, "should_skip", lambda text: None)
    storage = _WorkerStorage()
    row = _age_row(71, "2026-12-13T08:00:00+00:00", "2026-12-13T19:00:00+00:00")
    stats = _process_lane(storage, [row], "fast", 0, {})
    assert "sender_time_older_than_retry_window" not in stats["skip_reasons"]


def test_sender_age_guard_ignores_missing_times():
    assert extraction_worker._sender_age_skip_reason(
        {"timestamp": None, "created_at": "2026-12-13T19:00:00+00:00"}) is None
    assert extraction_worker._sender_age_skip_reason(
        {"timestamp": "2026-12-13T10:00:00+00:00", "created_at": None}) is None


def test_sender_age_guard_holds_the_week_line_under_a_longer_retry_window(monkeypatch):
    """A 720-hour environment must not move the sender-age line past a week."""
    monkeypatch.setattr(extraction_worker, "EXTRACTION_RETRY_WINDOW_HOURS", 720)
    eight_days = extraction_worker._sender_age_skip_reason(
        {"timestamp": "2026-12-05T19:00:00+00:00",
         "created_at": "2026-12-13T19:00:00+00:00"})
    six_days = extraction_worker._sender_age_skip_reason(
        {"timestamp": "2026-12-07T19:00:00+00:00",
         "created_at": "2026-12-13T19:00:00+00:00"})
    assert eight_days == "sender_time_older_than_retry_window"
    assert six_days is None
