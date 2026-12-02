"""Service-to-service save of a broker's free-form inventory for the PropAI MCP app.

Creates one crm_inventory row in the caller's own workspace (the one the /crm
page reads). Create only: never updates or deletes. The broker's original
words are stored as sent in notes. Missing building or location is allowed.
A repeat of the same text, or the same building, location, BHK and quote, in
the same workspace returns the existing row instead of a second card.
"""

from __future__ import annotations

import asyncio
import base64
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from routers.ads_internal import _check_service_token, _scope
from routers.common import storage
from routers.crm import _normalize_inventory_payload

_MAX_PHOTOS = 5

router = APIRouter(tags=["crm-internal"])

_FIELDS = ("building_name", "location", "tower", "bhk", "floor", "area_sqft", "quote", "furnishing",
           "amenities", "owner_name", "availability", "pets_okay", "contact_name", "contact_number")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def find_duplicate_inventory(tenant_id: str, payload: dict, raw: str):
    """Existing card in this workspace with the same text, or same building, location, BHK and quote."""
    rows = storage.client.table("crm_inventory").select("id,notes,building_name,location,bhk,quote").eq(
        "tenant_id", tenant_id).order("id", desc=True).limit(500).execute().data or []
    keys = [_norm(str(payload.get(k) or "")) for k in ("building_name", "location", "bhk", "quote")]
    for r in rows:
        if raw and _norm(r.get("notes") or "") == _norm(raw):
            return r
        if all(keys) and keys == [_norm(str(r.get(k) or "")) for k in ("building_name", "location", "bhk", "quote")]:
            return r
    return None


