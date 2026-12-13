"""Extraction must never select direct messages.

Ingestion refuses non-group WhatsApp rows, but rows captured before that guard
still sit in raw_messages (9,350 of them on 2026-12-13, across six tenants).
The extraction queue used to select on processed/suppressed only, so raising
the backlog lane above zero would have turned private chats into listings.
These tests pin the query-level filter that makes that impossible.
"""

from storage.supabase import SupabaseStorage

GROUP_ROWS = [
    {"id": 10, "is_group": True, "processed": False, "extraction_suppressed": False,
     "timestamp": "2026-12-13T05:00:00+00:00",
     "created_at": "2026-12-13T05:00:00+00:00", "tenant_id": "t1",
     "message": "3 BHK for sale in Bandra West, carpet 900 sqft, Rs 4 Cr"},
    {"id": 11, "is_group": True, "processed": False, "extraction_suppressed": False,
     "timestamp": "2026-11-01T05:00:00+00:00",
     "created_at": "2026-11-01T05:00:00+00:00", "tenant_id": "t1",
     "message": "2 BHK for rent in Khar West, carpet 700 sqft, Rs 1.2 lakh"},
    {"id": 12, "is_group": True, "processed": False, "extraction_suppressed": False,
     "timestamp": None, "created_at": "2026-11-01T05:00:00+00:00", "tenant_id": "t2",
     "message": "Shop for sale in Bandra West, carpet 400 sqft, Rs 2 Cr"},
]

DIRECT_ROWS = [
    {"id": 20, "is_group": False, "processed": False, "extraction_suppressed": False,
     "timestamp": "2026-12-13T05:00:00+00:00",
     "created_at": "2026-12-13T05:00:00+00:00", "tenant_id": "t1",
     "message": "private chat: send me your bank details"},
    {"id": 21, "is_group": False, "processed": False, "extraction_suppressed": False,
     "timestamp": "2026-11-01T05:00:00+00:00",
     "created_at": "2026-11-01T05:00:00+00:00", "tenant_id": "t2",
     "message": "private chat: 3 BHK Bandra 5 Cr"},
]


class _Result:
    def __init__(self, data, count=None):
        self.data = data
        self.count = len(data) if count is None else count


class _Query:
    """Minimal PostgREST filter emulation: enough for the queue methods."""

    def __init__(self, rows):
        self._rows = list(rows)

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, column, value):
        self._rows = [r for r in self._rows if r.get(column) == value]
        return self

    def gte(self, column, value):
        self._rows = [r for r in self._rows
                      if r.get(column) is not None and r.get(column) >= value]
        return self

    def lt(self, column, value):
        self._rows = [r for r in self._rows
                      if r.get(column) is not None and r.get(column) < value]
        return self

    def is_(self, column, value):
        if value in ("null", None):
            self._rows = [r for r in self._rows if r.get(column) is None]
        return self

    def or_(self, expression):
        # Only the backlog lane uses this: "timestamp.lt.X,timestamp.is.null".
        parts = [p.strip() for p in expression.split(",")]
        keep = []
        for row in self._rows:
            ts = row.get("timestamp")
            for part in parts:
                if part.startswith("timestamp.lt."):
                    bound = part[len("timestamp.lt."):]
                    if ts is not None and ts < bound:
                        keep.append(row)
                        break
                elif part == "timestamp.is.null":
                    if ts is None:
                        keep.append(row)
                        break
        self._rows = keep
        return self

    def in_(self, column, values):
        wanted = set(values)
        self._rows = [r for r in self._rows if r.get(column) in wanted]
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, count):
        self._rows = self._rows[:count]
        return self

    def execute(self):
        return _Result(self._rows)


class _Table:
    def __init__(self, rows):
        self._rows = rows

    def select(self, *_args, **_kwargs):
        return _Query(self._rows)

    def update(self, _payload):
        return _Query(self._rows)


class _FakeClient:
    def __init__(self, rows):
        self._rows = rows

    def table(self, name):
        # Only raw_messages carries fixtures; control tables read as empty.
        return _Table(self._rows if name == "raw_messages" else [])

    def rpc(self, _name, _params=None):
        return 0


def _storage(rows=None):
    storage = SupabaseStorage.__new__(SupabaseStorage)
    storage._client = _FakeClient(GROUP_ROWS + DIRECT_ROWS if rows is None else rows)
    return storage


def test_queue_reads_only_group_rows():
    storage = _storage()
    ids = {row.id for row in storage.get_unprocessed_raw_messages(limit=100)}
    assert ids == {10, 11, 12}


def test_recent_lane_only_returns_group_rows():
    storage = _storage()
    rows = storage.get_unprocessed_raw_messages_since("2026-12-01T00:00:00+00:00", limit=100)
    assert {row.id for row in rows} == {10}


def test_backlog_lane_only_returns_group_rows_even_with_large_limit():
    """The backlog lane is the one that would reach the 9,350 DM rows."""
    storage = _storage()
    rows = storage.get_unprocessed_raw_messages_before("2026-12-01T00:00:00+00:00", limit=500)
    assert {row.id for row in rows} == {11, 12}


def test_backlog_lane_per_tenant_never_returns_direct_messages():
    storage = _storage()
    rows = storage.get_unprocessed_raw_messages_before(
        "2026-12-01T00:00:00+00:00", limit=500, tenant_ids=["t1", "t2"]
    )
    assert {row.id for row in rows} == {11, 12}


def test_count_and_existence_ignore_direct_messages():
    storage = _storage()
    assert storage.count_unprocessed_raw() == 3
    only_dms = _storage(DIRECT_ROWS)
    assert only_dms.count_unprocessed_raw() == 0
    assert only_dms.has_unprocessed_raw() is False


def test_backlog_lane_open_wide_still_selects_no_direct_messages(monkeypatch):
    """End to end at the worker: backlog slots at 50, DMs still unselectable.

    The worker is allowed to skip rows later for its own reasons (market scope,
    consent, empty text). What matters here is selection: with the backlog lane
    wide open, the ids the queue hands the worker are group rows only.
    """
    import extraction_worker

    storage = _storage()
    storage.is_extraction_allowed_for_source = lambda *a, **k: True
    storage.mark_raw_processed = lambda raw_id: None
    storage.get_running_extraction_tenant_ids = lambda: ["t1", "t2"]
    monkeypatch.setattr(extraction_worker, "_group_policy_snapshot", lambda *_a, **_k: None)

    selected = []

    def _record(original):
        def wrapper(*args, **kwargs):
            rows = original(*args, **kwargs)
            selected.extend(int(row.id) for row in rows)
            return rows
        return wrapper

    storage.get_unprocessed_raw_messages_since = _record(storage.get_unprocessed_raw_messages_since)
    storage.get_unprocessed_raw_messages_before = _record(storage.get_unprocessed_raw_messages_before)

    monkeypatch.setattr(extraction_worker, "CONCURRENCY", 8)
    monkeypatch.setattr(extraction_worker, "FAST_LANE_SLOTS", 8)
    monkeypatch.setattr(extraction_worker, "BACKLOG_LANE_SLOTS", 50)
    monkeypatch.setattr(extraction_worker, "BATCH_SIZE", 100)
    monkeypatch.setattr(extraction_worker, "LIVE_ONLY", False)
    monkeypatch.setattr(extraction_worker, "process_raw_message", lambda *a, **k: None)

    extraction_worker.run_cycle(storage, {})

    assert selected, "expected the queue to hand the worker some group rows"
    assert set(selected) <= {10, 11, 12}, f"unexpected rows selected: {selected}"
    assert not ({20, 21} & set(selected)), f"direct messages were selected: {selected}"
