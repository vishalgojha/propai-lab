"""The extraction retry window must be configurable, and the RPC clamp must not
silently shrink it.

On 2026-12-13 the worker skipped 1,000 queued group rows with
`skipped:retry_window_expired`. The window was hardcoded at 24 hours while the
fast lane clears roughly 300 rows an hour and 24,152 group rows sat inside that
same window, so rows expired before the lane could reach them. These tests pin
the env-driven window and the raised RPC clamp.
"""

import importlib

import extraction_worker
from storage.supabase import SupabaseStorage


def test_retry_window_defaults_to_24_hours(monkeypatch):
    monkeypatch.delenv("EXTRACTION_RETRY_WINDOW_HOURS", raising=False)
    importlib.reload(extraction_worker)
    assert extraction_worker.EXTRACTION_RETRY_WINDOW_HOURS == 24


def test_retry_window_reads_the_environment(monkeypatch):
    monkeypatch.setenv("EXTRACTION_RETRY_WINDOW_HOURS", "168")
    importlib.reload(extraction_worker)
    assert extraction_worker.EXTRACTION_RETRY_WINDOW_HOURS == 168
    monkeypatch.delenv("EXTRACTION_RETRY_WINDOW_HOURS", raising=False)
    importlib.reload(extraction_worker)


def test_retry_window_ignores_nonsense_values(monkeypatch):
    monkeypatch.setenv("EXTRACTION_RETRY_WINDOW_HOURS", "0")
    importlib.reload(extraction_worker)
    assert extraction_worker.EXTRACTION_RETRY_WINDOW_HOURS == 1
    monkeypatch.setenv("EXTRACTION_RETRY_WINDOW_HOURS", "100000")
    importlib.reload(extraction_worker)
    assert extraction_worker.EXTRACTION_RETRY_WINDOW_HOURS == 720
    monkeypatch.delenv("EXTRACTION_RETRY_WINDOW_HOURS", raising=False)
    importlib.reload(extraction_worker)


class _RpcClient:
    def __init__(self):
        self.calls = []

    def rpc(self, name, params=None):
        self.calls.append((name, params))
        return 0


def _storage_with_capture():
    storage = SupabaseStorage.__new__(SupabaseStorage)
    storage._client = _RpcClient()
    return storage


def test_skip_expired_passes_the_window_through():
    storage = _storage_with_capture()
    storage.skip_expired_raw_extraction(age_hours=168, limit=500)
    name, params = storage._client.calls[0]
    assert name == "skip_expired_extraction_messages"
    assert params["p_age_hours"] == 168


def test_skip_expired_clamp_allows_a_week_or_more():
    """168 hours used to be the ceiling, so a longer window silently collapsed."""
    storage = _storage_with_capture()
    storage.skip_expired_raw_extraction(age_hours=720, limit=500)
    _, params = storage._client.calls[0]
    assert params["p_age_hours"] == 720


def test_skip_expired_clamp_still_bounds_extremes():
    storage = _storage_with_capture()
    storage.skip_expired_raw_extraction(age_hours=99999, limit=5000)
    _, params = storage._client.calls[0]
    assert params["p_age_hours"] == 720
    assert params["p_limit"] == 1000
