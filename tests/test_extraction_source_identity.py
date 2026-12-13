"""Routing identity: the broker decides, the provider instance does not."""
import pytest

from storage.supabase import SupabaseStorage


class _Query:
    def __init__(self, rows):
        self._rows = rows

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def execute(self):
        class _R:
            data = self._rows
        return _R()


class _Client:
    def __init__(self, rows):
        self._rows = rows

    def table(self, name):
        return _Query(self._rows)


class _FakeStorage(SupabaseStorage):
    """SupabaseStorage with the control-plane client stubbed."""

    def __init__(self, rows):
        self._rows = rows

    @property
    def client(self):
        return _Client(self._rows)


def _storage(rows):
    return _FakeStorage(rows)


CHARIOT = [
    {"id": 186, "broker_id": "phone-3b14d9d14094", "instance_name": "Kapil Gopal Ojha",
     "is_active": True, "extraction_status": "running"},
    {"id": 232, "broker_id": "phone-1699815caa3c", "instance_name": "",
     "is_active": True, "extraction_status": "stopped"},
]


def test_provider_instance_string_does_not_block_a_running_broker():
    storage = _storage(CHARIOT)
    assert storage.is_extraction_allowed_for_source(
        "t", broker_id="phone-3b14d9d14094", instance="propai-whatsmeow") is True


def test_stopped_broker_stays_held():
    storage = _storage(CHARIOT)
    assert storage.is_extraction_allowed_for_source(
        "t", broker_id="phone-1699815caa3c", instance="propai-whatsmeow") is False


def test_unknown_broker_does_not_fall_back_to_a_running_instance():
    storage = _storage(CHARIOT)
    assert storage.is_extraction_allowed_for_source(
        "t", broker_id="phone-000000000000", instance="Kapil Gopal Ojha") is False


def test_instance_decides_only_when_the_row_carries_no_broker():
    storage = _storage(CHARIOT)
    assert storage.is_extraction_allowed_for_source("t", instance="Kapil Gopal Ojha") is True
    assert storage.is_extraction_allowed_for_source("t", instance="propai-whatsmeow") is False


def test_two_connections_on_one_broker_stay_ambiguous():
    rows = CHARIOT + [{"id": 300, "broker_id": "phone-3b14d9d14094",
                       "instance_name": "", "is_active": True,
                       "extraction_status": "running"}]
    storage = _storage(rows)
    assert storage.is_extraction_allowed_for_source(
        "t", broker_id="phone-3b14d9d14094", instance="propai-whatsmeow") is False


def test_missing_identity_is_never_allowed():
    storage = _storage(CHARIOT)
    assert storage.is_extraction_allowed_for_source("t") is False