@router.post("/api/internal/crm/inventory-save")
async def inventory_save(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    raw = str(body.get("raw_text") or "").strip()
    existing_id = body.get("inventory_id")
    photos = body.get("photos") or []
    if not isinstance(photos, list) or len(photos) > _MAX_PHOTOS:
        raise HTTPException(400, f"photos must be a list of at most {_MAX_PHOTOS} base64 images")
    if existing_id is None and len(raw) < 4:
        raise HTTPException(400, "raw_text is required: pass the broker's original words")
    if existing_id is not None and not photos:
        raise HTTPException(400, "inventory_id is only for adding photos to an existing card")
    if len(raw) > 20000:
        raise HTTPException(400, "raw_text is too long")
    fields = body.get("fields") or {}
    if not isinstance(fields, dict):
        raise HTTPException(400, "fields must be an object")
    if storage is None:
        raise HTTPException(503, "storage_unavailable")

    def member():
        return storage.client.table("organization_members").select("user_id").eq(
            "organization_id", tenant_id).eq("user_id", user_id).limit(1).execute().data

    if not await asyncio.to_thread(member):
        raise HTTPException(403, "User is not a member of this workspace")

    async def attach(inv_id: int):
        from private_crm_photos import save_photo
        done = 0
        for item in photos:
            try:
                content = base64.b64decode(str(item).split(",", 1)[-1], validate=False)
            except Exception:
                raise HTTPException(400, "A photo is not valid base64")
            await asyncio.to_thread(save_photo, storage.client, tenant_id, inv_id, user_id, content)
            done += 1
        return done

    if existing_id is not None:
        try:
            inv_id = int(existing_id)
        except (TypeError, ValueError):
            raise HTTPException(400, "inventory_id must be a number")
        from private_crm_photos import inventory_target
        await asyncio.to_thread(inventory_target, storage.client, tenant_id, inv_id)
        return {"status": "photos_added", "saved": False, "id": inv_id, "photos_added": await attach(inv_id)}

    payload = _normalize_inventory_payload(
        {**{k: fields.get(k) for k in _FIELDS}, "notes": raw}, allow_evidence_only=True)
    payload["notes"] = raw
    payload.update({"tenant_id": tenant_id, "created_by": user_id, "source": "chat"})
    shared = str(body.get("visibility") or "").lower() == "shared" and body.get("visibility_confirmed") is True
    payload["custom_fields"] = {**(payload.get("custom_fields") or {}), "visibility": "shared" if shared else "private"}

    dupe = await asyncio.to_thread(find_duplicate_inventory, tenant_id, payload, raw)
    if dupe:
        added = await attach(dupe["id"]) if photos else 0
        return {"status": "duplicate", "saved": False, "id": dupe["id"], "photos_added": added}

    def insert():
        return storage.client.table("crm_inventory").insert(payload).execute().data or []

    rows = await asyncio.to_thread(insert)
    if not rows:
        raise HTTPException(500, "Save failed")
    added = await attach(rows[0]["id"]) if photos else 0
    share_failed = False
    if shared:
        from broker_listing_share import sync_listing_share
        try:
            await asyncio.to_thread(sync_listing_share, storage.client, tenant_id, user_id, rows[0])
        except Exception:
            share_failed = True
            cf = {**(rows[0].get("custom_fields") or {}), "visibility": "private"}
            storage.client.table("crm_inventory").update({"custom_fields": cf}).eq("id", rows[0]["id"]).eq("tenant_id", tenant_id).execute()
    import card_match
    card_match.refresh_in_background(storage.client, tenant_id)
    return {"status": "saved", "saved": True, "id": rows[0]["id"], "photos_added": added,
            "shared": bool(shared and not share_failed), "share_failed": share_failed,
            "has_building_or_location": bool(payload["building_name"] or payload["location"])}


def _member_check(tenant_id: str, user_id: str):
    r = storage.client.table("organization_members").select("user_id").eq(
        "organization_id", tenant_id).eq("user_id", user_id).limit(1).execute().data
    if not r:
        raise HTTPException(403, "User is not a member of this workspace")


def _op(fn, *a, **k):
    from crm_agent_ops import OpError
    try:
        return fn(*a, **k)
    except OpError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


@router.post("/api/internal/crm/cards-list")
async def cards_list(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    await asyncio.to_thread(_member_check, tenant_id, user_id)
    import crm_agent_ops as ops
    cards = await asyncio.to_thread(ops.list_cards, storage.client, tenant_id, q=str(body.get("q") or ""),
                                    stage=str(body.get("stage") or ""), visibility=str(body.get("visibility") or ""),
                                    limit=int(body.get("limit") or 50), offset=int(body.get("offset") or 0))
    return {"cards": cards, "count": len(cards)}


@router.post("/api/internal/crm/card-update")
async def card_update(request: Request, body: dict[str, Any]):
    """The authenticated broker edits their own card; contact fields apply directly (they are the owner)."""
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    await asyncio.to_thread(_member_check, tenant_id, user_id)
    import crm_agent_ops as ops
    try:
        card_id = int(body.get("inventory_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "inventory_id is required")
    changes = body.get("changes") or {}
    res = await asyncio.to_thread(_op, ops.update_card, storage.client, tenant_id, user_id, card_id, changes, hold_contact=False)
    import card_match
    card_match.refresh_in_background(storage.client, tenant_id)
    return {"ok": True, "card": ops.card_view(res["card"]), "shared": res["shared"], "share_error": res["share_error"]}


@router.post("/api/internal/crm/requirement-update")
async def requirement_update(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    await asyncio.to_thread(_member_check, tenant_id, user_id)
    import crm_agent_ops as ops
    try:
        rid = int(body.get("requirement_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "requirement_id is required")
    row = await asyncio.to_thread(_op, ops.update_requirement, storage.client, tenant_id, rid, body.get("changes") or {})
    return {"ok": True, "record": row}


@router.post("/api/internal/crm/followup-update")
async def followup_update(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    await asyncio.to_thread(_member_check, tenant_id, user_id)
    import crm_agent_ops as ops
    try:
        fid = int(body.get("followup_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "followup_id is required")
    row = await asyncio.to_thread(_op, ops.update_followup, storage.client, tenant_id, fid, body.get("changes") or {})
    return {"ok": True, "followup": row}


@router.post("/api/internal/crm/card-matches")
async def card_matches(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    await asyncio.to_thread(_member_check, tenant_id, user_id)
    import card_match
    await asyncio.to_thread(card_match.refresh_safe, storage.client, tenant_id)
    try:
        rows = await asyncio.to_thread(card_match.list_matches, storage.client, tenant_id, status=str(body.get("status") or "new"),
                                       tier=str(body.get("tier") or ""), limit=int(body.get("limit") or 20))
    except Exception:
        raise HTTPException(503, "Card matching is not available yet")
    return {"matches": rows, "count": len(rows)}


@router.post("/api/internal/crm/card-match-status")
async def card_match_status(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    await asyncio.to_thread(_member_check, tenant_id, user_id)
    import card_match
    try:
        row = await asyncio.to_thread(card_match.set_status, storage.client, tenant_id, int(body.get("match_id")), str(body.get("status") or ""))
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"ok": True, "match_id": row["id"], "status": row["status"]}
