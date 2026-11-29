"""Broker-submitted raw posts: a broker's own assistant saves one pasted post.

Deliberately separate from WhatsApp capture. Rows are stored as source
BROKER_SUBMITTED, is_group false, extraction_suppressed true, and stay private
to the submitting workspace. Group capture rules (group selection plus consent)
do not apply and are not changed. No sharing to other brokers happens here.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime, timezone

SUBMITTED_SOURCE = "BROKER_SUBMITTED"
SUBMITTED_GROUP_LABEL = "Submitted by you"
MIN_TEXT = 10
MAX_TEXT = 8000
SHARE_PRIVATE = "private"
SHARE_BROKERS = "brokers"
SHARE_VERSION = "broker-submitted-post-share-v1"


def normalize_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or "")).replace("\r\n", "\n").replace("\r", "\n")
    value = "".join(ch for ch in value if ch == "\n" or ch == "\t" or unicodedata.category(ch)[0] != "C")
    return value.strip()


def text_hash(tenant_id: str, text: str) -> str:
    squashed = re.sub(r"\s+", " ", normalize_text(text)).lower()
    return hashlib.sha256(f"{tenant_id}\n{squashed}".encode("utf-8")).hexdigest()


def clean_label(value, limit: int) -> str | None:
    value = re.sub(r"\s+", " ", normalize_text(value or "")).strip()
    return value[:limit] or None


def build_row(tenant_id: str, text: str, *, poster_name=None, poster_phone=None, note=None,
              key_label: str = "", now: datetime | None = None) -> dict:
    """Return the raw_messages insert dict. Raises ValueError for unusable text."""
    clean = normalize_text(text)
    if len(clean) < MIN_TEXT:
        raise ValueError("Post text is too short to save")
    if len(clean) > MAX_TEXT:
        raise ValueError(f"Post text is longer than {MAX_TEXT} characters")
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = text_hash(tenant_id, clean)
    return {
        "tenant_id": tenant_id,
        "group_name": SUBMITTED_GROUP_LABEL,
        "sender": clean_label(poster_name, 120) or "Unknown poster",
        "message": clean,
        "message_hash": digest,
        # raw_messages.message_uid is NOT NULL in the live table; unique per workspace and text.
        "message_uid": f"{SUBMITTED_SOURCE}::{tenant_id}::{digest}",
        "message_type": "text",
        "timestamp": stamp,
        "synced_at": stamp,
        "source": SUBMITTED_SOURCE,
        "is_group": False,
        "processed": False,
        "extraction_suppressed": True,
        "raw_payload": {
            "submitted": True,
            # Claimed by the submitting assistant, not verified, never used as the sender identity.
            "claimed_poster_phone": clean_label(poster_phone, 32),
            "note": clean_label(note, 500),
            "submitted_via": clean_label(key_label, 80),
        },
    }


def public_post(row: dict, *, include_text: bool = True, shared: bool = False) -> dict:
    payload = row.get("raw_payload") if isinstance(row.get("raw_payload"), dict) else {}
    out = {
        "id": row.get("id"),
        "source": "broker_submitted",
        "private": not shared,
        "share_scope": SHARE_BROKERS if shared else SHARE_PRIVATE,
        "extraction": "off" if row.get("extraction_suppressed") else "requested",
        "submitted_at": row.get("timestamp"),
        "poster_name": row.get("sender"),
        "claimed_poster_phone": payload.get("claimed_poster_phone"),
        "note": payload.get("note"),
    }
    if include_text:
        out["text"] = row.get("message")
    return out
