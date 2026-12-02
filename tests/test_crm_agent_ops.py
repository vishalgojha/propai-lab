import pytest
import crm_agent_ops as ops


class Q:
    def __init__(self, rows):
        self.rows, self.f, self.patch = rows, [], None
    def select(self, *_): return self
    def update(self, p): self.patch = p; return self
    def eq(self, k, v): self.f.append((k, v)); return self
    def order(self, *a, **k): return self
    def limit(self, *_): return self
    def execute(self):
        hit = [r for r in self.rows if all(r.get(k) == v for k, v in self.f)]
        if self.patch is not None:
            for r in hit: r.update(self.patch)
        class R: pass
        r = R(); r.data = [dict(x) for x in hit]
        return r


class C:
    def __init__(self, rows): self.rows = rows
    def table(self, _): return Q(self.rows)


def rows():
    return [{"id": 1, "tenant_id": "t1", "notes": "2bhk", "custom_fields": {}, "contact_number": ""},
            {"id": 2, "tenant_id": "t2", "notes": "other", "custom_fields": {}}]


def test_tenant_isolation_and_stage():
    c = C(rows())
    assert [v["id"] for v in ops.list_cards(c, "t1")] == [1]
    with pytest.raises(ops.OpError): ops.update_card(c, "t1", "u", 2, {"stage": "Viewing"}, hold_contact=False)
    out = ops.update_card(c, "t1", "u", 1, {"stage": "Viewing", "follow_up_date": "2026-12-10"}, hold_contact=False)
    assert ops.card_view(out["card"])["stage"] == "Viewing"


def test_share_needs_yes_and_contact_held():
    c = C(rows())
    with pytest.raises(ops.OpError): ops.update_card(c, "t1", "u", 1, {"visibility": "shared"}, hold_contact=False)
    out = ops.update_card(c, "t1", "u", 1, {"contact_number": "9", "raw_text": "new"}, hold_contact=True)
    assert out["held_contact"] == {"contact_number": "9"} and out["card"]["notes"] == "new" and out["card"]["contact_number"] == ""
    with pytest.raises(ops.OpError): ops.update_card(c, "t1", "u", 1, {"stage": "bad"}, hold_contact=False)
