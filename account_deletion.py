"""Authenticated self-service account deletion (orchestration, injectable for tests).

Policy (user-approved 2026-11-30 01:35 IST): immediate permanent deletion of the caller's own
sole-owned workspace(s) and their stored data, no waiting period. Workspaces owned by others are
untouched: only the caller's own membership is removed. A sole owner of a workspace that still has
other active members must transfer ownership first (blocked). Fails closed before any destructive
step if billing cancellation or WhatsApp credential removal cannot be confirmed.
"""
from __future__ import annotations

import json
import pathlib
import time
from dataclasses import dataclass, field
from typing import Callable

from account_deletion_preview import build_deletion_preview

TABLES: dict[str, list[str]] = json.loads((pathlib.Path(__file__).parent / "account_deletion_tables.json").read_text())
# Never purged by the generic workspace purge; handled by an explicit step or not workspace data.
EXCLUDED = {"organizations", "organization_members", "user_profiles", "org_whatsapp_connections", "billing_subscriptions"}
# Live tables keyed only by broker_id (the WhatsApp connection id), purged per connection after the session reset.
BROKER_TABLES = ["whatsapp_webhook_outbox"]  # broker_team_members is keyed by brokers.id, handled in delete_workspace_atomic
FRESH_AUTH_MAX_AGE_S = 300
PURGE_PASSES = 4


