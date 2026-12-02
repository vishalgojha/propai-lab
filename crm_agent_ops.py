"""Own-workspace card operations shared by the REST API and the MCP app.

List, read and edit a broker's own inventory cards and requirements, change
stage, follow-up date and visibility. Update only: nothing here deletes.
Every query is scoped to the caller's tenant. Sharing a card needs the
broker's explicit yes (visibility_confirmed); going back to private never does.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

STAGES = ("New", "In talks", "Visit", "Closed")
# Old names still accepted and still shown as their new equivalent (stored data is not rewritten).
LEGACY_STAGES = {"Follow up": "In talks", "Negotiation": "In talks", "Viewing": "Visit"}


def norm_stage(value):
    value = str(value or "").strip()
    return LEGACY_STAGES.get(value, value)
CARD_FIELDS = ("building_name", "location", "tower", "bhk", "floor", "area_sqft", "quote", "furnishing",
               "amenities", "owner_name", "availability", "pets_okay", "contact_name", "contact_number",
               "transaction_type", "asset_type")
CONTACT_FIELDS = ("contact_number", "owner_name", "contact_name")
REQ_FIELDS = {"bhk": "bhk", "budget_min": "price_min", "budget_max": "price_max", "micro_market": "micro_market",
              "location_pref": "micro_market", "area_min_sqft": "area_sqft_min", "area_max_sqft": "area_sqft_max",
              "raw_text": "notes", "notes": "notes"}


class OpError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def card_view(row: dict) -> dict:
    cf = row.get("custom_fields") or {}
    return {
        "id": row.get("id"), "raw_text": row.get("notes") or "",
        "building_name": row.get("building_name") or "", "location": row.get("location") or "",
        "bhk": row.get("bhk") or "", "area_sqft": row.get("area_sqft"), "quote": row.get("quote") or "",
        "tower": row.get("tower") or "", "floor": row.get("floor") or "", "furnishing": row.get("furnishing") or "",
        "availability": row.get("availability") or "", "contact_name": row.get("contact_name") or "",
        "contact_number": row.get("contact_number") or "", "owner_name": row.get("owner_name") or "",
        "stage": norm_stage(cf.get("workflow_stage")) if norm_stage(cf.get("workflow_stage")) in STAGES else "New",
        "follow_up_date": cf.get("follow_up_date") or "",
        "visibility": "shared" if cf.get("visibility") == "shared" else "private",
        "created_at": row.get("created_at"), "updated_at": row.get("updated_at"),
    }


def list_cards(client, tenant: str, *, q: str = "", stage: str = "", visibility: str = "",
               limit: int = 50, offset: int = 0) -> list[dict]:
    rows = client.table("crm_inventory").select("*").eq("tenant_id", tenant).order("id", desc=True).limit(1000).execute().data or []
    views = [card_view(r) for r in rows]
    needle = q.strip().lower()
    if needle:
        views = [v for v in views if needle in " ".join(str(v.get(k) or "") for k in ("raw_text", "building_name", "location", "bhk", "quote")).lower()]
    if stage:
        stage = norm_stage(stage)
        views = [v for v in views if v["stage"] == stage]
    if visibility:
        views = [v for v in views if v["visibility"] == visibility]
    return views[offset: offset + max(1, min(limit, 100))]


def update_card(client, tenant: str, actor: str, card_id: int, changes: dict, *, hold_contact: bool) -> dict:
    """Apply an edit. Returns {card, held_contact, shared, share_error}. Raises OpError."""
    cur = client.table("crm_inventory").select("*").eq("id", card_id).eq("tenant_id", tenant).limit(1).execute().data
    if not cur:
        raise OpError(404, "Card not found in your workspace")
    row = cur[0]
    patch: dict[str, Any] = {}
    held: dict[str, str] = {}
    if "raw_text" in changes:
        text = str(changes["raw_text"] or "").strip()
        if not text or len(text) > 20000:
            raise OpError(422, "raw_text must be 1 to 20000 characters")
        patch["notes"] = text
    for f in CARD_FIELDS:
        if f in changes and changes[f] is not None:
            val = str(changes[f]).strip()
            if f == "area_sqft":
                m = re.search(r"\d+(?:\.\d+)?", val.replace(",", ""))
                val = float(m.group(0)) if m else None
            if f in CONTACT_FIELDS and hold_contact and val:
                held[f] = val
                continue
            patch[f] = val
    cf = dict(row.get("custom_fields") or {})
    if "stage" in changes:
        changes["stage"] = norm_stage(changes["stage"])
        if changes["stage"] not in STAGES:
            raise OpError(422, "stage must be one of: " + ", ".join(STAGES))
        cf["workflow_stage"] = changes["stage"]
    if "follow_up_date" in changes:
        fd = str(changes["follow_up_date"] or "").strip()
        if fd:
            try:
                date.fromisoformat(fd)
            except ValueError:
                raise OpError(422, "follow_up_date must be YYYY-MM-DD, or empty to clear")
        cf["follow_up_date"] = fd
    if "visibility" in changes:
        v = str(changes["visibility"]).lower()
        if v not in ("private", "shared"):
            raise OpError(422, "visibility must be private or shared")
        if v == "shared" and changes.get("visibility_confirmed") is not True:
            raise OpError(422, "Sharing needs the broker's explicit yes: pass visibility_confirmed true only after they said so")
        cf["visibility"] = v
    patch["custom_fields"] = cf
    patch["updated_at"] = datetime.utcnow().isoformat()
    saved = (client.table("crm_inventory").update(patch).eq("id", card_id).eq("tenant_id", tenant).execute().data or [None])[0]
    if not saved:
        raise OpError(503, "Card could not be updated")
    share_error = ""
    if cf.get("visibility") == "shared" or cf.get("shared_post_id"):
        from broker_listing_share import sync_listing_share
        try:
            sync_listing_share(client, tenant, actor, saved)
        except Exception:
            if cf.get("visibility") == "shared":
                cf2 = {**cf, "visibility": "private"}
                fixed = client.table("crm_inventory").update({"custom_fields": cf2}).eq("id", card_id).eq("tenant_id", tenant).execute().data
                saved = (fixed or [saved])[0]
                share_error = "Sharing did not go through. The card is private."
            else:
                raise OpError(503, "Could not stop sharing this card right now. Try again.")
    return {"card": saved, "held_contact": held, "share_error": share_error,
            "shared": (saved.get("custom_fields") or {}).get("visibility") == "shared"}


def update_requirement(client, tenant: str, req_id: int, changes: dict) -> dict:
    patch: dict[str, Any] = {}
    for k, col in REQ_FIELDS.items():
        if k in changes and changes[k] is not None:
            v = changes[k]
            if k == "bhk" and isinstance(v, list):
                v = ", ".join(str(i) for i in v[:20])
            patch[col] = v if not isinstance(v, str) else v.strip()
    if not patch:
        raise OpError(422, "Nothing to change")
    row = (client.table("client_requirements").update(patch).eq("id", req_id).eq("tenant_id", tenant).execute().data or [None])[0]
    if not row:
        raise OpError(404, "Requirement not found in your workspace")
    return row


def update_followup(client, tenant: str, fid: int, changes: dict) -> dict:
    patch: dict[str, Any] = {}
    if "status" in changes:
        if changes["status"] not in ("pending", "done"):
            raise OpError(422, "status must be pending or done")
        patch["status"] = changes["status"]
    if "due_date" in changes:
        try:
            date.fromisoformat(str(changes["due_date"]))
        except ValueError:
            raise OpError(422, "due_date must be YYYY-MM-DD")
        patch["due_date"] = str(changes["due_date"])
    for k in ("due_time", "notes", "title"):
        if k in changes and changes[k] is not None:
            patch[k] = str(changes[k])[:2000]
    if not patch:
        raise OpError(422, "Nothing to change")
    row = (client.table("follow_ups").update(patch).eq("id", fid).eq("tenant_id", tenant).execute().data or [None])[0]
    if not row:
        raise OpError(404, "Follow-up not found in your workspace")
    return row
