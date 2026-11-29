import routers.common as common


class Stub:
    def __init__(self, called): self.called = called
    def get_user_organizations(self, uid): return []
    def is_client_account(self, uid): return False
    def create_organization(self, *a, **k): self.called.append(1); return {"id": "new"}
    def __getattr__(self, n): return lambda *a, **k: self.called.append(n)


def _run(monkeypatch, exists):
    called = []
    monkeypatch.setattr(common, "storage", Stub(called))
    monkeypatch.setattr(common, "_auth_user_exists", lambda uid: exists)
    out = common._resolve_user_organization_id({"id": "u-deleted", "email": "a@b.c", "user_metadata": {}})
    return out, called


def test_deleted_login_with_valid_signed_token_is_not_reprovisioned(monkeypatch):
    out, called = _run(monkeypatch, False)
    assert out is None and called == []


def test_existence_check_fails_closed_on_error(monkeypatch):
    class Boom:
        def get(self, *a, **k): raise RuntimeError("down")
    class C: _http = Boom(); _base_url = "x"
    class S: client = C()
    monkeypatch.setattr(common, "storage", S())
    assert common._auth_user_exists("u1") is False and common._auth_user_exists("") is False