class DeletionError(Exception):
    def __init__(self, status: int, code: str, message: str, receipt: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.receipt = status, code, message, receipt or {}


def check_fresh_auth(claims: dict, now: float | None = None, max_age_s: int = FRESH_AUTH_MAX_AGE_S) -> None:
    """Require a recent real sign-in, not a refreshed access token.

    Supabase access tokens carry `amr` entries {method, timestamp} recording when each login method was
    actually used; a token refresh issues a new `iat` but keeps the original amr timestamp (Supabase docs,
    auth-mfa FAQ). So the newest amr timestamp is the sign-in time. Missing/invalid amr fails closed.
    """
    now = time.time() if now is None else now
    stamps = []
    for entry in claims.get("amr") or []:
        if isinstance(entry, dict) and isinstance(entry.get("timestamp"), (int, float)):
            ts = float(entry["timestamp"])
            # Supabase Auth writes amr timestamps as Unix SECONDS (supabase/auth models/sessions.go: claim.UpdatedAt.Unix()).
            # A future (beyond 60 s of clock skew) or non-positive value, e.g. milliseconds, is never accepted as a recent sign-in.
            if 0 < ts <= now + 60:
                stamps.append(ts)
    if not stamps:
        raise DeletionError(403, "reauth_required", "Please sign in again to confirm account deletion.")
    if now - max(stamps) > max_age_s:
        raise DeletionError(403, "reauth_required", "Please sign in again to confirm account deletion.")


@dataclass
class Deps:
    user_id: str
    memberships: list[dict]
    members_by_org: dict[str, list[dict]]
    owner_role_ids: set
    connections_by_org: dict[str, list[dict]]            # org -> [{id, broker_id}]
    subscription_for_org: Callable[[str], dict | None]    # -> {"razorpay_subscription_id","status"} or None
    cancel_subscription: Callable[[str], bool]            # immediate cancel; True when provider confirms cancelled
    reset_whatsapp: Callable[[str], dict]                 # broker_id -> ingestor /reset receipt
    purge_table: Callable[[str, str, str], None]          # (table, column, value); raises on failure
    delete_org: Callable[[str], None]
    remove_membership: Callable[[str, str], None]         # (org_id, user_id)
    delete_profile: Callable[[str], None]
    delete_auth_user: Callable[[str], None]
    # Durable barrier: marks the login 'deletion started' (survives restarts, visible to every worker)
    # BEFORE anything irreversible, so a retry after a partial failure can never get a fresh workspace.
    mark_deletion_started: Callable[[str], None] | None = None
    other_active_members: Callable[[str, str], int] = lambda org, uid: 0  # live re-check (org, caller) -> count
    detach_profiles: Callable[[str], None] = lambda org: None  # user_profiles.tenant_id -> NULL (NO ACTION FK to organizations)
    # Atomic path (needs the additive SQL function delete_workspace_atomic). (org, broker_ids, device_jids, dry_run) -> None;
    # raises DeletionError-compatible RuntimeError(code) on transfer_required / user_references_remain / failure.
    atomic_delete: Callable[[str, list, list, bool], None] | None = None
    device_jids_for: Callable[[list], list] = lambda broker_ids: []
    # Preflight for EVERY user (also member-only): tables whose rows would block the login delete. owned org ids -> [table names]
    precheck_user: Callable[[list], list] | None = None
    # Remove the barrier again; only used when the run aborts before any irreversible step.
    clear_deletion_started: Callable[[str], None] | None = None
    log: list = field(default_factory=list)


def _recheck_members(d: "Deps", org: str, receipt: dict) -> None:
    """Ownership/membership can change after the preview. Never delete a workspace someone else just joined."""
    if d.other_active_members(org, d.user_id) > 0:
        raise DeletionError(409, "transfer_required",
                            "Someone joined this workspace while deleting. Transfer ownership first. Your login was kept.", receipt)


def _done_so_far(receipt: dict) -> str:
    """Honest description of what already happened when a later step fails (external calls are not atomic)."""
    bits = []
    if receipt.get("billing"):
        bits.append("your paid subscription was already cancelled")
    if receipt.get("whatsapp"):
        bits.append("your linked WhatsApp was already removed")
    if receipt.get("workspaces_deleted"):
        bits.append("your workspace data was already deleted")
    if receipt.get("memberships_removed"):
        bits.append("you were already removed from other workspaces")
    return (" Already done: " + "; ".join(bits) + ". Retrying is safe.") if bits else " Nothing was deleted."


def _external(receipt: dict, fn, status: int, code: str, message: str):
    """Run one non-atomic provider call; any exception becomes a structured, honest failure."""
    try:
        return fn()
    except DeletionError:
        raise
    except Exception:
        raise DeletionError(status, code, message + _done_so_far(receipt), receipt) from None


def _atomic_call(d: "Deps", org: str, bids: list, jids: list, dry: bool, receipt: dict) -> None:
    try:
        d.atomic_delete(org, bids, jids, dry)
    except Exception as e:
        m = str(e)
        if "transfer_required" in m:
            raise DeletionError(409, "transfer_required",
                                "Someone is a member of this workspace. Transfer ownership first." + _done_so_far(receipt), receipt)
        if "shared_profiles_unresolved" in m or "unguarded_tables" in m or "function" in m.lower():
            raise DeletionError(503, "deletion_unavailable", "Account deletion is not available right now." + _done_so_far(receipt), receipt)
        if "user_references_remain" in m:
            raise DeletionError(409, "blocked_by_shared_records",
                                "Your account is linked to records in other workspaces that must be handled first." + _done_so_far(receipt), receipt)
        if dry:
            raise DeletionError(500, "preflight_failed", "Could not verify the deletion." + _done_so_far(receipt), receipt)
        raise DeletionError(500, "purge_incomplete", "Workspace deletion did not complete and was rolled back. Your login was kept; retry." + _done_so_far(receipt), receipt)


def run_account_deletion(d: Deps, confirm: str) -> dict:
    if confirm != "DELETE":
        raise DeletionError(400, "confirmation_required", "Type DELETE to confirm.")
    members_by_org = d.members_by_org
    preview = build_deletion_preview(d.user_id, d.memberships, members_by_org, d.owner_role_ids,
                                     {o: len(c) for o, c in d.connections_by_org.items()})
    if preview["blocked_sole_owner_with_members"]:
        raise DeletionError(409, "transfer_required",
                            "Transfer ownership or remove the other members before deleting your account.", preview)
    owned = [e["organization_id"] for e in preview["sole_owner_workspaces_requiring_data_policy"]]
    others = [e["organization_id"] for e in preview["memberships_removed_only"]]
    receipt: dict = {"workspaces_deleted": [], "memberships_removed": [], "whatsapp": [], "billing": [], "failed": []}

    atomic = d.atomic_delete
    if not atomic:  # never downgrade to a non-atomic purge
        raise DeletionError(503, "deletion_unavailable", "Account deletion is not available right now. Nothing was deleted.")
    # 0a. Login-reference preflight for every user, before the barrier and before anything irreversible.
    if not d.precheck_user:
        raise DeletionError(503, "deletion_unavailable", "Account deletion is not available right now. Nothing was deleted.")
    try:
        blockers = d.precheck_user(owned)
    except Exception:
        raise DeletionError(503, "deletion_unavailable", "Account deletion is not available right now. Nothing was deleted.") from None
    if blockers:
        raise DeletionError(409, "blocked_by_shared_records",
                            "Your account is linked to records in other workspaces that must be handled first. Nothing was deleted.")
    if atomic:
        # 0. Dry run of every database check BEFORE anything irreversible (billing cancel, WhatsApp reset).
        for org in owned:
            _atomic_call(d, org, [], [], True, receipt)

    # 0b. Durable barrier before anything irreversible. If it cannot be written, nothing is touched.
    if d.mark_deletion_started:
        _external(receipt, lambda: d.mark_deletion_started(d.user_id), 503, "deletion_unavailable",
                  "Account deletion is not available right now. Nothing was deleted.")
    # 1. Billing first: abort before anything destructive if a live subscription cannot be cancelled.
    earlier_cancel = False  # a subscription already cancelled means an earlier run got past billing: never clear the barrier then
    for org in owned:
        sub = d.subscription_for_org(org)
        if sub and sub.get("status") in {"cancelled", "completed"}:
            earlier_cancel = True
        if sub and sub.get("status") not in {"cancelled", "completed", None}:
            try:
                ok = _external(receipt, lambda: d.cancel_subscription(sub["razorpay_subscription_id"]),
                               502, "billing_cancel_failed", "Could not cancel the paid subscription.")
                if not ok:
                    raise DeletionError(502, "billing_cancel_failed",
                                        "Could not cancel the paid subscription." + _done_so_far(receipt), receipt)
            except DeletionError:
                if not receipt["billing"] and not earlier_cancel and d.clear_deletion_started:
                    try:  # nothing irreversible happened: take the barrier back so the account stays fully usable
                        d.clear_deletion_started(d.user_id)
                    except Exception:
                        pass
                raise
            receipt["billing"].append({"organization_id": org, "cancelled": True})
    jids_by_org: dict = {}
    if atomic:  # device JIDs must be read BEFORE /reset, which deletes the broker->device mapping
        for org in owned:
            jids_by_org[org] = _external(receipt, lambda: d.device_jids_for([c["broker_id"] for c in d.connections_by_org.get(org, []) if c.get("broker_id")]),
                                         500, "preflight_failed", "Could not look up your linked WhatsApp device.")
    # 2. WhatsApp: /reset (remote logout + credential deletion), NOT /disconnect (stop only, keeps credentials).
    for org in owned:
        for conn in d.connections_by_org.get(org, []):
            r = _external(receipt, lambda: d.reset_whatsapp(conn["broker_id"]),
                          502, "whatsapp_unlink_failed", "Could not remove the linked WhatsApp session.") or {}
            if not (r.get("credentials_deleted") and r.get("mapping_deleted")):
                raise DeletionError(502, "whatsapp_unlink_failed",
                                    "Could not remove the linked WhatsApp session." + _done_so_far(receipt), receipt)
            receipt["whatsapp"].append({"organization_id": org, "broker_id": conn["broker_id"],
                                        "remote_unlink_confirmed": bool(r.get("whatsapp_unlinked"))})
    # 3. Workspace data, then workspace. Idempotent; retries tables that fail (FK order unknown).
    if atomic:
        for org in owned:
            bids = [c["broker_id"] for c in d.connections_by_org.get(org, []) if c.get("broker_id")]
            _atomic_call(d, org, bids, jids_by_org.get(org, []), False, receipt)
            receipt["workspaces_deleted"].append(org)
    # 4. Membership in workspaces owned by others: only the caller's own row.
    for org in others:
        _external(receipt, lambda: d.remove_membership(org, d.user_id), 500, "membership_removal_failed",
                  "Could not remove you from another workspace.")
        receipt["memberships_removed"].append(org)
    # 5. Profile and login last, so any earlier failure leaves the account usable for a retry.
    _external(receipt, lambda: d.delete_profile(d.user_id), 500, "profile_delete_failed", "Could not remove your profile.")
    _external(receipt, lambda: d.delete_auth_user(d.user_id), 502, "login_removal_failed",
              "Your data was removed but deleting your sign-in failed. Sign in again and retry; only the sign-in is left.")
    receipt["account_deleted"] = True
    return receipt
