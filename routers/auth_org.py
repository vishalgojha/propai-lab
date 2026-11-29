"""Auth, org, and profile routes."""
import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from routers.common import (
    storage,
    require_user,
    get_current_user,
    get_tenant_context,
    _resolve_active_organization_id,
    _require_org_permission,
)

router = APIRouter(tags=["auth"])
logger = logging.getLogger(__name__)

# Placeholders set by app.py at startup
_first_ingestor_response = None
_ingestor_urls = None
_ingestor_auth_headers = None


class ProfileUpdate(BaseModel):
    first_name: str
    last_name: str = ""
    email: str = ""
    city: str = ""


class SoundPreferencesUpdate(BaseModel):
    whatsapp: str = "chime"
    groups: str = "pop"
    connection: str = "bell"
    leads: str = "soft-ding"


_SOUND_IDS = {"default", "chime", "pop", "ding", "bell", "soft-ding", "soft-alert"}


def _ensure_org_access(org_id: str, user: dict) -> None:
    if (
        org_id
        and str(org_id) != str(_resolve_active_organization_id(user, org_id))
        and not storage.is_super_admin(user["id"])
    ):
        raise HTTPException(404, "Organization not found")


# ── Profile ──────────────────────────────────────────────────────────


@router.get("/api/profile")
async def get_profile(user: dict = Depends(require_user), tenant_id: str | None = Depends(get_tenant_context)):
    try:
        profile = await asyncio.to_thread(
            storage.get_user_profile,
            auth_user_id=user.get("id", ""),
            tenant_id=tenant_id,
        )
        return profile or {}
    except Exception as exc:
        # Profile data is optional.  Keep a transient Supabase failure from
        # breaking the authenticated shell and hiding admin navigation.
        logger.error("Could not load profile for user %s: %s", user.get("id"), exc)
        return {}


@router.post("/api/profile")
async def save_profile(body: ProfileUpdate, user: dict = Depends(require_user), tenant_id: str | None = Depends(get_tenant_context)):
    phone = user.get("phone", "")
    # Login email belongs to Supabase Auth. Never accept it as a mutable
    # profile field: changing only user_profiles.email would break the
    # email-based team-member and permission lookup paths.
    profile_data = body.model_dump()
    profile_data["email"] = user.get("email", "")
    profile = storage.save_user_profile(phone, profile_data, auth_user_id=user.get("id", ""), tenant_id=tenant_id)
    if not profile:
        raise HTTPException(500, "Profile could not be saved")
    return profile


@router.get("/api/profile/sounds")
async def get_sound_preferences(user: dict = Depends(require_user), tenant_id: str | None = Depends(get_tenant_context)):
    preferences = storage.get_sound_preferences(user.get("id", ""), tenant_id=tenant_id)
    return {"whatsapp": preferences.get("whatsapp", "chime"), "groups": preferences.get("groups", "pop"), "connection": preferences.get("connection", "bell"), "leads": preferences.get("leads", "soft-ding")}


@router.put("/api/profile/sounds")
async def save_sound_preferences(body: SoundPreferencesUpdate, user: dict = Depends(require_user), tenant_id: str | None = Depends(get_tenant_context)):
    preferences = body.model_dump()
    invalid = {value for value in preferences.values() if value not in _SOUND_IDS}
    if invalid:
        raise HTTPException(422, f"Unsupported sound: {sorted(invalid)[0]}")
    saved = storage.save_sound_preferences(
        user.get("id", ""), user.get("phone", ""), preferences, tenant_id=tenant_id
    )
    return {"whatsapp": saved.get("whatsapp", "chime"), "groups": saved.get("groups", "pop"), "connection": saved.get("connection", "bell"), "leads": saved.get("leads", "soft-ding")}


