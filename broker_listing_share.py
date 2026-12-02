"""Share one CRM inventory card with other PropAI brokers, or take it back.

A shared card is stored as one BROKER_SUBMITTED raw post (the existing
per-post share mechanism) so every pool search surface returns it with the
same masking and revoke rules as other submitted posts. The card is never
shared unless its visibility is "shared" with the broker's explicit yes. A
private card has no active share. The card's contact name and number are
kept on the post (raw_payload) only while it is shared, and are shown only on
results that are labelled broker-shared listings.
"""
from __future__ import annotations

import re

import submitted_posts as sp


def listing_text(card: dict) -> str:
    raw = str(card.get("notes") or "").strip()
    if len(raw) >= sp.MIN_TEXT:
        return raw
    parts = [card.get("building_name"), card.get("location"), card.get("bhk") and f"{card['bhk']} BHK",
             card.get("area_sqft") and f"{card['area_sqft']} sq ft", card.get("quote"), card.get("furnishing"),
             card.get("availability"), raw]
    return " | ".join(str(p).strip() for p in parts if p and str(p).strip())


def _digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))[-15:]


def sync_listing_share(client, tenant_id: str, actor: str, card: dict) -> dict:
    """Make the share match the card's visibility. Raises on failure; callers fall back to private."""
    custom = dict(card.get("custom_fields") or {})
    wanted = str(custom.get("visibility") or "private") == "shared"
    old_id = custom.get("shared_post_id")

    def set_share(raw_id, shared):
        client.rpc("broker_submitted_post_set_share", {
            "p_tenant": tenant_id, "p_raw": int(raw_id), "p_actor": actor or None,
            "p_version": sp.SHARE_VERSION, "p_shared": shared})

    if not wanted:
        if old_id:
            set_share(old_id, False)
        return {"shared": False, "post_id": old_id}

    members = client.table("organization_members").select("user_id").eq(
        "organization_id", tenant_id).eq("user_id", actor).limit(1).execute().data
    if not actor or not members:
        raise PermissionError("Sharing needs a workspace member")
    text = listing_text(card)
    row = sp.build_row(tenant_id, text, poster_name=None, key_label="crm_listing")
    contact = {"name": str(card.get("contact_name") or "").strip()[:120] or None,
               "phone": _digits(card.get("contact_number")) or None}
    row["raw_payload"] = {**row["raw_payload"], "broker_shared_listing": True,
                          "inventory_id": card.get("id"), "shared_contact": contact}
    found = (client.table("raw_messages").select("id,raw_payload").eq("tenant_id", tenant_id)
             .eq("source", sp.SUBMITTED_SOURCE).eq("message_hash", row["message_hash"]).limit(1).execute().data or [None])[0]
    if found:
        raw_id = found["id"]
        client.table("raw_messages").update({"raw_payload": row["raw_payload"]}).eq("id", raw_id).eq("tenant_id", tenant_id).execute()
    else:
        saved = (client.table("raw_messages").insert(row).execute().data or [None])[0]
        if not saved:
            raise RuntimeError("Listing post could not be saved")
        raw_id = saved["id"]
    if old_id and int(old_id) != int(raw_id):
        set_share(old_id, False)
    set_share(raw_id, True)
    if str(old_id or "") != str(raw_id):
        custom["shared_post_id"] = raw_id
        client.table("crm_inventory").update({"custom_fields": custom}).eq("id", card["id"]).eq("tenant_id", tenant_id).execute()
        card["custom_fields"] = custom
    return {"shared": True, "post_id": raw_id}
