"""Broker referrals: personal link, signup attribution, reward on WhatsApp connect."""

import logging
import re
import secrets

from fastapi import APIRouter, Depends

from routers.common import get_tenant_context, require_user, storage

logger = logging.getLogger(__name__)
router = APIRouter(tags=["referrals"])

REFERRAL_CAP = 6
BONUS_DAYS = 15
APP_URL = "https://app.propai.live"
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_RE = re.compile(r"^[A-Z0-9]{6,12}$")


def _phone10(value: object) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[-10:] if len(digits) >= 10 else ""


def _org_phones(org_id: str) -> set[str]:
    phones: set[str] = set()
    try:
        org = storage.client.table("organizations").select("owner_phone").eq("id", org_id).limit(1).execute().data or []
        if org:
            phones.add(_phone10(org[0].get("owner_phone")))
        rows = storage.client.table("org_whatsapp_connections").select("phone_number").eq(
            "organization_id", org_id
        ).execute().data or []
        phones.update(_phone10(r.get("phone_number")) for r in rows)
    except Exception:
        logger.warning("referral: phone lookup failed for %s", org_id, exc_info=True)
    phones.discard("")
    return phones


def ensure_referral_code(org_id: str) -> str:
    rows = storage.client.table("organizations").select("referral_code").eq("id", org_id).limit(1).execute().data or []
    if rows and rows[0].get("referral_code"):
        return rows[0]["referral_code"]
    for _ in range(8):
        code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
        try:
            res = storage.client.table("organizations").update({"referral_code": code}).eq(
                "id", org_id
            ).is_("referral_code", "null").execute()
        except Exception:
            continue  # code collision, try another
        if res.data:
            return code
        rows = storage.client.table("organizations").select("referral_code").eq("id", org_id).limit(1).execute().data or []
        if rows and rows[0].get("referral_code"):
            return rows[0]["referral_code"]
    raise RuntimeError("could not allocate referral code")


def record_signup_referral(user: dict, org_id: str) -> None:
    """Called once when a workspace is first created. Never raises."""
    try:
        metadata = user.get("user_metadata") or {}
        code = str(metadata.get("referral_code") or "").strip().upper()
        if not code or not _CODE_RE.match(code):
            return
        referrer = storage.client.table("organizations").select("id,owner_user_id,owner_phone").eq(
            "referral_code", code
        ).limit(1).execute().data or []
        if not referrer:
            return
        referrer = referrer[0]
        phone = _phone10(metadata.get("phone") or user.get("phone"))
        reason = ""
        if str(referrer["id"]) == str(org_id) or str(referrer.get("owner_user_id") or "") == str(user.get("id") or ""):
            reason = "self_referral"
        elif phone and phone in _org_phones(str(referrer["id"])):
            reason = "same_phone_as_referrer"
        elif phone:
            dup = storage.client.table("referrals").select("id").eq("referred_phone", phone).neq("status", "rejected").limit(1).execute().data
            if dup:
                reason = "duplicate_phone"
            else:
                other = storage.client.table("organizations").select("id").eq("owner_phone", phone).neq("id", org_id).limit(1).execute().data
                if other:
                    reason = "phone_already_registered"
        row = {
            "referrer_org": referrer["id"], "referred_org": org_id, "code": code,
            "referred_phone": phone or None,
            "status": "rejected" if reason else "signed_up", "reason": reason,
        }
        storage.client.table("referrals").insert(row).execute()
        if not reason:
            storage.client.table("organizations").update({"referred_by_org": referrer["id"]}).eq("id", org_id).execute()
    except Exception:
        logger.warning("referral signup record failed for org %s", org_id, exc_info=True)


def reward_referral_for_broker(broker_id: str, connected_phone: str) -> dict:
    """A referred workspace just connected WhatsApp. Grants once. Never raises."""
    try:
        conn = storage.client.table("org_whatsapp_connections").select("organization_id").eq(
            "broker_id", broker_id
        ).limit(1).execute().data or []
        if not conn:
            return {}
        org_id = str(conn[0]["organization_id"])
        ref = storage.client.table("referrals").select("id,referrer_org,status").eq(
            "referred_org", org_id
        ).limit(1).execute().data or []
        if not ref or ref[0]["status"] != "signed_up":
            return {}
        phone = _phone10(connected_phone)
        if not phone:
            return {}
        reason = ""
        if phone in _org_phones(str(ref[0]["referrer_org"])):
            reason = "connected_phone_is_referrers"
        else:
            used = storage.client.table("org_whatsapp_connections").select("organization_id").like(
                "phone_number", f"%{phone}"
            ).neq("organization_id", org_id).limit(1).execute().data
            if used:
                reason = "phone_connected_elsewhere"
        if reason:
            storage.client.table("referrals").update({"status": "rejected", "reason": reason}).eq("id", ref[0]["id"]).execute()
            return {"rejected": reason}
        res = storage.client.rpc("grant_referral_reward", {"p_referred_org": org_id}).execute()
        return res.data if isinstance(res.data, dict) else {}
    except Exception:
        logger.warning("referral reward failed for broker %s", broker_id, exc_info=True)
        return {}


@router.get("/api/referrals/me")
async def my_referrals(
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    import asyncio

    if not tenant_id:
        return {"code": None, "link": None, "referrals": [], "counts": {}, "cap": REFERRAL_CAP}

    def load():
        code = ensure_referral_code(tenant_id)
        rows = storage.client.table("referrals").select(
            "referred_org,status,created_at,connected_at"
        ).eq("referrer_org", tenant_id).neq("status", "rejected").order("created_at", desc=True).limit(200).execute().data or []
        names = {}
        ids = [r["referred_org"] for r in rows]
        if ids:
            for o in storage.client.table("organizations").select("id,name,mcp_trial_started_at").in_("id", ids).execute().data or []:
                names[o["id"]] = o
        joined = []
        for r in rows:
            org = names.get(r["referred_org"], {})
            joined.append({
                "workspace": org.get("name") or "New workspace",
                "signed_up_at": r["created_at"],
                "connected_whatsapp": r["status"] in ("rewarded", "capped"),
                "started_trial": bool(org.get("mcp_trial_started_at")),
                "rewarded": r["status"] == "rewarded",
            })
        mine = storage.client.table("organizations").select("trial_bonus_days").eq("id", tenant_id).limit(1).execute().data or [{}]
        return code, joined, int(mine[0].get("trial_bonus_days") or 0)

    code, joined, bonus = await asyncio.to_thread(load)
    link = f"{APP_URL}/?ref={code}"
    return {
        "code": code,
        "link": link,
        "message": (
            "Hi, I use PropAI to search my WhatsApp broker groups in one go, with the original posts. "
            f"15-day free trial, and you get 15 extra days when you connect WhatsApp: {link}"
        ),
        "referrals": joined,
        "counts": {
            "signed_up": len(joined),
            "connected_whatsapp": sum(1 for j in joined if j["connected_whatsapp"]),
            "started_trial": sum(1 for j in joined if j["started_trial"]),
            "rewarded": sum(1 for j in joined if j["rewarded"]),
        },
        "cap": REFERRAL_CAP,
        "bonus_days_per_referral": BONUS_DAYS,
        "bonus_days_total": bonus,
    }
