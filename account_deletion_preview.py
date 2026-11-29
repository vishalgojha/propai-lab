"""Read-only account self-deletion preview (no writes, self scope only)."""
from __future__ import annotations


def build_deletion_preview(user_id: str, memberships: list[dict], members_by_org: dict[str, list[dict]],
                           owner_role_ids: set, connections_by_org: dict[str, int]) -> dict:
    """Classify the caller's own memberships. Pure function: takes data, returns counts only.

    memberships: caller's active organization_members rows.
    members_by_org: active member rows per org id (to find other owners / members).
    """
    sole_owner_blocked, sole_owner_alone, other_orgs = [], [], []
    for m in memberships:
        org = str(m.get("organization_id"))
        is_owner = m.get("role_id") in owner_role_ids
        members = [x for x in members_by_org.get(org, []) if str(x.get("user_id")) != str(user_id)]
        other_owners = [x for x in members if x.get("role_id") in owner_role_ids]
        entry = {"organization_id": org, "linked_whatsapp_numbers": int(connections_by_org.get(org, 0)),
                 "other_active_members": len(members)}
        if not is_owner:
            other_orgs.append(entry)  # only the caller's membership would be removed
        elif other_owners:
            other_orgs.append({**entry, "note": "other owners exist; only your membership is removed"})
        elif members:
            sole_owner_blocked.append(entry)  # must transfer ownership or remove members first
        else:
            sole_owner_alone.append(entry)  # workspace data disposition needs an approved policy
    return {
        "user_id": str(user_id),
        "can_delete_now": not sole_owner_blocked,
        "blocked_sole_owner_with_members": sole_owner_blocked,
        "sole_owner_workspaces_requiring_data_policy": sole_owner_alone,
        "memberships_removed_only": other_orgs,
        "writes_performed": 0,
    }
