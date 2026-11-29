from types import SimpleNamespace
import pytest
import semantic_embeddings as se


def test_pad_vector_normalises_and_pads():
    v = se.pad_vector([3.0, 4.0], 4)
    assert v == [0.6, 0.8, 0.0, 0.0]
    with pytest.raises(ValueError):
        se.pad_vector([1.0] * 5, 4)
    with pytest.raises(ValueError):
        se.pad_vector([0.0, 0.0], 4)


def test_token_bound_is_bytes_based():
    assert se.token_upper_bound(["हिंदी"], "search_query") == len((se.SARVAM_QUERY_PREFIX + "हिंदी").encode()) + 4


class Rpc:
    def __init__(self, result): self.result, self.calls = result, []
    def rpc(self, name, params):
        self.calls.append((name, params))
        if isinstance(self.result, Exception) and name.startswith("reserve"): raise self.result
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=self.result if name.startswith("reserve") else None))


def sarvam_client():
    c = se.EmbeddingClient.__new__(se.EmbeddingClient)
    c.config = SimpleNamespace(base_url="https://api.sarvam.ai/v2", model="m", api_key="k", dimensions=1024, timeout_seconds=5)
    c.last_usage_tokens = None
    c.embed = lambda texts, *, input_type: (_ for _ in ()).throw(AssertionError("provider must not be called"))
    return c


def test_no_grant_env_fails_closed(monkeypatch):
    monkeypatch.delenv("SEMANTIC_BUDGET_GRANT", raising=False)
    with pytest.raises(se.BudgetExhausted):
        se.budgeted_embed(Rpc(1), sarvam_client(), ["x"], input_type="search_query")


def test_ceiling_reached_blocks_provider_call(monkeypatch):
    monkeypatch.setenv("SEMANTIC_BUDGET_GRANT", "g")
    with pytest.raises(se.BudgetExhausted):
        se.budgeted_embed(Rpc(None), sarvam_client(), ["x"], input_type="search_query")


def test_rpc_error_blocks_provider_call(monkeypatch):
    monkeypatch.setenv("SEMANTIC_BUDGET_GRANT", "g")
    with pytest.raises(se.BudgetExhausted):
        se.budgeted_embed(Rpc(RuntimeError("down")), sarvam_client(), ["x"], input_type="search_query")


def test_success_reserves_then_settles(monkeypatch):
    monkeypatch.setenv("SEMANTIC_BUDGET_GRANT", "g")
    rpc = Rpc(7); c = sarvam_client()
    def ok(texts, *, input_type): c.last_usage_tokens = 11; return [[1.0] * 1024]
    c.embed = ok
    assert se.budgeted_embed(rpc, c, ["x"], input_type="search_query") == [[1.0] * 1024]
    assert [n for n, _ in rpc.calls] == ["reserve_embedding_budget", "settle_embedding_budget"]
    assert rpc.calls[1][1] == {"p_grant": "g", "p_reservation": 7, "p_actual_tokens": 11}


def test_provider_failure_leaves_reservation_counted(monkeypatch):
    monkeypatch.setenv("SEMANTIC_BUDGET_GRANT", "g")
    rpc = Rpc(7); c = sarvam_client()
    c.embed = lambda texts, *, input_type: (_ for _ in ()).throw(TimeoutError())
    with pytest.raises(TimeoutError):
        se.budgeted_embed(rpc, c, ["x"], input_type="search_query")
    assert [n for n, _ in rpc.calls] == ["reserve_embedding_budget"]


def _worker():
    w = se.SemanticIndexWorker.__new__(se.SemanticIndexWorker)
    w.client = sarvam_client()
    return w


def test_unset_allowlist_pauses_safely(monkeypatch):
    monkeypatch.delenv("SEMANTIC_ALLOWED_TENANT_IDS", raising=False)
    w = _worker()
    assert w._scope() == ()          # no exception, no fetch
    assert w._fetch_jobs() == []


def test_entity_types_cannot_be_widened_by_env(monkeypatch):
    monkeypatch.setenv("SEMANTIC_ALLOWED_TENANT_IDS", "t1")
    monkeypatch.setenv("SEMANTIC_ALLOWED_ENTITY_TYPES", "listing,requirement,raw_message")
    assert _worker()._scope() == (["t1"], ["raw_message"])


