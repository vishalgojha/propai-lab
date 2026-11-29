import json, pathlib, re, glob
import pytest
from account_deletion import Deps, DeletionError, run_account_deletion, check_fresh_auth, TABLES, EXCLUDED

OWNER = {1}
NOW = 1_800_000_000.0


class Rec:
    def __init__(self, **o):
        self.events, self.o = [], o

    def deps(self, memberships, members_by_org, conns=None, sub=None, cancel_ok=True, reset=None, purge_fail=None):
        ev = self.events
        def purge(t, c, org):
            if purge_fail and purge_fail(t, org):
                raise RuntimeError("fk")
            ev.append(("purge", t, org))
        return Deps(
            user_id="u1", memberships=memberships, members_by_org=members_by_org, owner_role_ids=OWNER,
            connections_by_org=conns or {}, subscription_for_org=lambda org: sub,
            cancel_subscription=lambda sid: (ev.append(("cancel", sid)) or cancel_ok),
            reset_whatsapp=lambda b: (ev.append(("reset", b)) or (reset or {"credentials_deleted": True, "mapping_deleted": True, "whatsapp_unlinked": True})),
            purge_table=purge, delete_org=lambda o: ev.append(("delete_org", o)),
            remove_membership=lambda o, u: ev.append(("remove_membership", o, u)),
            delete_profile=lambda u: ev.append(("delete_profile", u)),
            delete_auth_user=lambda u: ev.append(("delete_auth", u)))


SOLO = [{"organization_id": "o1", "role_id": 1}]
SOLO_MEMBERS = {"o1": [{"user_id": "u1", "role_id": 1}]}


def kinds(rec): return [e[0] for e in rec.events]


def test_requires_typed_delete():
    r = Rec()
    with pytest.raises(DeletionError) as e:
        run_account_deletion(r.deps(SOLO, SOLO_MEMBERS), "delete")
    assert e.value.status == 400 and r.events == []


def test_sole_owner_with_other_members_blocked_nothing_touched():
    r = Rec()
    with pytest.raises(DeletionError) as e:
        run_account_deletion(r.deps(SOLO, {"o1": [{"user_id": "u1", "role_id": 1}, {"user_id": "u2", "role_id": 2}]}), "DELETE")
    assert e.value.status == 409 and e.value.code == "transfer_required" and r.events == []


def test_happy_path_order_and_scope():
    r = Rec()
    mem = SOLO + [{"organization_id": "o2", "role_id": 2}]
    mbo = {**SOLO_MEMBERS, "o2": [{"user_id": "u1", "role_id": 2}, {"user_id": "u9", "role_id": 1}]}
    rec = run_account_deletion(r.deps(mem, mbo, conns={"o1": [{"id": 5, "broker_id": "b1"}]},
                                      sub={"razorpay_subscription_id": "sub_1", "status": "active"}), "DELETE")
    k = kinds(r)
    assert k.index("cancel") < k.index("reset") < k.index("purge") < k.index("delete_org") < k.index("remove_membership") < k.index("delete_profile") < k.index("delete_auth")
    assert all(e[-1] == "o1" for e in r.events if e[0] in {"purge", "delete_org"})   # other org never purged
    assert ("remove_membership", "o2", "u1") in r.events and ("delete_org", "o2") not in r.events
    assert rec["account_deleted"] and rec["whatsapp"][0]["remote_unlink_confirmed"] is True


def test_billing_cancel_failure_aborts_before_anything_destructive():
    r = Rec()
    with pytest.raises(DeletionError) as e:
        run_account_deletion(r.deps(SOLO, SOLO_MEMBERS, sub={"razorpay_subscription_id": "s", "status": "active"}, cancel_ok=False), "DELETE")
    assert e.value.code == "billing_cancel_failed" and kinds(r) == ["cancel"]


def test_whatsapp_reset_unconfirmed_aborts_before_data_deletion():
    r = Rec()
    with pytest.raises(DeletionError) as e:
        run_account_deletion(r.deps(SOLO, SOLO_MEMBERS, conns={"o1": [{"id": 1, "broker_id": "b"}]}, reset={"credentials_deleted": False}), "DELETE")
    assert e.value.code == "whatsapp_unlink_failed" and "purge" not in kinds(r)


def test_remote_unlink_unconfirmed_is_reported_not_hidden():
    r = Rec()
    rec = run_account_deletion(r.deps(SOLO, SOLO_MEMBERS, conns={"o1": [{"id": 1, "broker_id": "b"}]},
                                      reset={"credentials_deleted": True, "mapping_deleted": True, "whatsapp_unlinked": False}), "DELETE")
    assert rec["whatsapp"][0]["remote_unlink_confirmed"] is False


def test_purge_failure_keeps_login_and_org():
    r = Rec()
    first = next(iter(t for t in TABLES if t not in EXCLUDED))
    with pytest.raises(DeletionError) as e:
        run_account_deletion(r.deps(SOLO, SOLO_MEMBERS, purge_fail=lambda t, org: t == first), "DELETE")
    assert e.value.code == "purge_incomplete" and first in e.value.receipt["failed"]
    assert "delete_org" not in kinds(r) and "delete_auth" not in kinds(r)


def test_purge_retries_fk_order_then_succeeds():
    r = Rec(); seen = {"n": 0}
    def fail_once(t, org):
        if t == "raw_messages":
            seen["n"] += 1
            return seen["n"] == 1
        return False
    run_account_deletion(r.deps(SOLO, SOLO_MEMBERS, purge_fail=fail_once), "DELETE")
    assert ("purge", "raw_messages", "o1") in r.events and "delete_auth" in kinds(r)


def test_fresh_auth():
    check_fresh_auth({"amr": [{"method": "password", "timestamp": NOW - 60}]}, now=NOW)
    for bad in ({}, {"amr": []}, {"amr": [{"method": "password", "timestamp": NOW - 4000}]}, {"amr": "x"}):
        with pytest.raises(DeletionError) as e:
            check_fresh_auth(bad, now=NOW)
        assert e.value.code == "reauth_required"


def test_table_registry_has_no_drift_and_covers_raw_messages():
    assert "raw_messages" in TABLES and "organizations" not in EXCLUDED - {"organizations"}
    root = pathlib.Path(__file__).resolve().parents[1]
    found = set()
    for f in glob.glob(str(root / "supabase/migrations/*.sql")):
        s = open(f).read()
        for m in re.finditer(r'create table(?: if not exists)?\s+(?:public\.)?(\w+)\s*\((.*?)\n\s*\);', s, re.S | re.I):
            if re.search(r'^\s*(tenant_id|organization_id)\b', m.group(2), re.M | re.I):
                found.add(m.group(1))
        for m in re.finditer(r'alter table\s+(?:if exists\s+)?(?:only\s+)?(?:public\.)?(\w+)\s+add column(?: if not exists)?\s+(tenant_id|organization_id)\b', s, re.I):
            found.add(m.group(1))
    missing = found - set(TABLES)
    assert not missing, f"new workspace tables not in account_deletion_tables.json: {sorted(missing)}"
