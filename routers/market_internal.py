"""Service-to-service shared-pool search for the PropAI MCP app.

Same search, same policy and same masked contacts as
POST /api/external/v1/market/search. The MCP app passes the authenticated
workspace and user; every broker can read the pool, whether or not they share
groups. A recorded explicit MCP reader opt-out (revoked grant) is honoured.
Read only. No contact reveal here.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from broker_market_policy import PropertySearch
from routers import broker_market
from routers.ads_internal import _check_service_token, _scope
from routers.common import storage

router = APIRouter(tags=["market-internal"])


@router.post("/api/internal/market/pool-search")
async def pool_search(request: Request, body: dict[str, Any]):
    _check_service_token(request)
    tenant_id, user_id = _scope(body)
    broker_market.enabled()

    def membership():
        return storage.client.table("organization_members").select("user_id").eq(
            "organization_id", tenant_id).eq("user_id", user_id).limit(1).execute().data

    def revoked():
        return storage.client.table("broker_market_mcp_reader_grants").select("revoked_at").eq(
            "organization_id", tenant_id).eq("user_id", user_id).not_.is_("revoked_at", "null").limit(1).execute().data

    if not await asyncio.to_thread(membership):
        raise HTTPException(403, "User is not a member of this workspace")
    if await asyncio.to_thread(revoked):
        raise HTTPException(403, "Shared-pool search is switched off for this account")
    criteria = {k: v for k, v in (body.get("criteria") or {}).items()}
    try:
        search = PropertySearch.model_validate(criteria)
    except ValidationError as exc:
        raise HTTPException(400, "Invalid property criteria: give a building or locality, or at least two of type, transaction and bedrooms") from exc
    key = {"id": user_id, "tenant_id": tenant_id, "created_by": user_id, "scopes": [broker_market.SCOPE]}
    return await broker_market.search(search, key, "assistant")
