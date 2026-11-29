from account_deletion_preview import build_deletion_preview

OWNER = {1}


def test_sole_owner_with_members_is_blocked():
    m = [{"organization_id": "o1", "role_id": 1}]
    r = build_deletion_preview("u1", m, {"o1": [{"user_id": "u1", "role_id": 1}, {"user_id": "u2", "role_id": 2}]}, OWNER, {"o1": 2})
    assert not r["can_delete_now"] and r["blocked_sole_owner_with_members"][0]["other_active_members"] == 1


def test_member_of_other_org_only_membership_removed():
    m = [{"organization_id": "o2", "role_id": 2}]
    r = build_deletion_preview("u1", m, {"o2": [{"user_id": "u1", "role_id": 2}, {"user_id": "u9", "role_id": 1}]}, OWNER, {})
    assert r["can_delete_now"] and len(r["memberships_removed_only"]) == 1 and not r["sole_owner_workspaces_requiring_data_policy"]


def test_solo_owner_needs_data_policy_and_other_owner_case():
    m = [{"organization_id": "o3", "role_id": 1}, {"organization_id": "o4", "role_id": 1}]
    r = build_deletion_preview("u1", m, {"o3": [{"user_id": "u1", "role_id": 1}],
                                         "o4": [{"user_id": "u1", "role_id": 1}, {"user_id": "u5", "role_id": 1}]}, OWNER, {"o3": 1})
    assert r["sole_owner_workspaces_requiring_data_policy"][0]["linked_whatsapp_numbers"] == 1
    assert r["memberships_removed_only"][0]["organization_id"] == "o4" and r["writes_performed"] == 0
