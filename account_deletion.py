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
            stamps.append(float(entry["timestamp"]))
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
    other_active_members: Callable[[str, str], int] = lambda org, uid: 0  # live re-check (org, caller) -> count
    detach_profiles: Callable[[str], None] = lambda org: None  # user_profiles.tenant_id -> NULL (NO ACTION FK to organizations)
    # Atomic path (needs the additive SQL function delete_workspace_atomic). (org, broker_ids, device_jids, dry_run) -> None;
    # raises DeletionError-compatible RuntimeError(code) on transfer_required / user_references_remain / failure.
    atomic_delete: Callable[[str, list, list, bool], None] | None = None
    device_jids_for: Callable[[list], list] = lambda broker_ids: []
    log: list = field(default_factory=list)


def _recheck_members(d: "Deps", org: str, receipt: dict) -> None:
    """Ownership/membership can change after the preview. Never delete a workspace someone else just joined."""
    if d.other_active_members(org, d.user_id) > 0:
        raise DeletionError(409, "transfer_required",
                            "Someone joined this workspace while deleting. Transfer ownership first. Your login was kept.", receipt)


def _atomic_call(d: "Deps", org: str, bids: list, jids: list, dry: bool, receipt: dict) -> None:
    try:
        d.atomic_delete(org, bids, jids, dry)
    except RuntimeError as e:
        m = str(e)
        if "transfer_required" in m:
            raise DeletionError(409, "transfer_required",
                                "Someone is a member of this workspace. Transfer ownership first. Nothing was deleted.", receipt)
        if "user_references_remain" in m:
            raise DeletionError(409, "blocked_by_shared_records",
                                "Your account is linked to records in other workspaces that must be handled first. Nothing was deleted.", receipt)
        if dry:
            raise DeletionError(500, "preflight_failed", "Could not verify the deletion. Nothing was deleted.", receipt)
        raise DeletionError(500, "purge_incomplete", "Workspace deletion did not complete and was rolled back. Your login was kept; retry.", receipt)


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
    if atomic:
        # 0. Dry run of every database check BEFORE anything irreversible (billing cancel, WhatsApp reset).
        for org in owned:
            _atomic_call(d, org, [], [], True, receipt)

    # 1. Billing first: abort before anything destructive if a live subscription cannot be cancelled.
    for org in owned:
        sub = d.subscription_for_org(org)
        if sub and sub.get("status") not in {"cancelled", "completed", None}:
            if not d.cancel_subscription(sub["razorpay_subscription_id"]):
                raise DeletionError(502, "billing_cancel_failed",
                                    "Could not cancel the paid subscription. Nothing was deleted.", receipt)
            receipt["billing"].append({"organization_id": org, "cancelled": True})
    jids_by_org: dict = {}
    if atomic:  # device JIDs must be read BEFORE /reset, which deletes the broker->device mapping
        for org in owned:
            jids_by_org[org] = d.device_jids_for([c["broker_id"] for c in d.connections_by_org.get(org, []) if c.get("broker_id")])
    # 2. WhatsApp: /reset (remote logout + credential deletion), NOT /disconnect (stop only, keeps credentials).
    for org in owned:
        for conn in d.connections_by_org.get(org, []):
            r = d.reset_whatsapp(conn["broker_id"])
            if not (r.get("credentials_deleted") and r.get("mapping_deleted")):
                raise DeletionError(502, "whatsapp_unlink_failed",
                                    "Could not remove the linked WhatsApp session. Nothing was deleted.", receipt)
            receipt["whatsapp"].append({"organization_id": org, "broker_id": conn["broker_id"],
                                        "remote_unlink_confirmed": bool(r.get("whatsapp_unlinked"))})
    # 3. Workspace data, then workspace. Idempotent; retries tables that fail (FK order unknown).
    if atomic:
        for org in owned:
            bids = [c["broker_id"] for c in d.connections_by_org.get(org, []) if c.get("broker_id")]
            _atomic_call(d, org, bids, jids_by_org.get(org, []), False, receipt)
            receipt["workspaces_deleted"].append(org)
    for org in ([] if atomic else owned):
        pending = [(t, col) for t, cols in TABLES.items() if t not in EXCLUDED for col in cols]
        for _ in range(PURGE_PASSES):
            still = []
            for table, col in pending:
                try:
                    d.purge_table(table, col, org)
                except Exception:
                    still.append((table, col))
            if len(still) == len(pending) and still:
                pending = still
                break
            pending = still
            if not pending:
                break
        if pending:
            receipt["failed"] = [t for t, _ in pending]
            raise DeletionError(500, "purge_incomplete",
                                "Some workspace data could not be deleted. Your login was kept; retry.", receipt)
        _recheck_members(d, org, receipt)
        for conn in d.connections_by_org.get(org, []):
            for table in BROKER_TABLES:
                d.purge_table(table, "broker_id", conn["broker_id"])
        for table in ("org_whatsapp_connections", "billing_subscriptions"):
            d.purge_table(table, "organization_id", org)
        # Second sweep: rows written by in-flight ingestion between the first sweep and now.
        for table, col in [(t, c) for t, cols in TABLES.items() if t not in EXCLUDED for c in cols]:
            try:
                d.purge_table(table, col, org)
            except Exception:
                receipt["failed"] = [table]
                raise DeletionError(500, "purge_incomplete",
                                    "Some workspace data could not be deleted. Your login was kept; retry.", receipt)
        _recheck_members(d, org, receipt)
        d.detach_profiles(org)  # profiles.tenant_id is a NO ACTION FK: it would block the org delete
        d.delete_org(org)
        receipt["workspaces_deleted"].append(org)
    # 4. Membership in workspaces owned by others: only the caller's own row.
    for org in others:
        d.remove_membership(org, d.user_id)
        receipt["memberships_removed"].append(org)
    # 5. Profile and login last, so any earlier failure leaves the account usable for a retry.
    d.delete_profile(d.user_id)
    d.delete_auth_user(d.user_id)
    receipt["account_deleted"] = True
    return receipt