@router.get("/api/profile-picture/{jid:path}")
async def get_profile_picture(jid: str, broker_id: str = "", user: dict = Depends(require_user), tenant_id: str | None = Depends(get_tenant_context)):
    """Proxy profile picture URL from the WhatsApp ingestor.  Caches in user_profiles."""
    jid = jid.strip()
    if not jid:
        raise HTTPException(400, "jid is required")

    cached = storage.get_profile_photo(jid, tenant_id=tenant_id) if hasattr(storage, "get_profile_photo") else None
    if cached and cached.get("profile_photo_url") and cached.get("profile_photo_fetched_at"):
        try:
            fetched_at = datetime.fromisoformat(str(cached["profile_photo_fetched_at"]))
            if (datetime.now(timezone.utc) - fetched_at).total_seconds() < 6 * 3600:
                return {"ok": True, "url": cached["profile_photo_url"], "jid": jid, "cached": True}
        except Exception:
            pass

    broker_param = f"&broker_id={broker_id}" if broker_id else ""
    existing_param = f"&existing_id={cached['profile_photo_id']}" if cached and cached.get("profile_photo_id") else ""
    _, resp = await _first_ingestor_response(
        "GET",
        f"/profile-picture?jid={jid}{broker_param}{existing_param}",
        timeout=8,
    )
    if resp is None or resp.status_code >= 400:
        if resp is not None and resp.status_code == 404:
            return {"ok": True, "url": "", "jid": jid, "note": "no_profile_picture"}
        raise HTTPException(502, "Profile picture fetch failed")

    try:
        data = resp.json()
    except Exception:
        raise HTTPException(502, "Invalid response from WhatsApp service")

    if not data.get("ok"):
        raise HTTPException(502, data.get("error", "Profile picture fetch failed"))

    if data.get("unchanged"):
        return {"ok": True, "url": cached["profile_photo_url"] if cached else "", "jid": jid, "cached": True}

    pic_url = data.get("url", "")
    pic_id = data.get("id", "")
    if pic_url:
        storage.update_profile_photo(jid, pic_url, pic_id, tenant_id=tenant_id) if hasattr(storage, "update_profile_photo") else None

    return {"ok": True, "url": pic_url, "jid": jid, "id": pic_id}


# ── Auth / Me ────────────────────────────────────────────────────────


