"""WhatsApp sync routes — webhooks, phones CRUD, WABA config, sync control."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import pairing_fixed_code
from storage import set_tenant_id, get_tenant_id
from routers.common import (
    storage, require_user, get_tenant_context, _resolve_active_organization_id_async,
    _scoped_phone, _require_org_permission,
)

router = APIRouter(tags=["whatsapp_sync"])

_phone_reset_tasks: dict[int, asyncio.Task] = {}
_phone_pair_tasks: dict[int, asyncio.Task] = {}
_phone_pair_results: dict[int, dict] = {}

# A 409 from /pair-code/start is transient (session still releasing, or the
# setup window expired against a slow database). The dashboard already polls
# for up to a minute, so spend that budget retrying before surfacing an error.
_PAIR_START_MAX_ATTEMPTS = 3
_PAIR_START_RETRY_DELAY = 3.0

_logger = __import__("logging").getLogger(__name__)


def _response_error_code(resp) -> str:
    """Machine code from an ingestor refusal body, or empty."""
    try:
        payload = resp.json()
    except Exception:
        return ""
    return str(payload.get("code") or "").strip() if isinstance(payload, dict) else ""


class _CodedPairError(RuntimeError):
    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


# ── Durable pairing state ─────────────────────────────────────────
# Pairing state used to live only in _phone_pair_results, which is
# per-process memory while the API runs several uvicorn workers: a status
# poll landing on another worker saw nothing, and any restart wiped an
# in-flight attempt. whatsapp_pairing_attempts is the cross-worker source
# of truth and the audit log of every attempt. All writes are best-effort:
# a persistence hiccup must never break the pairing flow itself.

# A persisted attempt row is only trusted for this long; older "generating"
# rows belong to abandoned attempts and must not pin the dashboard.
_PAIR_ATTEMPT_STALE_SECONDS = 15 * 60


def _pair_result_state(result: dict) -> str:
    return str(result.get("state") or "generating")


def _safe_insert_pair_attempt(phone_id: int, org_id: str, broker_id: str) -> int | None:
    try:
        return storage.insert_whatsapp_pairing_attempt(
            phone_id, org_id, broker_id, "generating", {"ok": True, "state": "generating"}
        )
    except Exception:
        _logger.warning("pairing attempt insert failed for phone_id=%s", phone_id, exc_info=True)
        return None


def _safe_update_pair_attempt(attempt_id: int | None, result: dict) -> None:
    if attempt_id is None or not isinstance(result, dict):
        return
    try:
        storage.update_whatsapp_pairing_attempt(
            attempt_id,
            _pair_result_state(result),
            result,
            result.get("pairing_error"),
            result.get("pairing_error_code"),
        )
    except Exception:
        _logger.warning("pairing attempt update failed for attempt_id=%s", attempt_id, exc_info=True)


def _safe_mirror_latest_pair_attempt(phone_id: int, result: dict) -> None:
    try:
        row = storage.latest_whatsapp_pairing_attempt(phone_id)
    except Exception:
        _logger.warning("pairing attempt lookup failed for phone_id=%s", phone_id, exc_info=True)
        return
    if row:
        _safe_update_pair_attempt(row.get("id"), result)


def _persisted_pair_result(phone_id: int) -> dict:
    """Latest durable pairing state for a status poll on a worker that never
    saw the start. Only recent rows count; an abandoned attempt must not pin
    the dashboard in "generating" forever."""
    try:
        row = storage.latest_whatsapp_pairing_attempt(phone_id)
    except Exception:
        _logger.warning("pairing attempt read failed for phone_id=%s", phone_id, exc_info=True)
        return {}
    if not row:
        return {}
    try:
        created = datetime.fromisoformat(str(row.get("created_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return {}
    if (datetime.now(timezone.utc) - created).total_seconds() > _PAIR_ATTEMPT_STALE_SECONDS:
        return {}
    if row.get("state") == "pairing_error":
        return {
            "ok": False,
            "state": "pairing_error",
            "pairing_error": row.get("error") or "WhatsApp did not accept the pairing request. Wait a minute, then request one new code.",
            "pairing_error_code": row.get("error_code") or "",
        }
    result = row.get("result")
    if isinstance(result, dict) and result.get("state"):
        return result
    return {"ok": True, "state": str(row.get("state") or "generating")}


# ── Models ────────────────────────────────────────────────────────

class BusinessApiConfigRequest(BaseModel):
    whatsapp_business_number: str = ""
    phone_number_id: str = ""
    access_token: str = ""
    verify_token: str = ""
    clear_access_token: bool = False
    clear_verify_token: bool = False


class BusinessApiTeamMemberRequest(BaseModel):
    name: str
    mobile_number: str
    role: str = "sales_agent"
    assigned_markets: list[str] = []
    active: bool = True
    waba_identity: str = ""


class WabaSendRequest(BaseModel):
    to: str
    text: str
    remote_jid: str = ""


COMPANION_ROLES = {
    "administrator": {
        "label": "Administrator",
        "permissions": ["full_access", "configure_ai", "configure_waba", "approve_users"],
    },
    "manager": {
        "label": "Manager",
        "permissions": ["read_all", "update_listings", "manage_buyers", "use_ai"],
    },
    "sales_agent": {
        "label": "Sales Agent",
        "permissions": ["view_assigned_inventory", "query_ai", "create_requirements", "promote_listings"],
    },
    "read_only": {
        "label": "Read-only",
        "permissions": ["search_only"],
    },
}

PROPAI_SHARED_WABA_NUMBER = ""
PIC_TOKEN_RE = re.compile(r'\bPIC-(\d+)-([A-F0-9]+)\b')
_BUSINESS_API_PERSISTABLE_TYPES: frozenset[str] = frozenset({
    "text", "image", "video", "audio", "document", "sticker",
    "location", "contacts",
})


# ── Placeholders (wired by app.py at startup) ───────────────────

_broker_live_statuses: object = None
_ingestor_urls: object = None
_ingestor_auth_headers: object = None
_first_ingestor_response: object = None
_best_ingestor_status_for_broker: object = None
_merged_ingestor_list: object = None
_ingestor_failure_message: object = None
_memory_status: object = None
_previous_status: object = None
_cache_connection_snapshot: object = None
_platform_waba_values: object = None
_workspace_waba_values: object = None
_resolve_waba_webhook_config: object = None
_process_business_api_webhook: object = None
_waba_session_update: object = None
_waba_session_status: object = None
_waba_send_message: object = None
_business_api_config_for: object = None
_business_api_set_config_value: object = None
_business_api_member: object = None
_is_propai_shared_waba: object = None
_mobile_digits: object = None
_business_api_get_config_value: object = None
_mask_secret: object = None
_waba_callback_url: object = None
_download_waba_media: object = None
_display_phone_from_whatsapp_id: object = None
get_scheduler: object = None
_get_org_waba_connection_by_phone_number_id: object = None


def _ingestor_broker_headers(broker_id: str) -> dict[str, str]:
    """Route a control request without relying on proxy query-string handling."""
    return {"X-Broker-Id": str(broker_id or "").strip()}


# ── Routes ────────────────────────────────────────────────────────

async def _request_organization_id(user: dict, tenant_id: str | None) -> str:
    """Resolve the request organization without blocking the event loop."""
    try:
        org_id = await _resolve_active_organization_id_async(user, tenant_id)
    except Exception as exc:
        _logger.error("WhatsApp organization lookup failed for user %s: %s", user.get("id"), exc)
        raise HTTPException(503, "Workspace lookup is temporarily unavailable") from exc
    if not org_id:
        raise HTTPException(403, "No organization membership found")
    return str(org_id)


def _normalized_whatsapp_phone(value: object) -> str:
    """Return the stable subscriber-number key used to reject formatting duplicates."""
    digits = re.sub(r"\D+", "", str(value or ""))
    return digits[-10:] if len(digits) >= 10 else ""


@router.post("/api/sources/stop")
async def scheduler_stop(user: dict = Depends(require_user)):
    scheduler = get_scheduler()
    scheduler.stop()
    return {"status": "stopping", "message": "Scheduler stop requested"}


@router.post("/api/sources/{source_name}/sync")
async def source_sync(source_name: str, user: dict = Depends(require_user)):
    if source_name == "whatsapp":
        raise HTTPException(
            410,
            "WhatsApp history sync is automatic after QR pairing. PropAI stores live and historical messages through the WhatsApp ingestor.",
        )
    scheduler = get_scheduler()
    if scheduler.is_running:
        raise HTTPException(409, "Scheduler already running")
    from lab.ingestion.registry import get_registry
    if not get_registry().get(source_name):
        raise HTTPException(404, f"Unknown source: {source_name}")
    started = scheduler.start(source=source_name)
    if not started:
        raise HTTPException(400, "Failed to start scheduler")
    return {"status": "started", "source": source_name, "message": f"Sync started for {source_name}"}


@router.get("/api/business-api/config")
async def business_api_config(
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    return await _business_api_config_for(user, tenant_id)


@router.post("/api/business-api/config")
async def business_api_save_config(
    req: BusinessApiConfigRequest,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    is_super_admin = await asyncio.to_thread(storage.is_super_admin, user["id"])
    org_id = None if is_super_admin else await _resolve_active_organization_id_async(user, tenant_id)
    if org_id:
        await _require_org_permission(user, org_id, "manage_whatsapp")

    requested_number = req.whatsapp_business_number.strip()
    if requested_number and _is_propai_shared_waba(requested_number) and not is_super_admin:
        raise HTTPException(
            403,
            "PropAI shared WABA is reserved for the assistant. Connect a number owned by your workspace.",
        )

    if is_super_admin:
        if requested_number:
            _business_api_set_config_value("whatsapp_business_number", requested_number)
        if req.phone_number_id.strip():
            _business_api_set_config_value("phone_number_id", req.phone_number_id.strip())
        if req.clear_access_token:
            _business_api_set_config_value("access_token", "")
        elif req.access_token.strip():
            _business_api_set_config_value("access_token", req.access_token.strip())
        if req.clear_verify_token:
            _business_api_set_config_value("verify_token", "")
        elif req.verify_token.strip():
            _business_api_set_config_value("verify_token", req.verify_token.strip())
    else:
        current = await _workspace_waba_values(org_id)
        values = {
            "whatsapp_business_number": requested_number or current.get("whatsapp_business_number"),
            "phone_number_id": req.phone_number_id.strip() or current.get("phone_number_id"),
            "access_token": (
                "" if req.clear_access_token else req.access_token.strip() or current.get("access_token")
            ),
            "verify_token": (
                "" if req.clear_verify_token else req.verify_token.strip() or current.get("verify_token")
            ),
            "is_active": True,
        }
        missing = [
            label
            for key, label in (
                ("whatsapp_business_number", "WhatsApp Business Number"),
                ("phone_number_id", "Phone Number ID"),
                ("access_token", "Access Token"),
                ("verify_token", "Verify Token"),
            )
            if not values.get(key)
        ]
        if missing:
            raise HTTPException(400, f"Missing: {', '.join(missing)}")
        upsert = getattr(storage, "upsert_org_waba_connection", None)
        if not upsert:
            raise HTTPException(503, "Workspace WABA storage is not available")
        try:
            await asyncio.to_thread(upsert, org_id, values)
        except Exception as exc:
            print(f"[waba-config] workspace save failed org={org_id}: {exc}", flush=True)
            raise HTTPException(503, "Could not save workspace WABA configuration") from exc

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    storage.db.execute(
        """INSERT INTO business_api_audit_log
           (action, target_type, target_id, status, details, created_at)
           VALUES (?,?,?,?,?,?)""",
        (
            "waba_config_updated",
            "org_waba_connection" if org_id else "business_api_config",
            org_id or "platform",
            "logged",
            json.dumps({
                "business_number_set": bool(req.whatsapp_business_number.strip()),
                "phone_number_id_set": bool(req.phone_number_id.strip()),
                "access_token_changed": bool(req.access_token.strip() or req.clear_access_token),
                "verify_token_changed": bool(req.verify_token.strip() or req.clear_verify_token),
            }),
            now,
        ),
    )
    return await _business_api_config_for(user, tenant_id)


def _waba_signature_valid(body: bytes, signature: str | None) -> bool:
    secret = os.getenv("META_APP_SECRET", "").strip()
    if not secret or not signature or not signature.startswith("sha256="):
        return False
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature[7:], digest)



@router.post("/api/business-api/webhook")
async def business_api_webhook_receive(request: Request, x_hub_signature_256: str | None = Header(default=None)):
    body = await request.body()
    if not _waba_signature_valid(body, x_hub_signature_256):
        raise HTTPException(401, "Invalid WhatsApp webhook signature")
    payload = json.loads(body or b"{}")
    return await _process_business_api_webhook(payload)


@router.get("/api/whatsapp/cloud/webhook")
async def whatsapp_cloud_webhook_verify(request: Request):
    mode = request.query_params.get("hub.mode", "")
    token = request.query_params.get("hub.verify_token", "")
    challenge = request.query_params.get("hub.challenge", "")
    expected = _business_api_get_config_value("verify_token", "WABA_VERIFY_TOKEN")
    if mode == "subscribe" and expected and token == expected:
        return Response(content=challenge, media_type="text/plain")
    raise HTTPException(403, "Webhook verify token does not match")


@router.post("/api/whatsapp/cloud/webhook")
async def whatsapp_cloud_webhook_receive(request: Request, x_hub_signature_256: str | None = Header(default=None)):
    body = await request.body()
    if not _waba_signature_valid(body, x_hub_signature_256):
        raise HTTPException(401, "Invalid WhatsApp webhook signature")
    payload = json.loads(body or b"{}")
    return await _process_business_api_webhook(payload)


@router.get("/api/whatsapp/cloud/webhook/{org_id}")
async def whatsapp_workspace_cloud_webhook_verify(org_id: str, request: Request):
    values = await _workspace_waba_values(org_id)
    expected = str(values.get("verify_token") or "")
    mode = request.query_params.get("hub.mode", "")
    supplied = request.query_params.get("hub.verify_token", "")
    challenge = request.query_params.get("hub.challenge", "")
    if mode == "subscribe" and expected and hmac.compare_digest(supplied, expected):
        return Response(content=challenge, media_type="text/plain")
    raise HTTPException(403, "Webhook verify token does not match")


@router.post("/api/whatsapp/cloud/webhook/{org_id}")
async def whatsapp_workspace_cloud_webhook_receive(org_id: str, request: Request, x_hub_signature_256: str | None = Header(default=None)):
    body = await request.body()
    if not _waba_signature_valid(body, x_hub_signature_256):
        raise HTTPException(401, "Invalid WhatsApp webhook signature")
    payload = json.loads(body or b"{}")
    values, resolved_org_id = await _resolve_waba_webhook_config(payload, org_id)
    return await _process_business_api_webhook(
        payload, org_id=resolved_org_id, resolved_config=values
    )


@router.post("/api/waba/send")
async def waba_send_message(
    req: WabaSendRequest,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "text is required")
    if not req.to:
        raise HTTPException(400, "to (phone number) is required")

    digits_raw = req.to.replace("+", "").replace(" ", "").replace("-", "").strip()
    if digits_raw.startswith("0"):
        digits_raw = digits_raw[1:]
    chat_id = f"{digits_raw}@s.whatsapp.net"
    session = _waba_session_status(chat_id)
    if session.get("expired"):
        return JSONResponse(
            status_code=403,
            content={
                "success": False,
                "error": "session_expired",
                "message": "24-hour reply window has expired. The customer must message you first before you can send.",
                "remaining_seconds": 0,
            },
        )

    is_super_admin = await asyncio.to_thread(storage.is_super_admin, user["id"])
    org_id = await _resolve_active_organization_id_async(user, tenant_id)
    if not is_super_admin:
        await _require_org_permission(user, org_id, "reply_whatsapp")
        waba_config = await _workspace_waba_values(org_id)
        if not waba_config:
            raise HTTPException(409, "Connect your workspace WABA before sending")
    else:
        waba_config = _platform_waba_values()

    result = await _waba_send_message(req.to, text, waba_config=waba_config)

    try:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        digits = req.to.replace("+", "").replace(" ", "").replace("-", "").strip()
        if digits.startswith("0"):
            digits = digits[1:]
        sender_jid = f"{digits}@s.whatsapp.net"

        storage.db.execute(
            """INSERT INTO raw_messages
               (tenant_id, group_name, sender, sender_jid, sender_phone, message, message_type,
                source, timestamp, raw_payload, message_uid, delivery_status, synced_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                org_id,
                req.remote_jid or sender_jid,
                "You",
                sender_jid,
                digits,
                text,
                "text",
                "WABA_OUTBOUND",
                now_iso,
                json.dumps({"waba_message_id": result.get("message_id", ""), "to": digits}),
                f"waba-{result.get('message_id', '') or int(time.time() * 1000)}",
                "sent" if result.get("success") else None,
                now_iso,
                now_iso,
            ),
        )
    except Exception as exc:
        print(f"[waba-send] failed to store outbound message: {exc}", flush=True)

    try:
        _waba_session_update(chat_id, direction="outbound")
    except Exception:
        pass

    try:
        storage.log_activity(
            action="waba_message_sent" if result.get("success") else "waba_message_failed",
            target_type="waba_outbound",
            target_id=req.to,
            status="sent" if result.get("success") else "failed",
            details={
                "to": req.to,
                "text_preview": text[:200],
                "message_id": result.get("message_id", ""),
                "error": result.get("error", ""),
            },
        )
    except Exception:
        pass

    status_code = 200 if result.get("success") else 502
    return JSONResponse(status_code=status_code, content=result)


