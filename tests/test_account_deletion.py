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
    assert all(e[-1] in {"o1", "b1"} for e in r.events if e[0] in {"purge", "delete_org"})   # other org never purged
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


LIVE = {}
for _tok in (pathlib.Path(__file__).parent / "fixtures/live_schema_meta_20261130.txt").read_text().split():
    _p = _tok.split("|")
    if len(_p) == 4:
        LIVE[_p[0]] = _p[1].split(",") if _p[1] else []
ORG_COLS = {"tenant_id", "organization_id", "org_id"}


def test_registry_matches_live_schema_snapshot():
    """Snapshot of production table/column METADATA (no data), read 2026-11-30. Every live table that
    carries an org key is purged or explicitly handled; every registry entry exists live with that column."""
    from account_deletion import BROKER_TABLES
    uncovered = [t for t, c in LIVE.items() if (set(c) & ORG_COLS) and t not in TABLES and t not in EXCLUDED]
    assert not uncovered, f"live org-keyed tables not purged: {uncovered}"
    ghost = [t for t in TABLES if t not in LIVE]
    assert not ghost, f"registry tables that do not exist live (purge would fail forever): {ghost}"
    badcol = [(t, c) for t, cols in TABLES.items() for c in cols if t != "tenant_boundary_review_queue" and c not in LIVE[t]]
    assert not badcol, badcol
    assert all(t in LIVE for t in BROKER_TABLES)
    assert {"raw_messages", "commercial_rent_requirements", "team_members", "org_whatsapp_phone_directory"} <= set(TABLES)


def test_profiles_detached_before_org_delete():
    r = Rec()
    d = r.deps(SOLO, SOLO_MEMBERS)
    d.detach_profiles = lambda o: r.events.append(("detach", o))
    run_account_deletion(d, "DELETE")
    k = kinds(r)
    assert k.index("detach") < k.index("delete_org")


def test_member_joining_mid_deletion_stops_before_org_delete():
    r = Rec()
    d = r.deps(SOLO, SOLO_MEMBERS)
    d.other_active_members = lambda org, uid: 1
    with pytest.raises(DeletionError) as e:
        run_account_deletion(d, "DELETE")
    assert e.value.status == 409 and "delete_org" not in kinds(r) and "delete_auth" not in kinds(r)


def test_second_sweep_runs_before_org_delete_and_failure_there_keeps_login():
    r = Rec()
    calls = {}
    def fail_second(t, org):
        calls[t] = calls.get(t, 0) + 1
        return t == "raw_messages" and calls[t] >= 2
    with pytest.raises(DeletionError) as e:
        run_account_deletion(r.deps(SOLO, SOLO_MEMBERS, purge_fail=fail_second), "DELETE")
    assert e.value.code == "purge_incomplete" and "delete_org" not in kinds(r) and "delete_auth" not in kinds(r)


def test_atomic_path_dry_run_before_billing_and_reset_then_single_atomic_call():
    r = Rec(); d = r.deps(SOLO, SOLO_MEMBERS, conns={"o1": [{"id": 5, "broker_id": "b1"}]},
                          sub={"razorpay_subscription_id": "sub_1", "status": "active"})
    d.atomic_delete = lambda org, b, j, dry: r.events.append(("atomic", org, tuple(b), tuple(j), dry))
    d.device_jids_for = lambda b: (r.events.append(("jids", tuple(b))) or ["j1"])
    run_account_deletion(d, "DELETE")
    k = kinds(r)
    assert k == ["atomic", "cancel", "jids", "reset", "atomic", "delete_profile", "delete_auth"]
    assert r.events[0][-1] is True and r.events[4] == ("atomic", "o1", ("b1",), ("j1",), False)


def test_atomic_dry_run_failure_stops_before_billing_and_reset():
    r = Rec(); d = r.deps(SOLO, SOLO_MEMBERS, conns={"o1": [{"id": 5, "broker_id": "b1"}]},
                          sub={"razorpay_subscription_id": "sub_1", "status": "active"})
    def boom(org, b, j, dry): raise RuntimeError("user_references_remain")
    d.atomic_delete = boom
    with pytest.raises(DeletionError) as e:
        run_account_deletion(d, "DELETE")
    assert e.value.code == "blocked_by_shared_records" and r.events == []


def test_atomic_real_failure_keeps_login():
    r = Rec(); d = r.deps(SOLO, SOLO_MEMBERS, conns={"o1": [{"id": 5, "broker_id": "b1"}]})
    def real(org, b, j, dry):
        if not dry: raise RuntimeError("atomic_failed")
    d.atomic_delete = real
    with pytest.raises(DeletionError) as e:
        run_account_deletion(d, "DELETE")
    assert e.value.code == "purge_incomplete" and "delete_auth" not in kinds(r) and "delete_profile" not in kinds(r)