@router.get("/api/auth/me")
async def auth_me(
    user: dict | None = Depends(get_current_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    if not user:
        return {"authenticated": False}
    try:
        orgs = await asyncio.to_thread(storage.get_user_organizations, user["id"])
    except Exception as exc:
        logger.error("Could not load organizations for auth/me user %s: %s", user.get("id"), exc)
        orgs = []
    try:
        is_super_admin = await asyncio.to_thread(storage.is_super_admin, user["id"])
        role_check_available = True
    except Exception as exc:
        logger.error("Could not check super-admin status for user %s: %s", user.get("id"), exc)
        # Do not turn a transient database timeout into a false permission
        # result. The dashboard retains an already-verified platform role and
        # retries on the next auth refresh.
        is_super_admin = None
        role_check_available = False
    return {
        "authenticated": True,
        "user": user,
        "organizations": orgs,
        "active_tenant": tenant_id,
        "is_super_admin": is_super_admin,
        "role_check_available": role_check_available,
    }


# ── Organizations ────────────────────────────────────────────────────


@router.get("/api/orgs")
async def list_organizations(
    limit: int = 100, offset: int = 0,
    user: dict | None = Depends(get_current_user),
):
    if user and storage.is_super_admin(user["id"]):
        return storage.list_organizations(limit, offset)
    if not user:
        raise HTTPException(401, "Authentication required")
    return storage.get_user_organizations(user["id"])


@router.get("/api/orgs/current")
async def current_organization(
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    if not tenant_id:
        raise HTTPException(404, "No organization found")
    org = storage.get_organization(tenant_id)
    if org:
        return org
    orgs = storage.get_user_organizations(user["id"])
    if not orgs:
        raise HTTPException(404, "No organization found")
    return orgs[0]


@router.get("/api/orgs/{org_id}")
async def get_organization(org_id: str, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    org = storage.get_organization(org_id)
    if not org:
        raise HTTPException(404, "Organization not found")
    return org


@router.patch("/api/orgs/{org_id}")
async def update_organization(org_id: str, body: dict, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    await _require_org_permission(user, org_id, "manage_workspace")
    allowed = {"name", "is_active"}
    updates = {k: v for k, v in body.items() if k in allowed}
    if not updates:
        raise HTTPException(400, "No valid fields to update")
    ok = storage.update_organization(org_id, **updates)
    if not ok:
        raise HTTPException(404, "Organization not found")
    return {"ok": True}


@router.get("/api/orgs/{org_id}/members")
async def list_members(org_id: str, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    return storage.list_organization_members(org_id)


@router.post("/api/orgs/{org_id}/members")
async def add_member(org_id: str, body: dict, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    await _require_org_permission(user, org_id, "manage_users")
    user_id = body.get("user_id")
    role_id = body.get("role_id")
    if not user_id:
        raise HTTPException(400, "user_id is required")
    result = storage.add_organization_member(org_id, user_id, role_id)
    if not result:
        raise HTTPException(400, "Failed to add member")
    return result


@router.delete("/api/orgs/{org_id}/members/{user_id}")
async def remove_member(org_id: str, user_id: str, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    await _require_org_permission(user, org_id, "manage_users")
    ok = storage.remove_organization_member(org_id, user_id)
    if not ok:
        raise HTTPException(404, "Member not found")
    return {"ok": True}


@router.patch("/api/orgs/{org_id}/members/{user_id}/role")
async def update_member_role(org_id: str, user_id: str, body: dict, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    await _require_org_permission(user, org_id, "manage_roles")
    role_id = body.get("role_id")
    if not role_id:
        raise HTTPException(400, "role_id is required")
    ok = storage.update_member_role(org_id, user_id, role_id)
    if not ok:
        raise HTTPException(404, "Member not found")
    return {"ok": True}


@router.get("/api/orgs/{org_id}/roles")
async def list_org_roles(org_id: str, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    system_roles = storage.list_roles(org_id=None)
    org_roles = storage.list_roles(org_id=org_id)
    return {"system_roles": system_roles, "org_roles": org_roles}


@router.post("/api/orgs/{org_id}/roles")
async def create_org_role(org_id: str, body: dict, user: dict = Depends(require_user)):
    _ensure_org_access(org_id, user)
    await _require_org_permission(user, org_id, "manage_roles")
    name = body.get("name")
    slug = body.get("slug")
    if not name or not slug:
        raise HTTPException(400, "name and slug are required")
    result = storage.create_role(org_id, name, slug, body.get("description", ""))
    if not result:
        raise HTTPException(400, "Failed to create role")
    return result


@router.get("/api/orgs/{org_id}/whatsapp")
async def list_org_whatsapp(org_id: str, user: dict = Depends(require_user)):
    active_org_id = _resolve_active_organization_id(user, org_id)
    if org_id and str(org_id) != str(active_org_id) and not storage.is_super_admin(user["id"]):
        raise HTTPException(404, "Organization not found")
    org_id = active_org_id
    return storage.list_org_whatsapp_connections(org_id)


@router.post("/api/orgs/{org_id}/whatsapp")
async def add_org_whatsapp(org_id: str, body: dict, user: dict = Depends(require_user)):
    phone = body.get("phone_number")
    if not phone:
        raise HTTPException(400, "phone_number is required")
    if not org_id or not storage.get_organization(org_id):
        org_id = _resolve_active_organization_id(user, org_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    count = storage.count_org_phones(org_id)
    if count >= 3:
        raise HTTPException(400, "Maximum 3 phones per organization")
    import uuid as _uuid
    broker_id = f"phone-{_uuid.uuid4().hex[:12]}"
    result = storage.add_org_whatsapp_connection(org_id, phone, body.get("instance_name", ""), broker_id)
    if not result:
        raise HTTPException(400, "Failed to add WhatsApp connection")
    async with httpx.AsyncClient(timeout=10) as client:
        for base_url in _ingestor_urls():
            try:
                resp = await client.post(
                    f"{base_url}/connect?broker_id={broker_id}", headers=_ingestor_auth_headers()
                )
                if resp.status_code == 200:
                    break
            except httpx.RequestError:
                continue
    return result


@router.get("/api/account/deletion-preview")
async def account_deletion_preview(user: dict = Depends(require_user)):
    """Read-only. Acts only on the authenticated caller; no id parameter."""
    from account_deletion_preview import build_deletion_preview

    def _load():
        uid = user["id"]
        rows = storage.client.table("organization_members").select("organization_id,user_id,role_id") \
            .eq("user_id", uid).eq("is_active", True).execute().data or []
        owner = storage.get_system_role("owner") or {}
        members_by_org, conns = {}, {}
        for r in rows:
            oid = str(r["organization_id"])
            members_by_org[oid] = storage.client.table("organization_members").select("user_id,role_id") \
                .eq("organization_id", oid).eq("is_active", True).execute().data or []
            conns[oid] = len(storage.list_org_whatsapp_connections(oid))
        return build_deletion_preview(uid, rows, members_by_org, {owner.get("id")} - {None}, conns)

    return await asyncio.to_thread(_load)


class DeleteAccountRequest(BaseModel):
    confirm: str = ""


def _build_account_deletion_deps(user_id: str):
    """Real dependencies for account_deletion.run_account_deletion. Acts only on user_id."""
    from account_deletion import Deps, TABLES

    c = storage.client
    owner = storage.get_system_role("owner") or {}
    rows = c.table("organization_members").select("organization_id,user_id,role_id") \
        .eq("user_id", user_id).eq("is_active", True).execute().data or []
    members_by_org, conns = {}, {}
    for r in rows:
        oid = str(r["organization_id"])
        members_by_org[oid] = c.table("organization_members").select("user_id,role_id") \
            .eq("organization_id", oid).eq("is_active", True).execute().data or []
        conns[oid] = [{"id": x.get("id"), "broker_id": x.get("broker_id")}
                      for x in storage.list_org_whatsapp_connections(oid)]

    def subscription_for_org(org):
        res = c.table("billing_subscriptions").select("razorpay_subscription_id,status") \
            .eq("organization_id", org).limit(1).execute().data or []
        return res[0] if res and res[0].get("razorpay_subscription_id") else None

    def cancel_subscription(sub_id):
        # Razorpay docs: POST /v1/subscriptions/:id/cancel with cancel_at_cycle_end=false cancels immediately and
        # the status becomes `cancelled` (cannot be reactivated). The docs do not mention refunds: none is promised.
        from routers.billing import _config
        key_id, key_secret = _config()
        r = httpx.post(f"https://api.razorpay.com/v1/subscriptions/{sub_id}/cancel",
                       auth=(key_id, key_secret), json={"cancel_at_cycle_end": False}, timeout=20)
        if r.status_code == 200:
            return True
        # A retry after an earlier partial run, or a state Razorpay refuses to cancel: re-read the real status.
        g = httpx.get(f"https://api.razorpay.com/v1/subscriptions/{sub_id}", auth=(key_id, key_secret), timeout=20)
        return g.status_code == 200 and (g.json() or {}).get("status") in {"cancelled", "completed", "expired"}

    def reset_whatsapp(broker_id):
        # /reset = remote logout + credential deletion (NOT /disconnect, which keeps credentials).
        for base in _ingestor_urls():
            try:
                r = httpx.post(f"{base}/reset", timeout=30,
                               headers={**_ingestor_auth_headers(), "X-Broker-Id": str(broker_id or "").strip()})
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue
            except httpx.RequestError:
                return {}
            try:
                return r.json() if r.status_code == 200 else {}
            except ValueError:
                return {}
        return {}

    def purge_table(table, col, org):
        c.table(table).delete().eq(col, org).execute()

    def device_jids_for(broker_ids):
        if not broker_ids:
            return []
        rows = c.table("broker_whatsapp_devices").select("device_jid").in_("whatsapp_connection_key", broker_ids).execute().data or []
        return [r["device_jid"] for r in rows if r.get("device_jid")]

    def atomic_delete(org, broker_ids, device_jids, dry_run):
        try:
            c.rpc("delete_workspace_atomic", {"p_org": org, "p_user": user_id, "p_tables": TABLES,
                                              "p_broker_ids": broker_ids, "p_device_jids": device_jids,
                                              "p_dry_run": bool(dry_run)}).execute()
        except Exception as e:  # surface only the stable code, never row data
            msg = str(e)
            for code in ("transfer_required", "user_references_remain", "unguarded_tables", "shared_profiles_unresolved"):
                if code in msg:
                    raise RuntimeError(code) from None
            raise RuntimeError("function_unavailable" if "does not exist" in msg or "PGRST202" in msg else "atomic_failed") from None

    def other_active_members(org, uid):
        rows = c.table("organization_members").select("user_id").eq("organization_id", org).eq("is_active", True).execute().data or []
        return len([r for r in rows if str(r.get("user_id")) != str(uid)])

    def detach_profiles(org):
        c.table("user_profiles").update({"tenant_id": None}).eq("tenant_id", org).execute()

    def delete_org(org):
        c.table("organizations").delete().eq("id", org).execute()

    def remove_membership(org, uid):
        c.table("organization_members").delete().eq("organization_id", org).eq("user_id", uid).execute()

    def delete_profile(uid):
        c.table("user_profiles").delete().eq("auth_user_id", uid).execute()

    def precheck_user(owned):
        try:
            res = c.rpc("account_deletion_user_precheck", {"p_user": user_id, "p_owned": list(owned)}).execute()
        except Exception as e:
            raise RuntimeError("function_unavailable" if "does not exist" in str(e) or "PGRST202" in str(e) else "precheck_failed") from None
        return list(res.data or [])

    def clear_deletion_started(uid):
        res = c._http.put(f"{c._base_url}/auth/v1/admin/users/{uid}", json={"app_metadata": {"account_deletion_started": None}}, timeout=20)
        if res.status_code != 200:
            raise RuntimeError(f"deletion barrier not cleared: {res.status_code}")
        from routers import common as _c2
        _c2._USER_STATE_CACHE.pop(str(uid), None)

    def mark_deletion_started(uid):
        res = c._http.put(f"{c._base_url}/auth/v1/admin/users/{uid}", json={"app_metadata": {"account_deletion_started": True}}, timeout=20)
        if res.status_code != 200:
            raise RuntimeError(f"deletion barrier not written: {res.status_code}")

    def delete_auth_user(uid):
        res = c._http.delete(f"{c._base_url}/auth/v1/admin/users/{uid}", timeout=20)
        if res.status_code not in (200, 204, 404):  # 404 = already deleted (retry after a partial run)
            raise RuntimeError(f"auth user delete failed: {res.status_code}")

    return Deps(user_id=user_id, memberships=rows, members_by_org=members_by_org,
                owner_role_ids={owner.get("id")} - {None}, connections_by_org=conns,
                subscription_for_org=subscription_for_org, cancel_subscription=cancel_subscription,
                reset_whatsapp=reset_whatsapp, purge_table=purge_table, detach_profiles=detach_profiles, other_active_members=other_active_members, delete_org=delete_org,
                remove_membership=remove_membership, delete_profile=delete_profile,
                delete_auth_user=delete_auth_user, mark_deletion_started=mark_deletion_started,
                precheck_user=precheck_user, clear_deletion_started=clear_deletion_started,
                atomic_delete=atomic_delete,
                device_jids_for=device_jids_for)


@router.delete("/api/account")
async def delete_account(body: DeleteAccountRequest, request: Request, user: dict = Depends(require_user)):
    """Permanently delete the CALLER's own account. No id parameter: the target is the verified token subject.
    Requires typed DELETE and a sign-in within the last 5 minutes (checked from the token's amr claim)."""
    from account_deletion import DeletionError, check_fresh_auth, run_account_deletion
    from routers.common import verify_supabase_token

    token = (request.headers.get("authorization") or "").split(" ", 1)[-1].strip()
    claims = verify_supabase_token(token) or {}
    if str(claims.get("sub") or "") != str(user.get("id") or "") or not user.get("id"):
        raise HTTPException(401, "Authentication required")
    try:
        check_fresh_auth(claims)
        if body.confirm != "DELETE":
            raise DeletionError(400, "confirmation_required", "Type DELETE to confirm.")
        deps = await asyncio.to_thread(_build_account_deletion_deps, user["id"])
        receipt = await asyncio.to_thread(run_account_deletion, deps, body.confirm)
        from routers import common as _common
        _common._USER_STATE_CACHE[str(user["id"])] = ("deleted", time.time())  # this worker refuses the old token at once
        return receipt
    except DeletionError as exc:
        raise HTTPException(exc.status, {"code": exc.code, "message": exc.message, "receipt": exc.receipt})
