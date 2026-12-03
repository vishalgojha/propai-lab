"""Setup-reminder emails to signed-up owners who have not connected WhatsApp.

SENDING IS OFF unless SIGNUP_REMINDERS_ENABLED=true AND the caller passes
dry_run=false. Default is a dry run that returns counts only (no addresses).
Two emails at most per workspace: day 1 and day 3 after signup, only while no
active WhatsApp connection exists, never after the owner unsubscribes.
No group or message content is ever included.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import os
import uuid as uuidlib
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from config import FRONTEND_URL
from routers.common import storage

router = APIRouter(tags=["signup-reminders"])
_log = logging.getLogger(__name__)

STAGES = {"day1": timedelta(days=1), "day3": timedelta(days=3)}
MAX_AGE = timedelta(days=10)  # never mail old signups that were never nudged
BATCH_CAP = 25


def _secrets() -> list[str]:
    return [v for v in (os.getenv("PROPAI_INTERNAL_TOKEN", "").strip(), os.getenv("SUPABASE_SERVICE_KEY", "").strip()) if v]


def _check_token(request: Request) -> None:
    supplied = request.headers.get("x-propai-internal-token", "").strip()
    if not supplied or not any(hmac.compare_digest(supplied, s) for s in _secrets()):
        raise HTTPException(401, "Service authentication required")


def unsubscribe_token(org_id: str) -> str:
    """Legacy hex token for links sent before Dec 3 2026. Kept so those
    already-delivered unsubscribe links keep working."""
    secrets = _secrets()
    key = (secrets[0] if secrets else "").encode()
    return hmac.new(key, f"reminder-optout:{org_id}".encode(), hashlib.sha256).hexdigest()[:32]


_COMPACT_SIG_BYTES = 12


def compact_unsubscribe_token(org_id: str) -> str:
    """Self-contained short token: the workspace id plus a truncated HMAC
    signature, base64url encoded. No query string, no separate org param."""
    secrets = _secrets()
    key = (secrets[0] if secrets else "").encode()
    raw = uuidlib.UUID(org_id).bytes
    sig = hmac.new(key, b"reminder-optout:" + raw, hashlib.sha256).digest()[:_COMPACT_SIG_BYTES]
    return base64.urlsafe_b64encode(raw + sig).decode().rstrip("=")


def parse_compact_unsubscribe_token(token: str) -> str | None:
    """Return the workspace id for a valid compact token, else None."""
    try:
        blob = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    except Exception:
        return None
    if len(blob) != 16 + _COMPACT_SIG_BYTES:
        return None
    raw, sig = blob[:16], blob[16:]
    secrets = _secrets()
    key = (secrets[0] if secrets else "").encode()
    expected = hmac.new(key, b"reminder-optout:" + raw, hashlib.sha256).digest()[:_COMPACT_SIG_BYTES]
    if not hmac.compare_digest(sig, expected):
        return None
    return str(uuidlib.UUID(bytes=raw))


def unsubscribe_url(org_id: str) -> str:
    base = os.getenv("PROPAI_API_PUBLIC_URL", "https://api.propai.live").rstrip("/")
    try:
        return f"{base}/u/r/{compact_unsubscribe_token(org_id)}"
    except ValueError:
        # Placeholder or legacy non-UUID id (e.g. the preview route): keep the
        # old query format so rendering never crashes.
        return f"{base}/api/public/reminders/unsubscribe?org={org_id}&t={unsubscribe_token(org_id)}"


def render_email(stage: str, org_id: str = "<workspace-id>") -> dict:
    connect = f"{FRONTEND_URL.rstrip('/')}/whatsapp"
    if stage == "day1":
        subject = "Connect WhatsApp to start using PropAI"
        intro = "Thanks for signing up for PropAI. Your account is ready, but WhatsApp is not connected yet, so PropAI has no group messages to search."
    else:
        subject = "Need help connecting WhatsApp to PropAI?"
        intro = "Your PropAI account still has no WhatsApp connected, so there is nothing to search yet. Connecting takes about two minutes."
    text = (
        f"Hi,\n\n{intro}\n\n"
        f"Connect here: {connect}\n"
        "Open the link, choose WhatsApp and enter your WhatsApp number with country code, then tap Get linking code. "
        "On your phone open WhatsApp > Settings > Linked devices > Link a device > Link with phone number instead, and type the code. "
        "You then pick which groups to save. You stay in control of that step.\n\n"
        "Stuck on pairing? Just reply to this email and I will help you personally.\n\n"
        "Vishal Ojha\nPropAI\n\n"
        f"Don't want these reminders? Unsubscribe: {unsubscribe_url(org_id)}"
    )
    return {"subject": subject, "text": text}


def _parse_ts(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except Exception:
        return None


def due_stage(created_at: datetime, now: datetime, sent: set[str]) -> str | None:
    """Return the stage to send now, or None. Pure, unit tested."""
    if "optout" in sent:
        return None
    age = now - created_at
    if age > MAX_AGE or age < STAGES["day1"]:
        return None
    if age >= STAGES["day3"] and "day3" not in sent:
        return "day3"
    if "day1" not in sent and "day3" not in sent:
        return "day1"
    return None


def _load_candidates() -> dict:
    orgs: list[dict] = []
    after_ts = after_id = None
    cutoff = datetime.now(timezone.utc) - MAX_AGE
    # Newest signups only: walk the keyset feed from the cutoff forward.
    after_ts, after_id = cutoff.isoformat(), "00000000-0000-0000-0000-000000000000"
    while True:
        page = storage.list_organizations_after(after_ts=after_ts, after_id=after_id, limit=100)
        orgs.extend(page)
        if len(page) < 100:
            break
        after_ts, after_id = str(page[-1]["created_at"]), str(page[-1]["id"])
    orgs = [o for o in orgs if o.get("is_active")]
    ids = [str(o["id"]) for o in orgs]
    connected: set[str] = set()
    ledger: dict[str, set[str]] = {}
    ledger_ok = True
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        rows = storage.client.table("org_whatsapp_connections").select("organization_id,is_active") \
            .in_("organization_id", chunk).execute().data or []
        connected |= {str(r["organization_id"]) for r in rows if r.get("is_active")}
        try:
            led = storage.client.table("signup_reminder_emails").select("organization_id,stage") \
                .in_("organization_id", chunk).execute().data or []
            for r in led:
                ledger.setdefault(str(r["organization_id"]), set()).add(r["stage"])
        except Exception:
            ledger_ok = False
    return {"orgs": orgs, "connected": connected, "ledger": ledger, "ledger_ok": ledger_ok}


def _plan(data: dict, now: datetime) -> list[tuple[dict, str]]:
    plan = []
    for o in data["orgs"]:
        oid = str(o["id"])
        if oid in data["connected"]:
            continue
        created = _parse_ts(o.get("created_at"))
        if not created:
            continue
        stage = due_stage(created, now, data["ledger"].get(oid, set()))
        if stage:
            plan.append((o, stage))
    return plan


async def _send(to: str, subject: str, text: str, org_id: str) -> bool:
    key = os.getenv("RESEND_API_KEY", "").strip()
    if not key:
        return False
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "from": os.getenv("PROPAI_EMAIL_FROM", "PropAI <hello@propai.live>"),
                "to": [to], "subject": subject, "text": text,
                "reply_to": os.getenv("PROPAI_REPLY_TO", "hello@propai.live"),
                "headers": {"List-Unsubscribe": f"<{unsubscribe_url(org_id)}>"},
            },
        )
    return r.status_code < 400


@router.get("/api/internal/signup-reminders/preview")
async def preview(request: Request):
    _check_token(request)
    return {s: render_email(s) for s in STAGES} | {"sending_enabled": os.getenv("SIGNUP_REMINDERS_ENABLED", "").lower() == "true"}


@router.post("/api/internal/signup-reminders/run")
async def run(request: Request, dry_run: bool = True):
    _check_token(request)
    return await run_cycle(dry_run)


async def reminder_loop() -> None:
    """Hourly sender. Does nothing unless SIGNUP_REMINDERS_ENABLED=true.

    Safe with several workers: the ledger row is inserted before sending and
    the (organization, stage) key rejects a second insert.
    """
    if os.getenv("SIGNUP_REMINDERS_TEST_SEND", "").lower() == "true":
        # One labelled test mail to the owner's own address only. Remove the env var after use.
        ok = await _send(
            "vishal@chaoscraftlabs.com",
            "TEST: PropAI email check (ignore)",
            "This is a test email from PropAI's email setup. Sender should show hello@propai.live and Reply should go to vishal@chaoscraftlabs.com. Nothing to do.",
            "00000000-0000-0000-0000-000000000000",
        )
        _log.info("Reminder test email sent=%s", ok)
    await asyncio.sleep(600)
    while True:
        try:
            if os.getenv("SIGNUP_REMINDERS_ENABLED", "").lower() == "true":
                result = await run_cycle(False)
                if result.get("sent") or result.get("failed"):
                    _log.info("Signup reminders: sent=%s failed=%s", result.get("sent"), result.get("failed"))
        except Exception:
            _log.warning("Signup reminder cycle failed", exc_info=True)
        await asyncio.sleep(3600)


async def run_cycle(dry_run: bool) -> dict:
    data = await asyncio.to_thread(_load_candidates)
    now = datetime.now(timezone.utc)
    plan = _plan(data, now)
    summary = {
        "dry_run": dry_run, "sending_enabled": os.getenv("SIGNUP_REMINDERS_ENABLED", "").lower() == "true",
        "active_workspaces_last_10_days": len(data["orgs"]), "already_connected": len(data["connected"]),
        "ledger_available": data["ledger_ok"],
        "due_day1": sum(1 for _, s in plan if s == "day1"), "due_day3": sum(1 for _, s in plan if s == "day3"),
        "sent": 0, "failed": 0, "skipped_no_email": 0,
    }
    if dry_run:
        return summary
    if not summary["sending_enabled"]:
        raise HTTPException(403, "Reminder sending is switched off")
    if not data["ledger_ok"]:
        raise HTTPException(409, "Reminder ledger table is missing; apply the migration first")
    batch = [p for p in plan][:BATCH_CAP]
    await asyncio.to_thread(storage._attach_admin_owner_details, [o for o, _ in batch])
    for o, stage in batch:
        email = str(o.get("owner_email") or "").strip().lower()
        if "@" not in email:
            summary["skipped_no_email"] += 1
            continue
        # Record first so a crash can never double-send.
        try:
            await asyncio.to_thread(lambda: storage.client.table("signup_reminder_emails").insert(
                {"organization_id": str(o["id"]), "stage": stage}).execute())
        except Exception:
            summary["failed"] += 1
            continue
        mail = render_email(stage, str(o["id"]))
        ok = await _send(email, mail["subject"], mail["text"], str(o["id"]))
        summary["sent" if ok else "failed"] += 1
    return summary



# ---- One-time catch-up for older signups (owner approved 2 Dec 2026, 2:36 PM) ----
CATCHUP_CAP = 40
_INTERNAL_DOMAINS = ("@chaoscraftlabs.com", "@propai.live")


def render_catchup(org_id: str = "<workspace-id>") -> dict:
    connect = f"{FRONTEND_URL.rstrip('/')}/whatsapp"
    text = (
        "Hi,\n\n"
        "A quick reminder: your PropAI account has no WhatsApp connected yet, so there are no group messages to search.\n\n"
        f"Connect here: {connect}\n"
        "Open the link, choose WhatsApp and enter your WhatsApp number with country code, then tap Get linking code. "
        "On your phone open WhatsApp > Settings > Linked devices > Link a device > Link with phone number instead, and type the code. "
        "You then pick which groups to save. You stay in control of that step.\n\n"
        "Want a hand? Reply to this email and I will send you an Instinct invite and help you connect, "
        "so you can set it all up together with me. Stuck on pairing? Reply too and I will help you personally.\n\n"
        "Vishal Ojha\nPropAI\n\n"
        f"Don't want these reminders? Unsubscribe: {unsubscribe_url(org_id)}"
    )
    return {"subject": "Your PropAI account is waiting for WhatsApp", "text": text}


def _load_older() -> dict:
    orgs: list[dict] = []
    after_ts, after_id = "1970-01-01T00:00:00+00:00", "00000000-0000-0000-0000-000000000000"
    while True:
        page = storage.list_organizations_after(after_ts=after_ts, after_id=after_id, limit=100)
        orgs.extend(page)
        if len(page) < 100:
            break
        after_ts, after_id = str(page[-1]["created_at"]), str(page[-1]["id"])
    cutoff = datetime.now(timezone.utc) - MAX_AGE
    total = len(orgs)
    orgs = [o for o in orgs if o.get("is_active") and (_parse_ts(o.get("created_at")) or cutoff) < cutoff]
    ids = [str(o["id"]) for o in orgs]
    connected: set[str] = set()
    ledger: dict[str, set[str]] = {}
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        rows = storage.client.table("org_whatsapp_connections").select("organization_id,is_active") \
            .in_("organization_id", chunk).execute().data or []
        connected |= {str(r["organization_id"]) for r in rows if r.get("is_active")}
        led = storage.client.table("signup_reminder_emails").select("organization_id,stage") \
            .in_("organization_id", chunk).execute().data or []
        for r in led:
            ledger.setdefault(str(r["organization_id"]), set()).add(r["stage"])
    return {"orgs": orgs, "connected": connected, "ledger": ledger, "total_orgs": total}


@router.post("/api/internal/signup-reminders/catchup")
async def catchup(request: Request, dry_run: bool = True, confirm: str = ""):
    """One-time email to older owners with no active WhatsApp connection. Counts only in the reply.

    Independent of SIGNUP_REMINDERS_ENABLED (the hourly sender stays off). A real send needs
    dry_run=false and confirm=send-catchup-once. The ledger row (stage day1) is written before each
    send, and anyone with any ledger row (sent, day3 or optout) is skipped, so nobody gets it twice.
    """
    _check_token(request)
    data = await asyncio.to_thread(_load_older)
    todo = [o for o in data["orgs"] if str(o["id"]) not in data["connected"] and not data["ledger"].get(str(o["id"]))]
    await asyncio.to_thread(storage._attach_admin_owner_details, todo)
    eligible, no_email, internal = [], 0, 0
    for o in todo:
        email = str(o.get("owner_email") or "").strip().lower()
        if "@" not in email:
            no_email += 1
        elif email.endswith(_INTERNAL_DOMAINS):
            internal += 1
        else:
            eligible.append((o, email))
    summary = {
        "dry_run": dry_run, "orgs_total": data["total_orgs"], "older_active": len(data["orgs"]),
        "older_connected": sum(1 for o in data["orgs"] if str(o["id"]) in data["connected"]),
        "older_opted_out": sum(1 for o in data["orgs"] if "optout" in data["ledger"].get(str(o["id"]), set())),
        "older_already_mailed": sum(1 for o in data["orgs"] if data["ledger"].get(str(o["id"])) and "optout" not in data["ledger"][str(o["id"])]),
        "no_owner_email": no_email, "internal_skipped": internal, "eligible": len(eligible), "sent": 0, "failed": 0,
    }
    if dry_run:
        return summary
    if confirm != "send-catchup-once":
        raise HTTPException(400, "confirm=send-catchup-once is required to send")
    if len(eligible) > CATCHUP_CAP:
        raise HTTPException(409, f"More than {CATCHUP_CAP} eligible; refusing")
    for o, email in eligible:
        try:
            await asyncio.to_thread(lambda: storage.client.table("signup_reminder_emails").insert(
                {"organization_id": str(o["id"]), "stage": "day1"}).execute())
        except Exception:
            summary["failed"] += 1
            continue
        mail = render_catchup(str(o["id"]))
        ok = await _send(email, mail["subject"], mail["text"], str(o["id"]))
        summary["sent" if ok else "failed"] += 1
    return summary


def _unsubscribed_page() -> str:
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Unsubscribed - PropAI</title></head>"
        '<body style="margin:0;font-family:system-ui,-apple-system,sans-serif;background:#09090b;color:#fafafa;'
        'display:flex;min-height:100vh;align-items:center;justify-content:center">'
        '<div style="text-align:center;max-width:26rem;padding:2rem">'
        '<div style="font-size:1.25rem;font-weight:700;letter-spacing:.02em">PropAI</div>'
        "<p>You are unsubscribed from PropAI setup reminders.</p>"
        '<p style="color:#a1a1aa;font-size:.875rem">You will not get these emails again. '
        "Your PropAI account and WhatsApp connection are unaffected.</p>"
        "</div></body></html>"
    )


async def _record_optout(org_id: str) -> None:
    try:
        await asyncio.to_thread(lambda: storage.client.table("signup_reminder_emails").upsert(
            {"organization_id": org_id, "stage": "optout"}, on_conflict="organization_id,stage").execute())
    except Exception:
        _log.warning("Reminder opt-out could not be saved", exc_info=True)
        raise HTTPException(503, "Could not save right now, please try again")


@router.get("/api/public/reminders/unsubscribe", response_class=HTMLResponse)
async def unsubscribe(org: str, t: str):
    """Legacy link format (org + hex token). Keep working: the Dec 2 catch-up
    batch and earlier reminders carry these URLs."""
    if not hmac.compare_digest(t, unsubscribe_token(org)):
        raise HTTPException(400, "Invalid link")
    await _record_optout(org)
    return _unsubscribed_page()


@router.get("/u/r/{token}", response_class=HTMLResponse)
async def unsubscribe_short(token: str):
    """Short branded unsubscribe link carried by new emails and the
    List-Unsubscribe header."""
    org_id = parse_compact_unsubscribe_token(token)
    if not org_id:
        raise HTTPException(400, "Invalid link")
    await _record_optout(org_id)
    return _unsubscribed_page()


@router.post("/u/r/{token}")
async def unsubscribe_short_one_click(token: str):
    """RFC 8058 one-click unsubscribe: mail clients POST here on the user's
    single tap. Same effect as opening the link."""
    org_id = parse_compact_unsubscribe_token(token)
    if not org_id:
        raise HTTPException(400, "Invalid link")
    await _record_optout(org_id)
    return {"ok": True}
