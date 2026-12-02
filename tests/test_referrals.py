import routers.referrals as ref


class Res:
    def __init__(self, data):
        self.data = data


class Q:
    def __init__(self, db, name):
        self.db, self.name = db, name
        self.filters, self.mode, self.payload = [], "select", None

    def select(self, *_a, **_k): return self
    def order(self, *_a, **_k): return self
    def limit(self, *_a, **_k): return self
    def eq(self, k, v): self.filters.append(lambda r: str(r.get(k)) == str(v)); return self
    def neq(self, k, v): self.filters.append(lambda r: str(r.get(k)) != str(v)); return self
    def in_(self, k, vs): self.filters.append(lambda r: r.get(k) in vs); return self
    def like(self, k, pat): self.filters.append(lambda r: str(r.get(k) or "").endswith(pat.lstrip("%"))); return self
    def is_(self, k, v): self.filters.append(lambda r: r.get(k) is None); return self
    def insert(self, row): self.mode, self.payload = "insert", row; return self
    def update(self, row): self.mode, self.payload = "update", row; return self

    def execute(self):
        rows = self.db.tables.setdefault(self.name, [])
        if self.mode == "insert":
            rows.append({"id": f"r{len(rows)}", **self.payload}); return Res([self.payload])
        hit = [r for r in rows if all(f(r) for f in self.filters)]
        if self.mode == "update":
            for r in hit: r.update(self.payload)
        return Res([dict(r) for r in hit])


class DB:
    def __init__(self):
        self.tables = {}
        self.rpc_calls = []

    def table(self, name): return Q(self, name)

    def rpc(self, name, params):
        self.rpc_calls.append((name, params))
        class X:
            def execute(_s): return Res({"granted": True})
        return X()


class Storage:
    def __init__(self, db): self.client = db


def setup(monkeypatch):
    db = DB()
    db.tables["organizations"] = [
        {"id": "A", "owner_user_id": "ua", "owner_phone": "9820000001", "referral_code": "ABCDEFGH"},
        {"id": "B", "owner_user_id": "ub", "owner_phone": None, "referral_code": None},
    ]
    db.tables["org_whatsapp_connections"] = [{"organization_id": "A", "phone_number": "919820000001", "broker_id": "bA"}]
    monkeypatch.setattr(ref, "storage", Storage(db))
    return db


def user(uid, phone, code="ABCDEFGH"):
    return {"id": uid, "user_metadata": {"referral_code": code, "phone": phone}}


def test_valid_signup_is_recorded(monkeypatch):
    db = setup(monkeypatch)
    ref.record_signup_referral(user("ub", "9811111111"), "B")
    r = db.tables["referrals"][0]
    assert r["status"] == "signed_up" and r["referrer_org"] == "A"
    assert db.tables["organizations"][1]["referred_by_org"] == "A"


def test_self_referral_rejected(monkeypatch):
    db = setup(monkeypatch)
    ref.record_signup_referral(user("ua", "9811111111"), "A")
    assert db.tables["referrals"][0]["status"] == "rejected"


def test_referrer_phone_rejected(monkeypatch):
    db = setup(monkeypatch)
    ref.record_signup_referral(user("ub", "+91 98200 00001"), "B")
    assert db.tables["referrals"][0]["reason"] == "same_phone_as_referrer"


def test_duplicate_phone_rejected(monkeypatch):
    db = setup(monkeypatch)
    db.tables["organizations"].append({"id": "C", "owner_user_id": "uc"})
    ref.record_signup_referral(user("ub", "9811111111"), "B")
    ref.record_signup_referral(user("uc", "9811111111"), "C")
    assert [r["status"] for r in db.tables["referrals"]] == ["signed_up", "rejected"]


def test_bad_code_ignored(monkeypatch):
    db = setup(monkeypatch)
    ref.record_signup_referral(user("ub", "9811111111", code="zz'--"), "B")
    ref.record_signup_referral(user("ub", "9811111111", code="NOSUCHCODE"), "B")
    assert "referrals" not in db.tables


def test_reward_on_connect_once(monkeypatch):
    db = setup(monkeypatch)
    db.tables["org_whatsapp_connections"].append({"organization_id": "B", "phone_number": "", "broker_id": "bB"})
    ref.record_signup_referral(user("ub", "9811111111"), "B")
    out = ref.reward_referral_for_broker("bB", "919811111111")
    assert out == {"granted": True}
    assert db.rpc_calls == [("grant_referral_reward", {"p_referred_org": "B"})]


def test_reward_blocked_when_connecting_referrers_number(monkeypatch):
    db = setup(monkeypatch)
    db.tables["org_whatsapp_connections"].append({"organization_id": "B", "phone_number": "", "broker_id": "bB"})
    ref.record_signup_referral(user("ub", "9811111111"), "B")
    ref.reward_referral_for_broker("bB", "919820000001")
    assert db.rpc_calls == [] and db.tables["referrals"][0]["status"] == "rejected"


def test_reward_blocked_when_number_connected_elsewhere(monkeypatch):
    db = setup(monkeypatch)
    db.tables["org_whatsapp_connections"] += [
        {"organization_id": "B", "phone_number": "", "broker_id": "bB"},
        {"organization_id": "Z", "phone_number": "919822222222", "broker_id": "bZ"},
    ]
    ref.record_signup_referral(user("ub", "9811111111"), "B")
    ref.reward_referral_for_broker("bB", "919822222222")
    assert db.rpc_calls == [] and db.tables["referrals"][0]["reason"] == "phone_connected_elsewhere"