@router.post("/api/business-api/team")
async def business_api_add_team_member(req: BusinessApiTeamMemberRequest, user: dict = Depends(require_user)):
    name = req.name.strip()
    mobile = _mobile_digits(req.mobile_number)
    if not name:
        raise HTTPException(400, "Name is required")
    if len(mobile) < 10:
        raise HTTPException(400, "Valid mobile number is required")
    if req.role not in COMPANION_ROLES:
        raise HTTPException(400, "Invalid role")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        cur = storage.db.execute(
            """INSERT INTO business_api_team_members
               (name, mobile_number, role, assigned_markets, active, waba_identity, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                name,
                mobile,
                req.role,
                json.dumps(req.assigned_markets),
                1 if req.active else 0,
                req.waba_identity.strip(),
                now,
                now,
            ),
        )
        storage.db.execute(
            """INSERT INTO business_api_audit_log
               (team_member_id, action, target_type, target_id, status, details, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (cur.lastrowid, "team_member_registered", "team_member", str(cur.lastrowid), "logged", "{}", now),
        )
    except Exception as exc:
        raise HTTPException(400, f"Could not add team member: {exc}")
    row = storage.db.execute("SELECT * FROM business_api_team_members WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _business_api_member(row)


@router.post("/api/sync/history-backfill")
async def sync_history_backfill(limit: int = 25, count: int = 50, user: dict = Depends(require_user)):
    limit = max(1, min(int(limit or 25), 100))
    count = max(1, min(int(count or 50), 50))
    errors = []
    async with httpx.AsyncClient(timeout=35) as client:
        for base_url in _ingestor_urls():
            try:
                resp = await client.post(
                    f"{base_url}/history/backfill",
                    params={"broker_id": "default", "limit": limit, "count": count},
                    headers=_ingestor_auth_headers(),
                )
                payload = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"message": resp.text}
                return {"ok": resp.status_code < 300, "status_code": resp.status_code, "ingestor_url": base_url, **payload}
            except httpx.RequestError as e:
                errors.append(f"{base_url}: {e}")
    return {"ok": False, "message": "Cannot reach ingestor", "errors": errors}


@router.delete("/api/whatsapp/{conn_id}")
async def remove_org_whatsapp(conn_id: int, user: dict = Depends(require_user)):
    row = storage.get_whatsapp_connection_unscoped(conn_id)
    if not row:
        raise HTTPException(404, "Connection not found")
    await _require_org_permission(user, str(row["organization_id"]), "manage_whatsapp")
    broker_id = row.get("broker_id", "")
    if broker_id:
        async with httpx.AsyncClient(timeout=10) as client:
            for base_url in _ingestor_urls():
                try:
                    await client.post(
                        f"{base_url}/disconnect?broker_id={broker_id}", headers=_ingestor_auth_headers()
                    )
                    break
                except httpx.RequestError:
                    continue
    ok = storage.remove_org_whatsapp_connection(conn_id)
    return {"ok": ok}


@router.get("/api/phones")
async def list_phones(
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
    include_live: bool = True,
):
    org_id = await _request_organization_id(user, tenant_id)
    try:
        phones = await asyncio.to_thread(storage.list_org_whatsapp_connections, org_id)
        directory_entries = await asyncio.to_thread(
            storage.list_org_whatsapp_phone_directory, org_id
        )
    except Exception as exc:
        _logger.error("WhatsApp phone lookup failed for org %s: %s", org_id, exc)
        raise HTTPException(503, "Phone list is temporarily unavailable") from exc
    # Duplicate-provisioning races from older deployments could leave short
    # numeric values behind. They are not valid WhatsApp identities and must
    # not render as cards or consume the workspace's three-number capacity.
    # The cleanup migration removes these rows; this guard keeps the UI safe
    # while production catches up.
    def usable_saved_phone(row: dict) -> bool:
        value = str(row.get("phone_number") or "").strip()
        if not value or value.startswith("Unpaired:"):
            return True
        return len("".join(ch for ch in value if ch.isdigit())) >= 10

    phones = [phone for phone in phones if usable_saved_phone(phone)]
    ingestor_statuses = {}
    ingestor_reachable = False
    ingestor_error = ""
    if include_live:
        ingestor_statuses, ingestor_reachable, ingestor_error = await _merged_ingestor_list(timeout=2)
        now = time.time()
        for broker_id, (cached_status, seen_at) in _broker_live_statuses.items():
            if broker_id not in ingestor_statuses and now - seen_at <= 45:
                ingestor_statuses[broker_id] = cached_status
    directory_by_broker = {
        str(entry.get("broker_id") or ""): entry
        for entry in directory_entries
        if str(entry.get("broker_id") or "")
    }
    result = []
    for phone in phones:
        broker_id = phone.get("broker_id", "")
        registered = directory_by_broker.get(str(broker_id), {})
        status = ingestor_statuses.get(broker_id)
        has_live_status = ingestor_reachable or status is not None
        status = status or {}
        # Do not let a transient status number become the apparent identity of
        # an unpaired connection. A WhatsApp number is authoritative only once
        # the broker session is connected (PairSuccess/open), not while QR/code
        # setup or a stale device is being reconciled.
        live_phone = status.get("phone_number") if status.get("connected") else ""
        result.append({
            **phone,
            "connected": bool(status.get("connected")) if has_live_status else None,
            "connection_state": status.get(
                "connection_state", "stopped" if ingestor_reachable else "unavailable"
            ),
            "phone_number_live": live_phone or phone.get("phone_number", ""),
            # The connection number becomes an internal Unpaired:* marker after
            # reset. Keep the owner's saved directory identity available so the
            # UI can explain and prefill the next pairing step without exposing
            # that implementation detail.
            "registered_phone_number": registered.get("phone_number", ""),
            "registered_display_label": registered.get("display_label", ""),
            "display_name": status.get("display_name") or phone.get("instance_name", ""),
            "connected_since": status.get("connected_since", ""),
            "last_message_at": status.get("last_message_at", ""),
            "qr_available": status.get("qr_available", False),
            "total_messages_received": status.get("total_messages_received", 0),
            "live_status_available": has_live_status,
            "live_status_error": "" if has_live_status else ingestor_error,
        })
    return {"phones": result}


@router.post("/api/phones")
async def create_phone(
    body: dict,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    try:
        import uuid as _uuid
        phone_number = body.get("phone_number", "").strip()
        instance_name = body.get("instance_name", "").strip()
        org_id = await _request_organization_id(user, tenant_id)
        await _require_org_permission(user, org_id, "manage_whatsapp")
        existing_phones = await asyncio.to_thread(storage.list_org_whatsapp_connections, org_id)
        if not phone_number:
            placeholder = next((row for row in existing_phones if (
                not str(row.get("phone_number") or "").strip()
                or str(row.get("phone_number") or "").startswith("Unpaired")
            )), None)
            if placeholder:
                updates: dict = {}
                if instance_name and not placeholder.get("instance_name"):
                    updates["instance_name"] = instance_name
                if updates:
                    updated = storage.update_org_whatsapp_connection(placeholder["id"], updates)
                    if updated:
                        placeholder = updated
                broker_id = placeholder.get("broker_id", "")
                if broker_id:
                    await _first_ingestor_response("POST", "/connect", timeout=10, headers=_ingestor_broker_headers(broker_id))
                return placeholder
        if len(existing_phones) >= 3:
            raise HTTPException(400, "Maximum 3 phones per organization")
        broker_id = f"phone-{_uuid.uuid4().hex[:12]}"
        if not phone_number:
            phone_number = f"Unpaired:{broker_id}"
        result = storage.add_org_whatsapp_connection(org_id, phone_number, instance_name, broker_id)
        if not result:
            raise HTTPException(400, "Failed to create phone")
        await _first_ingestor_response("POST", "/connect", timeout=10, headers=_ingestor_broker_headers(broker_id))
        return result
    except HTTPException:
        raise
    except Exception as e:
        if "unique" in str(e).lower() or "duplicate" in str(e).lower():
            raise HTTPException(400, "A phone with this number already exists in your organization")
        raise HTTPException(500, f"Failed to create phone: {str(e)}")


@router.get("/api/phones/{phone_id}")
async def get_phone(
    phone_id: int,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    org_id = await _request_organization_id(user, tenant_id)
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = phone.get("broker_id", "")
    status = await _best_ingestor_status_for_broker(broker_id, timeout=2)
    has_live_status = bool(status)
    live_phone = status.get("phone_number") if status.get("connected") else ""
    return {
        **phone,
        "connected": bool(status.get("connected")) if has_live_status else None,
        "connection_state": status.get("connection_state", "unknown"),
        "phone_number_live": live_phone or phone.get("phone_number", ""),
        "display_name": status.get("display_name") or phone.get("instance_name", ""),
        "connected_since": status.get("connected_since", ""),
        "last_message_at": status.get("last_message_at", ""),
        "qr_available": status.get("qr_available", False),
        "qr": status.get("qr", ""),
        "pairing_error": status.get("pairing_error", ""),
        "total_messages_received": status.get("total_messages_received", 0),
        "live_status_available": has_live_status,
    }


@router.patch("/api/phones/{phone_id}")
async def update_phone(
    phone_id: int,
    body: dict,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    await _scoped_phone(phone_id, org_id)
    allowed = {"instance_name", "self_chat_enabled"}
    updates = {key: body[key] for key in allowed if key in body}
    if "instance_name" in updates:
        updates["instance_name"] = str(updates["instance_name"]).strip()[:100]
    if "self_chat_enabled" in updates and not isinstance(updates["self_chat_enabled"], bool):
        raise HTTPException(400, "self_chat_enabled must be a boolean")
    if not updates:
        raise HTTPException(400, "No valid fields to update")
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    result = await asyncio.to_thread(storage.update_org_whatsapp_connection, phone_id, updates)
    if not result:
        raise HTTPException(404, "Phone not found")
    return result


@router.delete("/api/phones/{phone_id}")
async def delete_phone(
    phone_id: int,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = phone.get("broker_id", "")
    if broker_id:
        _, cleanup_response = await _first_ingestor_response(
            "POST", "/delete-session", timeout=25, headers=_ingestor_broker_headers(broker_id)
        )
        try:
            cleanup = cleanup_response.json() if cleanup_response is not None else {}
        except Exception:
            cleanup = {}
        if (
            cleanup_response is None
            or cleanup_response.status_code != 200
            or not isinstance(cleanup, dict)
            or cleanup.get("credentials_deleted") is not True
            or cleanup.get("mapping_deleted") is not True
            or not cleanup.get("reset_at")
        ):
            raise HTTPException(502, "WhatsApp session cleanup is not confirmed. The phone was not removed. Contact support; do not repeat removal.")
    ok = await asyncio.to_thread(storage.remove_org_whatsapp_connection, phone_id)
    if not ok:
        raise HTTPException(500, "Phone could not be removed from the workspace")
    return {"ok": True}


@router.post("/api/phones/{phone_id}/reset")
async def reset_phone(
    phone_id: int,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = phone.get("broker_id", "")
    running = _phone_reset_tasks.get(phone_id)
    if running and not running.done():
        return {
            "ok": True,
            "accepted": True,
            "message": "WhatsApp reset is already in progress.",
        }

    async def perform_reset() -> None:
        try:
            await _perform_phone_reset(phone_id, broker_id)
        except Exception:
            _logger.exception("WhatsApp reset failed in background for phone_id=%s", phone_id)
        finally:
            _phone_reset_tasks.pop(phone_id, None)

    task = asyncio.create_task(perform_reset())
    _phone_reset_tasks[phone_id] = task
    return {
        "ok": True,
        "accepted": True,
        "message": "Reset started. Waiting for WhatsApp credentials to be cleared.",
    }


async def _perform_phone_reset(phone_id: int, broker_id: str) -> dict:
    # WhatsMeow Logout can take up to its 20-second context deadline before
    # deleting the local device. The old 10-second proxy timeout caused the
    # dashboard reset button to report failure even though reset was still in
    # progress (or had already wiped the credentials).
    # Stay below the public API proxy timeout. WhatsMeow's remote logout has a
    # 20-second deadline; a 25-second API wait leaves enough time to return a
    # JSON error instead of an unhelpful gateway 502 without CORS headers.
    _, resp = await _first_ingestor_response("POST", "/reset", timeout=25, headers=_ingestor_broker_headers(broker_id))
    if resp is not None and resp.status_code == 200:
        try:
            receipt = resp.json()
        except ValueError:
            receipt = {}
        if not receipt.get("credentials_deleted") or not receipt.get("mapping_deleted"):
            raise HTTPException(502, "WhatsApp reset was not confirmed by the ingestor")
        # Do not let the 45-second in-memory live-status fallback show the
        # pre-reset connected session while the ingestor transitions to pairing.
        _broker_live_statuses.pop(broker_id, None)
        # Reset means the linked-device identity is no longer authoritative.
        # Clear the persisted canonical number as well, otherwise the UI can
        # show (and lock) an old device number and reject the next owner's
        # pairing request as a different phone. PairSuccess is the only event
        # allowed to write the next canonical number back to this row.
        cleared_connection = await asyncio.to_thread(
            storage.update_org_whatsapp_connection,
            phone_id,
            {
                "phone_number": f"Unpaired:{broker_id}",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        if not cleared_connection:
            raise HTTPException(
                502,
                "WhatsApp credentials were cleared, but the connection could not be prepared for a new phone number. Refresh and try reset once more.",
            )
        remote_unlink_confirmed = bool(receipt.get("whatsapp_unlinked"))
        message = (
            "WhatsApp linked device and session credentials were removed. Pairing is now required."
            if remote_unlink_confirmed
            else "Saved WhatsApp session credentials were removed. Pair again now; remove PropAI from WhatsApp Linked Devices if it is still listed."
        )
        return {
            "ok": True,
            "message": message,
            "reset_at": receipt.get("reset_at"),
            "pairing_required": bool(receipt.get("pairing_required")),
            "remote_unlink_confirmed": remote_unlink_confirmed,
            "remote_unlink_warning": receipt.get("remote_unlink_warning") or None,
            "phone_number_cleared": True,
        }
    raise HTTPException(502, _ingestor_failure_message(resp))


@router.post("/api/phones/{phone_id}/disconnect")
async def disconnect_phone(
    phone_id: int,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = phone.get("broker_id", "")
    try:
        _, resp = await _first_ingestor_response("POST", "/disconnect", timeout=10, headers=_ingestor_broker_headers(broker_id))
    except Exception as exc:
        raise HTTPException(502, f"WhatsApp service error: {exc}") from exc
    if resp is not None and resp.status_code == 200:
        return {"ok": True, "message": "Phone disconnected"}
    raise HTTPException(502, _ingestor_failure_message(resp))


@router.post("/api/phones/{phone_id}/connect")
async def connect_phone(
    phone_id: int,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = phone.get("broker_id", "")
    if not broker_id:
        raise HTTPException(400, "Phone is missing broker_id")
    _, resp = await _first_ingestor_response("POST", "/connect", timeout=10, headers=_ingestor_broker_headers(broker_id))
    if resp is not None and resp.status_code == 200:
        return resp.json()
    raise HTTPException(502, _ingestor_failure_message(resp))


@router.post("/api/sync/status")
async def sync_status_update(request: Request):
    """Receive connection status from the WhatsApp ingestor."""
    global _memory_status, _previous_status
    expected_token = (
        os.getenv("PROPAI_INTERNAL_TOKEN", "").strip()
        or os.getenv("SUPABASE_SERVICE_KEY", "").strip()
    )
    supplied_token = request.headers.get("X-PropAI-Internal-Token", "").strip()
    if not expected_token:
        raise HTTPException(503, "Internal service authentication is not configured")
    if not hmac.compare_digest(supplied_token, expected_token):
        raise HTTPException(401, "Invalid internal service token")
    try:
        body = await request.json()
        _previous_status = _memory_status
        _memory_status = body
        _cache_connection_snapshot(body)
        broker_id = str(body.get("broker_id") or "").strip()
        previous_broker_entry = _broker_live_statuses.get(broker_id)
        previous_status = (
            previous_broker_entry[0]
            if previous_broker_entry and isinstance(previous_broker_entry[0], dict)
            else {}
        )
        if broker_id:
            _broker_live_statuses[broker_id] = (body, time.time())
        phone_number = str(body.get("phone_number") or "").strip()
        display_name = str(body.get("display_name") or "").strip()
        state_changed = (
            not previous_status
            or bool(previous_status.get("connected")) != bool(body.get("connected"))
            or str(previous_status.get("connection_state") or "")
            != str(body.get("connection_state") or "")
            or str(previous_status.get("phone_number") or "") != phone_number
            or str(previous_status.get("display_name") or "") != display_name
        )
        # Persist a number only after WhatsApp has authenticated this session.
        # Pairing/QR/reconnect updates can carry stale device metadata and must
        # never overwrite an unpaired connection's canonical number.
        if storage and broker_id and (display_name or (phone_number and body.get("connected"))) and state_changed:
            updates: dict[str, object] = {"is_active": True}
            # Every non-PropAI WhatsApp reconnect starts a fresh interactive
            # group audit. The completion flag prevents this from repeating on
            # every status heartbeat; it is cleared only on a real reconnect.
            if body.get("connected") and not previous_status.get("connected"):
                if broker_id == "phone-54ee9be74224":
                    updates["group_audit_required"] = False
                else:
                    updates["group_audit_required"] = True
                    updates["group_audit_completed_at"] = None
            if phone_number and body.get("connected"):
                updates["phone_number"] = phone_number
            if display_name:
                updates["instance_name"] = display_name
            try:
                await asyncio.to_thread(
                    storage.update_org_whatsapp_connection_by_broker_id,
                    broker_id,
                    updates,
                )
            except Exception as exc:
                print(f"[sync/status] persist failed for broker {broker_id}: {exc}", flush=True)
            if body.get("connected") and phone_number and not previous_status.get("connected"):
                try:
                    from routers.referrals import reward_referral_for_broker
                    await asyncio.to_thread(reward_referral_for_broker, broker_id, phone_number)
                except Exception as exc:
                    print(f"[sync/status] referral reward skipped for broker {broker_id}: {exc}", flush=True)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}



async def _authorize_fixed_pairing_code(user: dict, org_id: str, phone_id: int, broker_id: str, normalized_phone: str) -> bool:
    """Shared pairing code gate. Refuses with a retry message, never a random code."""
    holders = None
    try:
        rows = await asyncio.to_thread(storage.list_all_whatsapp_connections)
        target = pairing_fixed_code.digits(normalized_phone)
        holders = sum(
            1 for row in rows
            if str(row.get("organization_id") or "") != str(org_id)
            and pairing_fixed_code.digits(row.get("phone_number")) == target
        )
    except Exception as exc:
        _logger.error("Fixed pairing code number lookup failed: %s", exc)
    # Per-number single-flight and rate limits are enforced by the ingestor (a
    # single process). The API runs several worker processes, so only the
    # stateless checks below are authoritative here.
    try:
        pairing_fixed_code.controls.authorize(
            user_id=user.get("id"), org_id=org_id, broker_id=broker_id,
            phone=normalized_phone, other_org_holders=holders,
        )
    except pairing_fixed_code.FixedCodeRefused as refused:
        raise HTTPException(refused.status, refused.message) from refused
    return True


@router.post("/api/phones/{phone_id}/pair-code")
async def pair_code_phone(
    phone_id: int,
    body: dict,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = phone.get("broker_id", "")
    if not broker_id:
        raise HTTPException(400, "Phone is missing broker_id")
    phone_number = body.get("phone", "").strip()
    if not phone_number:
        raise HTTPException(400, "phone number is required")
    normalized_phone = _normalized_whatsapp_phone(phone_number)
    if not normalized_phone:
        raise HTTPException(400, "Enter a valid WhatsApp phone number with country code")
    # Never turn a live linked device into a pairing session. A pairing code is
    # only valid after an explicit reset has removed PropAI's linked-device
    # credentials; disconnecting a live session here can make a healthy phone
    # appear logged out and risks an unnecessary re-pair.
    live_status = await _best_ingestor_status_for_broker(broker_id, timeout=2)
    if live_status and live_status.get("connected"):
        raise HTTPException(
            409,
            "This WhatsApp phone is already connected. Use Reset & re-pair only if you intentionally want to remove PropAI's linked-device session.",
        )
    # A connected card is bound to its authenticated WhatsApp account. A
    # disconnected/unpaired card may still carry an old persisted identity
    # from a prior device session, however; allow its authorized workspace
    # owner to replace that stale identity through the explicit pairing flow.
    # WhatsApp itself still verifies control of the new number before pairing.
    connection_phone = _normalized_whatsapp_phone(phone.get("phone_number"))
    if connection_phone and normalized_phone != connection_phone:
        cleared_connection = await asyncio.to_thread(
            storage.update_org_whatsapp_connection,
            phone_id,
            {
                "phone_number": f"Unpaired:{broker_id}",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        if not cleared_connection:
            raise HTTPException(502, "Could not prepare this disconnected phone for a new pairing request")
        phone = cleared_connection
    existing_phones = await asyncio.to_thread(storage.list_org_whatsapp_connections, org_id)
    duplicate = next(
        (
            row for row in existing_phones
            if int(row.get("id") or 0) != phone_id
            and _normalized_whatsapp_phone(row.get("phone_number")) == normalized_phone
        ),
        None,
    )
    if duplicate:
        raise HTTPException(
            409,
            f"This WhatsApp number is already saved as {duplicate.get('instance_name') or 'another phone'}. "
            "Remove this empty phone card instead of pairing the same number twice.",
        )
    fixed_code_ok = False
    if pairing_fixed_code.enabled():
        running_now = _phone_pair_tasks.get(phone_id)
        if not (running_now and not running_now.done()):
            fixed_code_ok = await _authorize_fixed_pairing_code(user, org_id, phone_id, broker_id, normalized_phone)
    fetch_func = _first_ingestor_response
    if fetch_func is None:
        raise HTTPException(502, "WhatsApp ingestor is not configured. Check PROPAI_INGESTOR_URL.")

    running = _phone_pair_tasks.get(phone_id)
    if running and not running.done():
        return {"ok": True, "accepted": True, "state": "generating"}

    _phone_pair_results[phone_id] = {
        "ok": True,
        "state": "generating",
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    pair_attempt_id = await asyncio.to_thread(
        _safe_insert_pair_attempt, phone_id, org_id, broker_id
    )

    async def perform_pair_start() -> None:
        detail = ""
        last_code = ""

        async def _set_result(result: dict) -> None:
            _phone_pair_results[phone_id] = result
            await asyncio.to_thread(_safe_update_pair_attempt, pair_attempt_id, result)

        try:
            for attempt in range(1, _PAIR_START_MAX_ATTEMPTS + 1):
                if attempt > 1:
                    await asyncio.sleep(_PAIR_START_RETRY_DELAY)
                base_url, resp = await fetch_func(
                    "POST", "/pair-code/start", timeout=10,
                    headers={**_ingestor_broker_headers(broker_id), **({"X-Pairing-Fixed-Code": "1"} if fixed_code_ok else {})},
                    json={"phone": phone_number},
                )
                if resp is None:
                    if base_url:
                        # The POST may have reached the ingestor before its reply
                        # timed out. Keep polling status instead of replaying the
                        # mutation or presenting a false terminal error.
                        await _set_result({
                            "ok": True,
                            "state": "generating",
                            "start_confirmation_pending": True,
                        })
                        return
                    raise RuntimeError("WhatsApp ingestor did not respond")
                if resp.status_code in {200, 202}:
                    result = resp.json()
                    if not isinstance(result, dict):
                        raise RuntimeError("WhatsApp ingestor returned an invalid response")
                    result.setdefault("ok", True)
                    result.setdefault("state", "generating")
                    await _set_result(result)
                    return
                detail = (
                    _ingestor_failure_message(resp)
                    if callable(_ingestor_failure_message)
                    else f"WhatsApp service returned HTTP {resp.status_code}"
                )
                last_code = _response_error_code(resp)
                if resp.status_code != 409 or last_code == "pairing_number_busy":
                    raise _CodedPairError(detail, _response_error_code(resp))
                # A 409 from /pair-code/start means the broker session is still
                # releasing or the setup window expired against a slow database.
                # Both clear on their own, so keep the dashboard in "generating"
                # and try again instead of making the operator click a second time.
                _logger.warning(
                    "WhatsApp pairing start attempt %s/%s rejected for phone_id=%s: %s",
                    attempt, _PAIR_START_MAX_ATTEMPTS, phone_id, detail,
                )
                await _set_result({
                    "ok": True,
                    "state": "generating",
                    "pairing_attempt": attempt + 1,
                })
            await _set_result({
                "ok": False,
                "state": "pairing_error",
                "pairing_error": detail or "WhatsApp did not accept the pairing request. Wait a minute, then request one new code.",
                "pairing_error_code": last_code,
            })
        except Exception as exc:
            _logger.exception("WhatsApp pairing start failed in background for phone_id=%s", phone_id)
            await _set_result({
                "ok": False,
                "state": "pairing_error",
                "pairing_error": str(exc),
                "pairing_error_code": getattr(exc, "code", ""),
            })
        finally:
            _phone_pair_tasks.pop(phone_id, None)

    task = asyncio.create_task(perform_pair_start())
    _phone_pair_tasks[phone_id] = task
    return {"ok": True, "accepted": True, "state": "generating"}


@router.get("/api/phones/{phone_id}/pair-code/status")
async def pair_code_status(
    phone_id: int,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    """Return the short-lived code-generation state without holding a request open."""
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = str(phone.get("broker_id") or "").strip()
    if not broker_id:
        raise HTTPException(400, "Phone is missing broker_id")
    local_result = _phone_pair_results.get(phone_id, {})
    if not local_result:
        # The start ran on another worker (per-process memory) or this worker
        # restarted. Fall back to the durable attempt row so a poll never sees
        # a blank state or a false 502 for an in-flight pairing.
        local_result = await asyncio.to_thread(_persisted_pair_result, phone_id)
    _, resp = await _first_ingestor_response(
        "GET", "/pair-code/status", timeout=5, headers=_ingestor_broker_headers(broker_id)
    )
    if resp is not None and resp.status_code == 200:
        try:
            remote_result = resp.json()
        except ValueError as exc:
            raise HTTPException(502, f"Ingestor returned invalid pairing status: {exc}")
        remote_state = str(remote_result.get("state") or "").strip().lower()
        # A background POST can time out after the ingestor accepted it. Trust
        # a useful live session over the stale local timeout/conflict result.
        if remote_result.get("pairing_code") or remote_state not in {"", "not_started", "unknown"}:
            if str(remote_result.get("state") or "") != str(local_result.get("state") or ""):
                await asyncio.to_thread(_safe_mirror_latest_pair_attempt, phone_id, remote_result)
            _phone_pair_results[phone_id] = remote_result
            return remote_result
        if local_result.get("state") == "pairing_error":
            return local_result
        # A background start retries a transient 409 while the ingestor still
        # reports not_started. Report the in-flight local state so the dashboard
        # keeps polling instead of treating the retry window as a terminal error.
        running_pair = _phone_pair_tasks.get(phone_id)
        if (running_pair and not running_pair.done()) or local_result.get("pairing_attempt"):
            return local_result or {"ok": True, "state": "generating"}
        return remote_result
    if local_result.get("state") == "pairing_error":
        return local_result
    running = _phone_pair_tasks.get(phone_id)
    if running and not running.done():
        return local_result or {"ok": True, "state": "generating"}
    raise HTTPException(502, _ingestor_failure_message(resp))


@router.post("/api/phones/{phone_id}/pair-qr")
async def pair_qr_phone(
    phone_id: int,
    user: dict = Depends(require_user),
    tenant_id: str | None = Depends(get_tenant_context),
):
    """Start QR pairing for an authorized, disconnected workspace phone."""
    org_id = await _request_organization_id(user, tenant_id)
    await _require_org_permission(user, org_id, "manage_whatsapp")
    phone = await _scoped_phone(phone_id, org_id)
    broker_id = str(phone.get("broker_id") or "").strip()
    if not broker_id:
        raise HTTPException(400, "Phone is missing broker_id")

    live_status = await _best_ingestor_status_for_broker(broker_id, timeout=2)
    if live_status and live_status.get("connected"):
        raise HTTPException(409, "This WhatsApp phone is already connected.")
    if _first_ingestor_response is None:
        raise HTTPException(502, "WhatsApp ingestor is not configured. Check PROPAI_INGESTOR_URL.")

    _, resp = await _first_ingestor_response(
        "POST", "/pair-qr/start", timeout=10,
        headers=_ingestor_broker_headers(broker_id),
    )
    if resp is not None and resp.status_code in {200, 202}:
        try:
            result = resp.json()
        except ValueError as exc:
            raise HTTPException(502, f"Ingestor returned invalid QR pairing response: {exc}") from exc
        return {"ok": True, "state": "generating_qr", **result}
    raise HTTPException(502, _ingestor_failure_message(resp))
