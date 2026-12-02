"""Service-to-service, read-only ad endpoints for the PropAI MCP app.

The MCP app calls these with the shared service token and passes the
already-authenticated workspace and user. Nothing here publishes, spends or
changes anything on Meta. Own-listing rules are the same as the Ads Studio
handoff (My Deals only, closed listings refused).
"""

from __future__ import annotations

import asyncio
import hmac
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from routers.common import storage
from routers.social_flow import _is_closed_listing, _listing_brief
from services import meta_mcp, meta_mcp_oauth

router = APIRouter(tags=["ads-internal"])


def _check_service_token(request: Request) -> None:
    supplied = request.headers.get("x-propai-internal-token", "").strip()
    allowed = [
        value for value in (
            os.getenv("PROPAI_INTERNAL_TOKEN", "").strip(),
            os.getenv("SUPABASE_SERVICE_KEY", "").strip(),
        ) if value
    ]
    if not supplied or not any(hmac.compare_digest(supplied, value) for value in allowed):
        raise HTTPException(401, "Service authentication required")


def _scope(body: dict[str, Any]) -> tuple[str, str]:
    tenant_id = str(body.get("tenant_id") or "").strip()
    user_id = str(body.get("user_id") or "").strip()
    if not tenant_id or not user_id:
        raise HTTPException(400, "tenant_id and user_id are required")
    return tenant_id, user_id


async def _own_deals(tenant_id: str, user_id: str) -> list[dict]:
    rows = await asyncio.to_thread(storage.get_my_deals, 500, tenant_id, None, user_id)
    return [
        row for row in rows
        if str(row.get("message_type") or "listing") == "listing" and not _is_closed_listing(row)
    ]


@router.post("/api/internal/ads/my-listings")
async def ads_my_listings(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    limit = max(1, min(int(body.get("limit") or 20), 50))
    rows = await _own_deals(tenant_id, user_id)
    out = []
    for row in rows[:limit]:
        brief = _listing_brief(row)
        out.append({"source_schema": brief["source_schema"], "source_id": brief["id"], "title": brief["title"], "details": brief["details"]})
    return {"listings": out, "count": len(out)}


@router.post("/api/internal/ads/listing-brief")
async def ads_listing_brief(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    source_schema = str(body.get("source_schema") or "")
    try:
        source_id = int(body.get("source_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "source_id must be a number")
    rows = await asyncio.to_thread(storage.get_my_deals, 500, tenant_id, None, user_id)
    match = next(
        (
            row for row in rows
            if str(row.get("source_schema") or "") == source_schema
            and int(row.get("id") or 0) == source_id
            and str(row.get("message_type") or "listing") == "listing"
        ),
        None,
    )
    if not match:
        raise HTTPException(404, "That listing is not one of your own listings")
    if _is_closed_listing(match):
        raise HTTPException(409, "Closed listings cannot be advertised")
    brief = _listing_brief(match)
    return {"source_schema": brief["source_schema"], "source_id": brief["id"], "title": brief["title"], "details": brief["details"]}


@router.post("/api/internal/ads/meta-read")
async def ads_meta_read(request: Request, body: dict[str, Any]):
    """List the workspace's read-only Meta Ads tools, or call one of them."""
    _check_service_token(request)
    tenant_id, _user_id = _scope(body)
    token = meta_mcp_oauth.access_token(tenant_id)
    if not token or not meta_mcp_oauth.has_connection(tenant_id):
        return {"connected": False, "message": "Meta is not connected for this workspace. Connect it in Ads Studio first."}
    try:
        read_tools = await meta_mcp.list_read_tools(token)
    except Exception:
        return {"connected": True, "available": False, "message": "Meta Ads tools are temporarily unavailable. Try again shortly."}
    tool_name = str(body.get("tool") or "").strip()
    if not tool_name:
        return {
            "connected": True,
            "available": True,
            "tools": [{"name": t.get("name"), "description": str(t.get("description") or "")[:300]} for t in read_tools],
        }
    known = next((t for t in read_tools if t.get("name") == tool_name), None)
    if not known:
        raise HTTPException(400, "That Meta tool is not a read-only tool for this workspace")
    arguments = body.get("arguments") if isinstance(body.get("arguments"), dict) else {}
    try:
        result = await meta_mcp.call_tool(tool_name, arguments, token)
    except Exception as exc:
        return {"connected": True, "available": True, "error": f"Meta Ads tool call failed: {str(exc)[:300]}"}
    return {"connected": True, "available": True, "tool": tool_name, "result": result}