def test_semantic_search_without_tenant_fails_closed():
    class Boom:
        def __getattr__(self, n): raise AssertionError("must not touch storage or provider")
    assert se.semantic_search(Boom(), "q", entity_types=["raw_message"], tenant_id=None) == []
    assert se.semantic_search(Boom(), "q", tenant_id="") == []


def test_invalid_usage_never_calls_settle(monkeypatch):
    monkeypatch.setenv("SEMANTIC_BUDGET_GRANT", "g")
    for bad in (None, -1, float("nan"), float("inf"), 1.5, True, "5"):
        rpc = Rpc(7)
        se.settle_budget(rpc, 7, bad)
        assert rpc.calls == [], bad
    rpc = Rpc(7); se.settle_budget(rpc, 7, 0)  # zero is valid, distinct from missing
    assert rpc.calls[0][1]["p_actual_tokens"] == 0


def test_halted_settle_stops_the_caller(monkeypatch):
    monkeypatch.setenv("SEMANTIC_BUDGET_GRANT", "g")
    class Halt(Rpc):
        def rpc(self, name, params):
            self.calls.append((name, params))
            return SimpleNamespace(execute=lambda: SimpleNamespace(data=7 if name.startswith("reserve") else "halted"))
    c = sarvam_client()
    def ok(texts, *, input_type): c.last_usage_tokens = 10**6; return [[1.0] * 1024]
    c.embed = ok
    with pytest.raises(se.BudgetExhausted):
        se.budgeted_embed(Halt(7), c, ["x"], input_type="search_query")


def test_overlong_input_is_rejected_before_reservation(monkeypatch):
    monkeypatch.setenv("SEMANTIC_BUDGET_GRANT", "g")
    rpc = Rpc(7)
    with pytest.raises(se.InputTooLong):
        se.budgeted_embed(rpc, sarvam_client(), ["word " * 7000], input_type="search_document")
    with pytest.raises(se.InputTooLong):
        se.budgeted_embed(rpc, sarvam_client(), ["\u0905" * 60000], input_type="search_document")
    assert rpc.calls == []
    assert se.token_upper_bound(["x"], "search_document") == len((se.SARVAM_DOCUMENT_PREFIX + "x").encode()) + 4  # prefix overhead counted


class FakeQuery:
    def __init__(self, jobs, log): self.jobs, self.log, self.cur = jobs, log, 0
    def __getattr__(self, name):
        def f(*a, **k):
            if name == "gt": self.cur = a[1]
            if name in ("update", "upsert", "delete", "insert"): self.log.append(name)
            return self
        return f
    def execute(self):
        rows = [j for j in self.jobs if j["id"] > self.cur][:2]
        return SimpleNamespace(data=rows)


class FakeStorage:
    def __init__(self, jobs, public_ids):
        self.log, self.jobs, self.public = [], jobs, public_ids
        outer = self
        class C:
            def table(self, _n): return FakeQuery(outer.jobs, outer.log)
            def rpc(self, name, params):
                outer.log.append(("rpc", name))
                return SimpleNamespace(execute=lambda: SimpleNamespace(data=params["p_raw_message_id"] in outer.public))
        self.client = C()


def test_scoped_selection_skips_excluded_jobs_without_writing(monkeypatch):
    monkeypatch.setenv("SEMANTIC_ALLOWED_TENANT_IDS", "t1")
    jobs = [{"id": i, "source_id": i, "entity_type": "raw_message"} for i in range(1, 7)]
    w = _worker(); w.batch_size = 2; w.max_attempts = 3
    w.storage = FakeStorage(jobs, public_ids={2, 5})
    got = w._fetch_jobs()
    assert [j["source_id"] for j in got] == [2, 5]
    assert not [x for x in w.storage.log if x in ("update", "upsert", "delete", "insert")]  # excluded jobs never written


def test_sarvam_payload_is_message_text_only():
    row = {"message": "3bhk bandra 2.5cr call 9820012345 Rohan", "group_name": "SECRET GROUP", "sender": "Some Broker",
           "message_type": "text", "raw_payload": {"data": {"conversationName": "SECRET GROUP"}}}
    out = se.sarvam_message_text(row)
    assert "SECRET GROUP" not in out and "Some Broker" not in out and "text" != out
    assert "3bhk bandra 2.5cr" in out and "Rohan" in out and "9820012345" not in out
    assert se.sarvam_message_text({"message": None}) == ""
