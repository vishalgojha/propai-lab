"""The market-scope gate must not re-read a tenant's preferences for every row.

In a cycle where rows are skipped before any provider call, the per-row
workspace-preferences read is the cost. The cycle cache reads once per tenant,
is thrown away at the end of the cycle, and never lets one tenant's preferences
answer for another. What the gate decides must not change.
"""

import extraction_worker
from extraction_worker import _CyclePreferenceCache


class _Loader:
    def __init__(self, values=None, fail_for=()):
        self.calls = []
        self.values = values or {}
        self.fail_for = set(fail_for)

    def __call__(self, tenant_id):
        self.calls.append(tenant_id)
        if tenant_id in self.fail_for:
            raise RuntimeError("boom")
        return self.values.get(tenant_id)


def test_one_read_per_tenant_per_cycle():
    loader = _Loader({"t1": {"primary_localities": ["Bandra"]}})
    cache = _CyclePreferenceCache(loader)
    for _ in range(5):
        assert cache.get("t1") == {"primary_localities": ["Bandra"]}
    assert loader.calls == ["t1"]


def test_each_tenant_gets_its_own_read():
    loader = _Loader({"t1": {"primary_localities": ["Bandra"]},
                      "t2": {"primary_localities": ["Khar West"]}})
    cache = _CyclePreferenceCache(loader)
    assert cache.get("t1")["primary_localities"] == ["Bandra"]
    assert cache.get("t2")["primary_localities"] == ["Khar West"]
    assert cache.get("t1")["primary_localities"] == ["Bandra"]
    assert sorted(loader.calls) == ["t1", "t2"]


def test_cache_does_not_outlive_the_cycle():
    loader = _Loader({"t1": {"primary_localities": ["Bandra"]}})
    first = _CyclePreferenceCache(loader)
    first.get("t1")
    second = _CyclePreferenceCache(loader)
    second.get("t1")
    assert loader.calls == ["t1", "t1"]


def test_failed_read_is_not_cached_and_returns_none():
    loader = _Loader({"t1": {"primary_localities": ["Bandra"]}}, fail_for={"t2"})
    cache = _CyclePreferenceCache(loader)
    assert cache.get("t2") is None
    assert cache.get("t2") is None
    assert loader.calls == ["t2", "t2"]


def test_missing_tenant_does_not_leak_another_tenants_preferences():
    loader = _Loader({"t1": {"primary_localities": ["Bandra"]}})
    cache = _CyclePreferenceCache(loader)
    cache.get("t1")
    assert cache.get("t9") is None


def test_gate_decision_is_unchanged(monkeypatch):
    """Same message and same preferences, same verdict, cached or not."""
    preferences = {"primary_localities": ["Bandra", "khar and santacruz"]}
    message = "*3 BHK for sale* Khar West, carpet 1200 sqft"
    direct = extraction_worker.market_scope_skip_reason(message, preferences)
    loader = _Loader({"t1": preferences})
    cache = _CyclePreferenceCache(loader)
    cached = extraction_worker.market_scope_skip_reason(message, cache.get("t1"))
    assert cached == direct


def test_process_lane_uses_the_cache_for_scope(monkeypatch):
    """Every row of one tenant in a cycle costs one preferences read."""
    loader = _Loader({"t1": {"primary_localities": ["Bandra"]}})
    cache = _CyclePreferenceCache(loader)

    rows = [{"id": 900 + i, "tenant_id": "t1", "message": "2 BHK in Andheri West for sale",
             "is_group": True} for i in range(4)]

    class _Storage:
        def get_workspace_market_preferences(self, tenant_id):
            return loader(tenant_id)

        def mark_raw_market_scope_skip(self, raw_id, reason):
            return None

    monkeypatch.setattr(extraction_worker, "_row_is_protocol_event", lambda row: False)
    monkeypatch.setattr(extraction_worker, "_raw_message_from_me", lambda row: False)
    monkeypatch.setattr(extraction_worker, "should_skip", lambda text: None)
    monkeypatch.setattr(extraction_worker, "_quarantine_market_scope_skip",
                        lambda storage, raw_id, reason: None)

    stats = extraction_worker._process_lane(_Storage(), rows, "fast", 0, {}, cache)
    assert stats["skipped"] == 4
    assert stats["skip_reasons"]["outside_market_scope"] == 4
    assert loader.calls == ["t1"]
