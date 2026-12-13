"""Standalone extraction worker — polls for unprocessed raw messages.

Usage:
    python3 extraction_worker.py [--poll N]

Alternate to the per-webhook background thread; useful for production
deployments where the API server is scaled horizontally and a single
dedicated worker should own all extraction.
"""

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from threading import Lock

from extraction import get_storage, process_raw_message
from extraction_controls import extraction_allowed, source_context
from extraction_dedup import _cache_hash, should_skip
from extraction_scope import market_scope_skip_reason
from message_identity import is_protocol_event

POLL_INTERVAL = int(os.getenv("EXTRACTION_WORKER_POLL_SECONDS", "5"))
# Queue reads carry large raw_payload values and compete with extraction
# writes for the same database I/O budget. Bound deployment overrides too.
_configured_batch_size = int(os.getenv("EXTRACTION_WORKER_BATCH_SIZE", "50"))
BATCH_SIZE = max(1, min(100, _configured_batch_size))
MAX_RETRIES = int(os.getenv("EXTRACTION_WORKER_MAX_RETRIES", "5"))
# A raw message gets one wall-clock day to be parsed by default. This is durable
# in Supabase rather than an in-memory retry counter, so restarts do not reopen
# an unlimited retry loop. The window is configurable because the fast lane
# clears a bounded number of rows per hour: when more rows are queued inside the
# window than the lane can reach, a fixed 24 hours expires messages that were
# never attempted (1,000 rows were skipped this way on 2026-12-13).
_configured_retry_window = int(os.getenv("EXTRACTION_RETRY_WINDOW_HOURS", "24"))
EXTRACTION_RETRY_WINDOW_HOURS = max(1, min(720, _configured_retry_window))
EXPIRY_CLEANUP_INTERVAL_SECONDS = max(
    60.0, float(os.getenv("EXTRACTION_EXPIRY_CLEANUP_INTERVAL_SECONDS", "300"))
)
EXTRACTION_WORKER_BUILD = "typed-persistence-v4"

# Expiry cleanup is maintenance work. Keep it out of every five-second hot
# poll while still running it promptly in a long-lived worker process.
_last_expiry_cleanup_monotonic = 0.0

# Provider-side concurrency ceiling. Keep a hard upper bound, but honor an
# explicit deployment setting below it. The previous 24-slot clamp silently
# ignored Coolify values such as concurrency=50, making the runtime config
# misleading. Provider 429/cooldown handling remains the operational guard.
_configured_concurrency = int(os.getenv("EXTRACTION_WORKER_CONCURRENCY", "24"))
CONCURRENCY = max(1, min(100, _configured_concurrency))

# Keep fresh WhatsApp messages moving while the historical queue drains. The
# total remains CONCURRENCY; these knobs only divide the existing pool.
RECENT_WINDOW_HOURS = float(os.getenv("EXTRACTION_WORKER_RECENT_WINDOW_HOURS", "24"))
LIVE_ONLY = os.getenv("EXTRACTION_WORKER_LIVE_ONLY", "false").strip().lower() in {
    "1", "true", "yes", "on"
}
# Reply context is carried on each raw row, so extraction calls do not depend
# on shared mutable state from earlier rows in the same group. Keep an opt-in
# serial mode for incident debugging, but do not let one busy group collapse
# the whole provider pool by default.
SERIALIZE_GROUPS = os.getenv("EXTRACTION_WORKER_SERIALIZE_GROUPS", "false").strip().lower() in {
    "1", "true", "yes", "on"
}
# Exact-repost reconciliation is maintenance work, not part of the hot
# extraction loop. Keep it opt-in because the historical query can become
# expensive on a large raw_messages table and must never delay fresh posts.
RECONCILE_PENDING_ON_CYCLE = os.getenv(
    "EXTRACTION_WORKER_RECONCILE_PENDING_ON_CYCLE", "false"
).strip().lower() in {"1", "true", "yes", "on"}


def _configured_live_cutoff() -> datetime | None:
    """Parse an optional fixed live-only cutover timestamp once at startup."""
    value = os.getenv("EXTRACTION_WORKER_LIVE_CUTOFF_AT", "").strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            "EXTRACTION_WORKER_LIVE_CUTOFF_AT must be an ISO-8601 timestamp"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


LIVE_CUTOFF_AT = _configured_live_cutoff()
DRAIN_SUPPRESSED = os.getenv("EXTRACTION_WORKER_DRAIN_SUPPRESSED", "false").strip().lower() in {
    "1", "true", "yes", "on"
}
DRAIN_TENANT_ID = os.getenv("EXTRACTION_WORKER_DRAIN_TENANT_ID", "").strip() or None
# Split capacity evenly by default so a high-concurrency deployment cannot
# accidentally starve the historical backlog. Operators may still override
# both lane values explicitly for a deliberate freshness priority.
_default_fast_slots = max(1, CONCURRENCY // 2) if CONCURRENCY > 1 else 1
_requested_fast_slots = int(os.getenv("EXTRACTION_WORKER_FAST_LANE_SLOTS", str(_default_fast_slots)))
_requested_backlog_raw = os.getenv("EXTRACTION_WORKER_BACKLOG_LANE_SLOTS", "").strip()
if _requested_backlog_raw:
    # If both lane knobs are supplied, keep their sum within the existing
    # provider ceiling; explicit lane settings also raise the effective pool
    # when needed, so Coolify values are not silently ignored.
    _requested_backlog_slots = max(0, int(_requested_backlog_raw))
    CONCURRENCY = max(
        CONCURRENCY,
        min(100, _requested_fast_slots + _requested_backlog_slots),
    )
    BACKLOG_LANE_SLOTS = max(0, min(CONCURRENCY, _requested_backlog_slots))
    FAST_LANE_SLOTS = max(0, min(CONCURRENCY - BACKLOG_LANE_SLOTS, _requested_fast_slots))
else:
    if CONCURRENCY > 1:
        # Keep at least one slot available for backlog unless the deployment
        # has only one total provider slot, where a split is impossible.
        FAST_LANE_SLOTS = max(0, min(CONCURRENCY - 1, _requested_fast_slots))
    else:
        FAST_LANE_SLOTS = max(0, min(CONCURRENCY, _requested_fast_slots))
    BACKLOG_LANE_SLOTS = max(0, CONCURRENCY - FAST_LANE_SLOTS)

# Optional hard ceiling on cumulative extraction spend (USD), read from
# ai_usage_log.agent = 'extraction'.  When the budget is exhausted the
# worker stops pulling from the queue, so a one-time campaign (or a
# misbehaving provider) can never silently bill past a fixed amount.
# Unset/empty = unlimited.
_budget_raw = os.getenv("EXTRACTION_BUDGET_USD", "").strip()
EXTRACTION_BUDGET_USD = float(_budget_raw) if _budget_raw else None

WORKER_NAME = "extraction-worker"


def _is_stale_extraction_claim(exc: Exception) -> bool:
    """Return whether a fetched row lost eligibility before its atomic claim."""
    return "not available for extraction" in str(exc).lower()


def _heartbeat_payload(*, status: str, last_error: str | None = None, metrics: dict | None = None) -> dict:
    return {
        "worker_name": WORKER_NAME,
        "service_name": os.getenv("COOLIFY_RESOURCE_NAME", WORKER_NAME),
        "status": status,
        "heartbeat_at": datetime.now(timezone.utc).isoformat(),
        "runtime_version": (
            os.getenv("COOLIFY_COMMIT_SHA")
            or os.getenv("GIT_COMMIT_SHA")
            or os.getenv("COOLIFY_BRANCH")
            or EXTRACTION_WORKER_BUILD
        ),
        "last_error": last_error,
        "config": {
            "batch_size": BATCH_SIZE,
            "concurrency": CONCURRENCY,
            "poll_interval": POLL_INTERVAL,
            "max_retries": MAX_RETRIES,
            "recent_window_hours": RECENT_WINDOW_HOURS,
            "live_only": LIVE_ONLY,
            "live_cutoff_at": LIVE_CUTOFF_AT.isoformat() if LIVE_CUTOFF_AT else None,
            "fast_lane_slots": FAST_LANE_SLOTS,
            "backlog_lane_slots": BACKLOG_LANE_SLOTS,
            "serialize_groups": SERIALIZE_GROUPS,
            "metrics": metrics or {},
        },
    }


def _write_heartbeat(storage, *, status: str = "running", last_error: str | None = None, metrics: dict | None = None) -> None:
    storage.client.table("worker_heartbeats").upsert(
        _heartbeat_payload(status=status, last_error=last_error, metrics=metrics),
        on_conflict="worker_name",
    ).execute()


def _cumulative_extraction_spend(storage) -> float:
    """Sum of logged extraction cost from ai_usage_log (never raises)."""
    try:
        resp = storage.client.table("ai_usage_log").select("cost_usd").eq("agent", "extraction").execute()
        total = 0.0
        for row in (resp.data or []):
            try:
                total += float(row.get("cost_usd") or 0)
            except (TypeError, ValueError):
                continue
        return round(total, 6)
    except Exception:
        return 0.0


def remaining_budget(storage, budget: float | None) -> float | None:
    """None when unlimited, else budget minus cumulative spend (floor 0)."""
    if budget is None:
        return None
    return max(0.0, budget - _cumulative_extraction_spend(storage))


def row_value(row, key: str, default=None):
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def pre_llm_batch_key(row) -> str:
    """Return a deterministic exact-copy group key for an eligible row.

    This is deliberately content-only. Tenant, WhatsApp group, sender, and
    raw-message IDs remain attached to each row and are never collapsed into
    the key or discarded by batching.
    """
    return _cache_hash(str(row_value(row, "message") or ""))


def group_pre_llm_rows(rows) -> list[list]:
    """Partition eligible rows so exact copies share one extraction lane."""
    grouped: dict[str, list] = {}
    for row in rows:
        grouped.setdefault(pre_llm_batch_key(row), []).append(row)
    for batch in grouped.values():
        batch.sort(key=lambda row: (
            str(row_value(row, "timestamp") or ""),
            int(row_value(row, "id") or 0),
        ))
    return list(grouped.values())


def parse_json(value, default):
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return default
    return default


def context_from_raw(row) -> dict:
    raw_payload = parse_json(row_value(row, "raw_payload"), {})
    data = raw_payload.get("data", raw_payload) if isinstance(raw_payload, dict) else {}
    key = data.get("key", {}) if isinstance(data, dict) else {}
    sender_data = data.get("sender", {}) if isinstance(data, dict) else {}
    msg = data.get("message", {}) if isinstance(data, dict) else {}

    group = (
        key.get("remoteJid")
        or data.get("from")
        or row_value(row, "group_name")
        or ""
    )
    sender_jid = key.get("participant") or sender_data.get("id") or row_value(row, "sender_jid") or ""
    sender_name = sender_data.get("name") or data.get("pushName") or row_value(row, "sender") or ""
    sender_phone = row_value(row, "sender_phone") or ""
    message_uid = row_value(row, "message_uid") or f"{group}:{key.get('id') or row_value(row, 'id')}"

    return {
        "raw_id": int(row_value(row, "id") or 0),
        "sender_name": sender_name,
        "push_name": data.get("pushName") or sender_name,
        "sender_jid": sender_jid,
        "sender_phone": sender_phone,
        "message_hash": row_value(row, "message_hash") or "",
        "group": group,
        "group_name": row_value(row, "group_name") or "",
        "instance": data.get("instance") or raw_payload.get("instance") or "",
        "is_dm": str(group).endswith("@s.whatsapp.net") or str(group).endswith("@lid"),
        "message_uid": message_uid,
        "message_id": key.get("id") or "",
        "msg_text": row_value(row, "message") or "",
        "message_type": row_value(row, "message_type") or "",
        "msg": msg,
        "attachments": parse_json(row_value(row, "attachments"), []),
        "reply_context": parse_json(row_value(row, "reply_context"), {}),
        "tenant_id": row_value(row, "tenant_id") or "",
        "parent_message_id": row_value(row, "parent_message_id"),
        "split_index": row_value(row, "split_index"),
        "raw_payload": raw_payload,
        "timestamp": row_value(row, "timestamp") or "",
        "synced_at": row_value(row, "synced_at") or "",
        "event_id": row_value(row, "event_id") or "",
        "source": row_value(row, "source") or "WHATSAPP",
        "is_group": bool(row_value(row, "is_group", False)),
        "pipeline_version": row_value(row, "pipeline_version") or "",
    }


def recent_cutoff(now=None) -> str:
    """Return the UTC cutoff shared by both mutually-exclusive lane queries."""
    current = now or datetime.now(timezone.utc)
    if LIVE_ONLY and LIVE_CUTOFF_AT:
        return LIVE_CUTOFF_AT.isoformat()
    return (current - timedelta(hours=RECENT_WINDOW_HOURS)).isoformat()


# Rows that cannot be routed stay queued: a connection that is switched off
# today may be switched on tomorrow, and only Vishal decides that. They must not
# hold the front of the lane, so once a cycle meets them the lane resumes after
# the newest arrival it looked at. Two safeguards keep that honest:
#   - the position never moves past anything younger than the floor below, so a
#     message that arrives late (created_at can go slightly backwards when two
#     inserts commit out of order) surfaces within half an hour;
#   - the position never moves at all in a cycle where the connection table
#     could not be read, because a read failure is not a routing verdict.
_LANE_CURSOR = {"after": None, "after_id": None}
_LANE_CURSOR_FLOOR = timedelta(minutes=30)


def _advance_lane_cursor(lane_stats, now=None) -> None:
    """Move the lane past rows it looked at but could not route."""
    if not any(item.get("held", 0) for item in lane_stats):
        return
    if any(item.get("storage_error") for item in lane_stats):
        return
    newest = max(
        ((str(item.get("max_created_at") or ""), int(item.get("max_id") or 0))
         for item in lane_stats),
        default=("", 0),
    )
    if not newest[0]:
        return
    floor = ((now or datetime.now(timezone.utc)) - _LANE_CURSOR_FLOOR).isoformat()
    position = newest if newest[0] <= floor else (floor, 0)
    current = (str(_LANE_CURSOR.get("after") or ""), int(_LANE_CURSOR.get("after_id") or 0))
    if position > current:
        _LANE_CURSOR["after"], _LANE_CURSOR["after_id"] = position


def next_fast_batch(storage, cutoff: str, limit: int = BATCH_SIZE, tenant_ids=None):
    """Fetch one FIFO batch from the recent lane."""
    # Consent is applied after the indexed queue read because it depends on
    # the broker connection and selected-group control plane. Scan ahead so a
    # run of queued, unselected chats cannot consume the entire fresh lane
    # and leave eligible messages waiting behind it.
    scan_limit = min(100, max(limit, limit * 10)) if getattr(storage, "client", None) is not None else limit
    after = _LANE_CURSOR.get("after")
    after_id = _LANE_CURSOR.get("after_id")
    try:
        return storage.get_unprocessed_raw_messages_since(
            cutoff, limit=scan_limit, tenant_ids=tenant_ids,
            include_suppressed=DRAIN_SUPPRESSED, after_created_at=after, after_id=after_id,
        )
    except TypeError:
        try:
            return storage.get_unprocessed_raw_messages_since(
                cutoff, limit=scan_limit, after_created_at=after, after_id=after_id
            )
        except TypeError:
            return storage.get_unprocessed_raw_messages_since(cutoff, limit=scan_limit)


def next_backlog_batch(storage, cutoff: str, limit: int = BATCH_SIZE, tenant_ids=None):
    """Fetch one FIFO batch from the historical lane."""
    scan_limit = min(100, max(limit, limit * 10)) if getattr(storage, "client", None) is not None else limit
    try:
        return storage.get_unprocessed_raw_messages_before(
            cutoff, limit=scan_limit, tenant_ids=tenant_ids, include_suppressed=DRAIN_SUPPRESSED
        )
    except TypeError:
        return storage.get_unprocessed_raw_messages_before(cutoff, limit=scan_limit)


def _legacy_lane_batch(storage, cutoff: str, lane: str, limit: int):
    """Compatibility fallback for older test/dry-run storage doubles.

    Production SupabaseStorage implements the two indexed queries above. This
    fallback keeps local tooling that only implements the original storage
    method usable while filtering conservatively in memory.
    """
    rows = storage.get_unprocessed_raw_messages(limit=limit)
    cutoff_dt = datetime.fromisoformat(cutoff)
    selected = []
    for row in rows:
        value = row_value(row, "timestamp", "")
        if not value:
            is_recent = False
        else:
            try:
                is_recent = datetime.fromisoformat(str(value).replace("Z", "+00:00")) >= cutoff_dt
            except ValueError:
                is_recent = False
        if is_recent == (lane == "fast"):
            selected.append(row)
    return selected


def _fetch_lane(storage, lane: str, cutoff: str, limit: int, tenant_ids=None):
    if lane == "fast" and hasattr(storage, "get_unprocessed_raw_messages_since"):
        return next_fast_batch(storage, cutoff, limit, tenant_ids)
    if lane == "backlog" and hasattr(storage, "get_unprocessed_raw_messages_before"):
        return next_backlog_batch(storage, cutoff, limit, tenant_ids)
    return _legacy_lane_batch(storage, cutoff, lane, limit)


def _raw_broker_id(row) -> str:
    payload = parse_json(row_value(row, "raw_payload"), {})
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    return str(data.get("broker_id") or payload.get("broker_id") or "").strip()


def _raw_message_from_me(row) -> bool:
    payload = parse_json(row_value(row, "raw_payload"), {})
    data = payload.get("data", payload) if isinstance(payload, dict) else {}
    key = data.get("key", {}) if isinstance(data, dict) else {}
    value = key.get("fromMe", key.get("from_me", False))
    return value is True or str(value).strip().lower() in {"1", "true", "yes"}


def _remove_system_blocked_rows(storage, lane_rows):
    """Apply global source blocks before reserving extraction attempts."""
    loader = getattr(storage, "get_system_extraction_source_blocks", None)
    suppress = getattr(storage, "suppress_raw_message_for_system_block", None)
    fold = getattr(storage, "_source_block_key", None)
    if not loader or not suppress or not fold:
        return lane_rows, 0
    try:
        rules = loader()
    except Exception:
        print("[worker] system source block lookup failed; leaving rows queued", flush=True)
        traceback.print_exc()
        return lane_rows, 0
    if not rules:
        return lane_rows, 0
    blocked = 0
    filtered = []
    for lane, slots, rows in lane_rows:
        eligible = []
        for row in rows:
            text = " ".join(str(row_value(row, key) or "") for key in (
                "message", "sender", "sender_phone", "push_name", "group_name"
            ))
            folded = fold(text)
            rule_match = None
            for rule in rules:
                candidates = [rule.get("source_key"), rule.get("display_name")]
                aliases = rule.get("aliases")
                if isinstance(aliases, list):
                    candidates.extend(aliases)
                if any((key := fold(candidate)) and key in folded for candidate in candidates):
                    rule_match = rule
                    break
            if rule_match:
                suppress(int(row_value(row, "id") or 0), rule_match)
                blocked += 1
            else:
                eligible.append(row)
        filtered.append((lane, slots, eligible))
    return filtered, blocked


def _group_policy_snapshot(storage, lane_rows):
    """Load positive group consent for this batch.

    Orgs flagged ``unlimited_group_extraction`` parse every group on their
    primary connection without per-group selection. All other orgs must
    explicitly select groups; the primary lane is capped at three.
    """
    client = getattr(storage, "client", None)
    if client is None:
        # Lightweight test/dry-run storage doubles have no control plane.
        return None
    org_ids = {
        str(row_value(row, "tenant_id") or "")
        for _lane, _slots, rows in lane_rows
        for row in rows
        if row_value(row, "tenant_id")
    }
    try:
        connections = client.table("org_whatsapp_connections").select(
            "id,organization_id,broker_id,is_active,created_at"
        ).execute().data or []
        groups = client.table("organization_group_connections").select(
            "id,organization_id,whatsapp_connection_id,group_jid,is_active,opted_out,updated_at"
        ).execute().data or []
        org_flags = client.table("organizations").select(
            "id,unlimited_group_extraction"
        ).execute().data or []
        unlimited_orgs = {
            str(row.get("id") or "")
            for row in org_flags
            if row.get("unlimited_group_extraction")
        }
        active_connections = [
            row for row in connections
            if row.get("is_active", True) and row.get("organization_id") and row.get("broker_id")
        ]
        primary_by_org = {}
        for row in active_connections:
            org_id = str(row.get("organization_id") or "")
            current = primary_by_org.get(org_id)
            row_key = (
                str(row.get("created_at") or "9999-12-31T23:59:59+00:00"),
                int(row.get("id") or 0),
            )
            if current is None or row_key < current[0]:
                primary_by_org[org_id] = (row_key, row.get("id"))
        primary_ids = {
            connection_id
            for _row_key, connection_id in primary_by_org.values()
            if connection_id is not None
        }
        selected_rows = [
            row for row in groups
            if row.get("is_active") and not row.get("opted_out")
        ]
        selected_by_connection = {}
        for row in selected_rows:
            connection_id = row.get("whatsapp_connection_id")
            selected_by_connection.setdefault(connection_id, []).append(row)
        selected = set()
        for connection_id, rows in selected_by_connection.items():
            # The primary parsing lane is hard-capped even if an older
            # workspace already has more than three historical selections.
            if connection_id in primary_ids:
                rows = sorted(
                    rows,
                    key=lambda row: (
                        str(row.get("updated_at") or "9999-12-31T23:59:59+00:00"),
                        int(row.get("id") or 0),
                    ),
                )[:3]
            for row in rows:
                selected.add((
                    str(row.get("organization_id") or ""),
                    row.get("whatsapp_connection_id"),
                    str(row.get("group_jid") or ""),
                ))
        return {
            "unlimited_orgs": unlimited_orgs,
            "connections": {
                (str(row.get("organization_id") or ""), str(row.get("broker_id") or "")): row.get("id")
                for row in active_connections
            },
            "primary_by_org": {
                org_id: connection_id
                for org_id, (_row_key, connection_id) in primary_by_org.items()
            },
            "selected": selected,
        }
    except Exception:
        # A consent lookup failure must fail closed for real workers.
        print("[worker] group consent lookup failed; suppressing this batch", flush=True)
        traceback.print_exc()
        return {"unavailable": True}


def _row_has_group_consent(row, policy) -> bool:
    """Allow the single-owner primary connection's full message stream.

    The workspace is operated by one tenant. Group selection is therefore a
    navigation preference, not an extraction boundary; the deterministic
    keyword and locality gates still run later in ``_process_lane``.
    """
    if policy is None:
        return True
    if policy.get("unavailable"):
        return False
    tenant_id = str(row_value(row, "tenant_id") or "")
    group_jid = str(row_value(row, "group_name") or "")
    connection_id = policy["connections"].get((tenant_id, _raw_broker_id(row)))
    # Only the workspace's first active connection can continuously parse
    # messages. Secondary numbers remain raw-only for on-demand retrieval.
    if not connection_id or policy.get("primary_by_org", {}).get(tenant_id) != connection_id:
        return False
    return True


def _row_is_protocol_event(row) -> bool:
    """Check the raw projection before creating an extraction attempt."""
    raw_payload = row_value(row, "raw_payload", {})
    if isinstance(raw_payload, str):
        raw_payload = parse_json(raw_payload, {})
    return is_protocol_event(
        message=str(row_value(row, "message") or ""),
        message_type=str(row_value(row, "message_type") or ""),
        raw_payload=raw_payload,
    )


def _quarantine_protocol_event(storage, raw_id: int) -> None:
    """Retain a transport event while making it ineligible for extraction."""
    marker = getattr(storage, "mark_raw_protocol_event", None)
    if callable(marker):
        marker(raw_id)
    else:
        # Lightweight test/plugin storage may expose only the original marker.
        storage.mark_raw_processed(raw_id)


def _quarantine_pre_llm_skip(storage, raw_id: int, reason: str) -> None:
    """Mark deterministic non-property input complete without model work."""
    marker = getattr(storage, "mark_raw_pre_llm_skip", None)
    if callable(marker):
        marker(raw_id, reason)
    else:
        storage.mark_raw_processed(raw_id)


def _quarantine_market_scope_skip(storage, raw_id: int, reason: str) -> None:
    marker = getattr(storage, "mark_raw_market_scope_skip", None)
    if callable(marker):
        marker(raw_id, reason)
    else:
        storage.mark_raw_processed(raw_id)


def _remove_unselected_rows(storage, lane_rows):
    """Keep every non-consented group queued for an explicit later selection."""
    setter = getattr(storage, "set_raw_message_extraction_suppressed", None)
    if not setter:
        return lane_rows, 0
    policy = _group_policy_snapshot(storage, lane_rows)
    filtered = []
    suppressed = 0
    for lane, slots, rows in lane_rows:
        eligible = []
        for row in rows:
            if not _row_has_group_consent(row, policy):
                try:
                    setter(int(row_value(row, "id") or 0), True)
                except Exception:
                    print(f"[worker] could not suppress unselected raw row id={row_value(row, 'id')}", flush=True)
                    traceback.print_exc()
                suppressed += 1
            else:
                eligible.append(row)
        filtered.append((lane, slots, eligible))
    return filtered, suppressed


def _flush_skip_batches(storage, stats, protocol_ids, pre_llm_skips, market_scope_skips):
    """Write each gate rejection once per reason instead of once per row.

    A cycle used to spend one Supabase round-trip per row on marking skips, and
    in a batch where every row is rejected before the model that was the whole
    cost of the cycle. The decisions do not change: the same rows are rejected
    for the same reason and marked with the same columns. Only the number of
    writes changes, and the per-row path stays as the fallback for storage that
    has no bulk method.
    """

    def _count(reason, count):
        stats["skipped"] += count
        stats["skip_reasons"][reason] = stats["skip_reasons"].get(reason, 0) + count

    def _run(ids, reason, bulk_name, single, label):
        if not ids:
            return
        bulk = getattr(storage, bulk_name, None)
        if callable(bulk):
            try:
                if label is None:
                    bulk(ids)
                else:
                    bulk(ids, label)
                _count(reason, len(ids))
                return
            except Exception:
                print(f"[worker] bulk {bulk_name} failed for {len(ids)} rows; using per-row marks",
                      flush=True)
                traceback.print_exc()
        for raw_id in ids:
            try:
                if label is None:
                    single(storage, raw_id)
                else:
                    single(storage, raw_id, label)
                _count(reason, 1)
            except Exception:
                print(f"[worker] could not quarantine raw row id={raw_id}", flush=True)
                traceback.print_exc()
                stats["failed"] += 1

    _run(protocol_ids, "protocol_event", "mark_raw_protocol_events",
         _quarantine_protocol_event, None)
    for reason, ids in pre_llm_skips.items():
        _run(ids, reason, "mark_raw_pre_llm_skips", _quarantine_pre_llm_skip, reason)
    for reason, ids in market_scope_skips.items():
        _run(ids, reason, "mark_raw_market_scope_skips", _quarantine_market_scope_skip, reason)


def _sender_age_skip_reason(row) -> str | None:
    """A post already older than the retry window when it reached us.

    The retry window has always refused rows that are stale by arrival. Now that
    the lane walks arrival order, the age that matters is when the listing was
    posted, so the same 168-hour policy is measured from the sender's own clock.
    A week of skew is far beyond any real clock error, so this catches broken
    senders and backfilled history, not legitimate traffic. The label exists so
    the count can be reported and any row can be found and reconsidered later.
    """
    sent = str(row_value(row, "timestamp") or "")
    arrived = str(row_value(row, "created_at") or "")
    if not sent or not arrived:
        return None
    try:
        sent_at = datetime.fromisoformat(sent.replace("Z", "+00:00"))
        arrived_at = datetime.fromisoformat(arrived.replace("Z", "+00:00"))
    except ValueError:
        return None
    if sent_at.tzinfo is None:
        sent_at = sent_at.replace(tzinfo=timezone.utc)
    if arrived_at.tzinfo is None:
        arrived_at = arrived_at.replace(tzinfo=timezone.utc)
    if (arrived_at - sent_at) > timedelta(hours=min(EXTRACTION_RETRY_WINDOW_HOURS, 168)):
        return "sender_time_older_than_retry_window"
    return None


def _process_lane(storage, rows, lane: str, slots: int, retry_counts: dict):
    """Run the existing per-message pipeline for one reserved lane."""
    stats = {
        "lane": lane,
        "fetched": len(rows),
        "attempted": 0,
        "processed": 0,
        "failed": 0,
        "dead_lettered": 0,
        "skipped": 0,
        "skip_reasons": {},
        "latency_seconds": 0.0,
        "max_latency_seconds": 0.0,
        "held": 0,
        "max_created_at": None,
        "max_id": None,
        "storage_error": False,
    }
    extractable = []
    protocol_ids = []
    pre_llm_skips = {}
    market_scope_skips = {}

    for row in rows:
        raw_id = row_value(row, "id")
        row_created_at = str(row_value(row, "created_at") or "")
        row_position = (row_created_at, int(raw_id or 0))
        if row_position > (str(stats["max_created_at"] or ""), int(stats["max_id"] or 0)):
            stats["max_created_at"] = row_created_at
            stats["max_id"] = int(raw_id or 0)
        if _row_is_protocol_event(row):
            protocol_ids.append(int(raw_id))
            continue
        # Outgoing messages include PropAI's own self-chat/assistant replies.
        # They remain raw evidence but must never be reinterpreted as a new
        # listing or requirement. Incoming 1:1 DMs are intentionally eligible.
        if _raw_message_from_me(row):
            pre_llm_skips.setdefault("outgoing_message", []).append(int(raw_id))
            continue
        skip_reason = should_skip(str(row_value(row, "message") or ""))
        if skip_reason:
            pre_llm_skips.setdefault(skip_reason, []).append(int(raw_id))
            continue
        stale_reason = _sender_age_skip_reason(row)
        if stale_reason:
            pre_llm_skips.setdefault(stale_reason, []).append(int(raw_id))
            continue
        scope_reason = market_scope_skip_reason(
            str(row_value(row, "message") or ""),
            storage.get_workspace_market_preferences(row_value(row, "tenant_id")),
        ) if hasattr(storage, "get_workspace_market_preferences") else None
        if scope_reason:
            market_scope_skips.setdefault(scope_reason, []).append(int(raw_id))
            continue
        attempts = int(row_value(row, "extraction_attempts", retry_counts.get(raw_id, 0)) or 0)

        if attempts >= MAX_RETRIES:
            try:
                dead_letter = getattr(storage, "dead_letter_raw_extraction", None)
                if dead_letter:
                    dead_letter(raw_id, f"exceeded {MAX_RETRIES} extraction attempts", lane=lane)
                else:
                    storage.mark_raw_processed(raw_id)
                stats["dead_lettered"] += 1
            except Exception:
                pass
            continue

        extractable.append(row)

    _flush_skip_batches(storage, stats, protocol_ids, pre_llm_skips, market_scope_skips)

    if extractable and slots > 0:
        lock = Lock()

        def _handle(row):
            raw_id = row_value(row, "id")
            attempts = int(row_value(row, "extraction_attempts", retry_counts.get(raw_id, 0)) or 0)
            started = time.perf_counter()
            attempt_id = None
            ctx = {}
            try:
                ctx = context_from_raw(row)
                if not extraction_allowed(storage, ctx.get("tenant_id"), ctx):
                    # A row with no broker and no instance has nothing to route
                    # on, so no future connection can claim it: write the
                    # verdict and take it out of the queue. Every other denial
                    # stays queued, because the connection behind it may be
                    # switched on later, and the lane advances past it instead.
                    routing = source_context(ctx)
                    unroutable = not (routing.get("broker_id") or routing.get("instance"))
                    if unroutable:
                        marker = getattr(storage, "mark_raw_unroutable", None)
                        if callable(marker):
                            try:
                                marker(int(raw_id), "no_source_identity")
                            except Exception:
                                print(f"[worker] could not mark unroutable raw row id={raw_id}", flush=True)
                                traceback.print_exc()
                                with lock:
                                    stats["storage_error"] = True
                    with lock:
                        stats["skipped"] += 1
                        if unroutable:
                            stats["skip_reasons"]["unroutable:no_source_identity"] = (
                                stats["skip_reasons"].get("unroutable:no_source_identity", 0) + 1
                            )
                        else:
                            stats["held"] += 1
                            stats["skip_reasons"]["held:awaiting_source_routing"] = (
                                stats["skip_reasons"].get("held:awaiting_source_routing", 0) + 1
                            )
                    return
                begin_attempt = getattr(storage, "begin_raw_extraction_attempt", None)
                if begin_attempt:
                    attempt = begin_attempt(raw_id, lane=lane)
                    attempt_id = int((attempt or {}).get("attempt_id") or 0) or None
                with lock:
                    stats["attempted"] += 1
                result = process_raw_message(raw_id, ctx, storage=storage)
                if isinstance(result, dict) and result.get("storage_status") == "failed":
                    raise RuntimeError("extraction completed without a successful parsed-row write")
                finish_attempt = getattr(storage, "finish_raw_extraction_attempt", None)
                if finish_attempt and attempt_id:
                    storage_status = result.get("storage_status") if isinstance(result, dict) else "stored"
                    extraction_source = result.get("extraction_source") if isinstance(result, dict) else "legacy_caller"
                    finish_attempt(
                        attempt_id,
                        "succeeded" if storage_status == "stored" else "skipped",
                        reason=extraction_source or storage_status or "completed",
                    )
                elapsed = time.perf_counter() - started
                with lock:
                    stats["processed"] += 1
                    stats["latency_seconds"] += elapsed
                    stats["max_latency_seconds"] = max(stats["max_latency_seconds"], elapsed)
                    retry_counts.pop(raw_id, None)
            except Exception as exc:
                if _is_stale_extraction_claim(exc):
                    # The lane query and the RPC claim are intentionally
                    # separate bounded operations. A consent change, another
                    # worker, or a concurrent retry can make a fetched row
                    # ineligible between them. This is not an extraction
                    # failure and must not consume a retry.
                    with lock:
                        stats["skipped"] += 1
                        retry_counts.pop(raw_id, None)
                    print(
                        f"[worker] lane={lane} raw_id={raw_id} skipped: "
                        "no longer available for extraction",
                        flush=True,
                    )
                    return
                finish_attempt = getattr(storage, "finish_raw_extraction_attempt", None)
                if finish_attempt and attempt_id:
                    finish_attempt(attempt_id, "failed", reason=str(exc)[:500])
                # A failed baseline must not permanently strand later exact
                # reposts in repeat_pending. The next retry can become the
                # new serialized baseline.
                try:
                    from message_identity import author_content_fingerprint
                    storage.release_author_content_claim(
                        raw_id,
                        author_content_fingerprint(
                            sender_phone=str(ctx.get("sender_phone") or ""),
                            sender_jid=str(ctx.get("sender_jid") or ""),
                            message=str(ctx.get("msg_text") or ""),
                        ),
                        tenant_id=str(ctx.get("tenant_id") or ""),
                    )
                except Exception:
                    pass
                elapsed = time.perf_counter() - started
                with lock:
                    retry_counts[raw_id] = attempts + 1
                    stats["failed"] += 1
                    stats["latency_seconds"] += elapsed
                    stats["max_latency_seconds"] = max(stats["max_latency_seconds"], elapsed)
                print(
                    f"[worker] lane={lane} raw_id={raw_id} failed "
                    f"(attempt {attempts + 1}/{MAX_RETRIES}):",
                    flush=True,
                )
                traceback.print_exc()

        if SERIALIZE_GROUPS:
            # Incident-debugging mode: preserve the older group FIFO behavior.
            grouped: dict[str, list] = {}
            for row in extractable:
                group_key = str(row_value(row, "group_name") or "")
                grouped.setdefault(group_key, []).append(row)
            for group_rows in grouped.values():
                group_rows.sort(key=lambda row: (
                    str(row_value(row, "timestamp") or ""),
                    int(row_value(row, "id") or 0),
                ))
            work_items = grouped.values()
        else:
            # Exact-copy rows form deterministic pre-LLM batches. Every raw
            # observation is still handled, but one batch cannot race itself
            # into multiple model calls. Different bodies retain parallelism.
            work_items = group_pre_llm_rows(extractable)

        workers = max(1, min(slots, len(work_items)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(lambda batch=batch: [_handle(row) for row in batch], batch)
                for batch in work_items
            ]
            for future in as_completed(futures):
                future.result()

    completed = stats["attempted"]
    avg_ms = (stats["latency_seconds"] / completed * 1000) if completed else 0.0
    print(
        f"[worker] lane={lane} fetched={stats['fetched']} "
        f"attempted={stats['attempted']} stored={stats['processed']} failed={stats['failed']} "
        f"skipped={stats['skipped']} dead_lettered={stats['dead_lettered']} "
        f"avg_latency_ms={avg_ms:.1f} max_latency_ms={stats['max_latency_seconds'] * 1000:.1f}",
        flush=True,
    )
    if stats["held"]:
        # Held rows are denials, and a denial can also be a read that failed and
        # failed closed. Ask the connection table once for this lane, not once
        # per row: if it cannot be read, the cursor must not move this cycle.
        probe = getattr(storage, "extraction_control_plane_ok", None)
        if callable(probe):
            try:
                if not probe():
                    stats["storage_error"] = True
            except Exception:
                stats["storage_error"] = True

    return stats


def run_cycle(storage, retry_counts: dict):
    """Process one batch of unprocessed raw messages.

    ``retry_counts`` is an in-memory dict mapping raw_id → number of
    failed extraction attempts.  It is intentionally *not* persisted;
    on worker restart the counters reset which gives transient failures
    (e.g. a temporarily unavailable LLM) another chance.

    Four stages, cheapest first:

    1. Dead-letter rows that exhausted their retries.
    2. Skip rows that cannot contain a listing (no provider call at all).
    3. Fetch recent and historical rows through separate FIFO lane queries.
    4. Extract each lane across its reserved bounded thread pool; the two
       pools' combined size is the provider's concurrent-request ceiling.
    """
    running_tenant_ids = None
    global _last_expiry_cleanup_monotonic
    expire = getattr(storage, "skip_expired_raw_extraction", None)
    now_monotonic = time.monotonic()
    if callable(expire) and (
        _last_expiry_cleanup_monotonic <= 0
        or now_monotonic - _last_expiry_cleanup_monotonic >= EXPIRY_CLEANUP_INTERVAL_SECONDS
    ):
        _last_expiry_cleanup_monotonic = now_monotonic
        try:
            expired = int(expire(age_hours=EXTRACTION_RETRY_WINDOW_HOURS, limit=max(500, BATCH_SIZE)) or 0)
            if expired:
                print(
                    f"[worker] skipped {expired} messages whose "
                    f"{EXTRACTION_RETRY_WINDOW_HOURS}-hour extraction window expired",
                    flush=True,
                )
        except Exception:
            print("[worker] expired extraction-window cleanup failed", flush=True)
            traceback.print_exc()
    if hasattr(storage, "get_running_extraction_tenant_ids"):
        try:
            running_tenant_ids = storage.get_running_extraction_tenant_ids()
        except Exception:
            # A control-plane outage is not consent. Keep raw rows queued and
            # retry the control lookup on the next poll.
            running_tenant_ids = []
            print("[worker] extraction control lookup unavailable; failing closed", flush=True)
        if running_tenant_ids == []:
            print("[worker] extraction paused/stopped for all active tenants; raw_messages remain queued", flush=True)
            return 0, 0, 0, 0, 0
    if DRAIN_SUPPRESSED and DRAIN_TENANT_ID:
        # Maintenance drain can narrow an already-authorized set, never
        # bypass a paused/stopped/unavailable extraction control.
        running_tenant_ids = [
            tenant_id for tenant_id in (running_tenant_ids or [])
            if tenant_id == DRAIN_TENANT_ID
        ]
        if not running_tenant_ids:
            print("[worker] suppressed drain tenant is not extraction-enabled; raw_messages remain queued", flush=True)
            return 0, 0, 0, 0, 0

    reconcile_pending = getattr(storage, "reconcile_pending_repeat_observations", None)
    if RECONCILE_PENDING_ON_CYCLE and reconcile_pending:
        try:
            resolved = reconcile_pending(limit=max(25, BATCH_SIZE))
            if resolved:
                print(f"[worker] reconciled {resolved} pending exact reposts", flush=True)
        except Exception:
            print("[worker] pending exact-repost reconciliation failed", flush=True)
            traceback.print_exc()

    reenable = getattr(storage, "reenable_selected_extraction_rows", None)
    if reenable:
        try:
            reenabled = reenable(limit=BATCH_SIZE * 10)
            if reenabled:
                print(
                    f"[worker] re-enabled {reenabled} previously suppressed rows "
                    "from selected chats",
                    flush=True,
                )
        except Exception:
            # Recovery must never stop normal extraction; retry on the next
            # poll if the bounded control-plane read is temporarily unavailable.
            print("[worker] selected-group re-enable failed", flush=True)
            traceback.print_exc()

    cutoff = recent_cutoff()
    lane_specs = (("fast", FAST_LANE_SLOTS),)
    if not LIVE_ONLY:
        lane_specs += (("backlog", BACKLOG_LANE_SLOTS),)
    else:
        print(
            "[worker] live-only mode: historical backlog is intentionally untouched",
            flush=True,
        )
    # Fetch lanes independently.  A Supabase/PostgREST error in one lane must
    # not prevent the other lane from draining; the failed lane is retried on
    # the next polling cycle.  This is especially important during an index
    # rollout or a transient API failure because the backlog and fast lane use
    # different query plans.
    lane_rows = []
    for lane, slots in lane_specs:
        if slots <= 0:
            continue
        try:
            rows = _fetch_lane(storage, lane, cutoff, BATCH_SIZE, running_tenant_ids)
        except Exception:
            print(f"[worker] {lane} lane fetch failed", flush=True)
            traceback.print_exc()
            continue
        lane_rows.append((lane, slots, rows))
    lane_rows, source_blocked = _remove_system_blocked_rows(storage, lane_rows)
    if source_blocked:
        print(f"[worker] suppressed {source_blocked} globally blocked source rows before extraction", flush=True)
    suppressed = 0
    if DRAIN_SUPPRESSED:
        print(
            f"[worker] one-time suppressed backlog drain enabled"
            f"{f' for tenant {DRAIN_TENANT_ID}' if DRAIN_TENANT_ID else ''}",
            flush=True,
        )
    else:
        lane_rows, suppressed = _remove_unselected_rows(storage, lane_rows)
    if suppressed:
        print(f"[worker] suppressed {suppressed} unselected group rows; raw messages remain queued", flush=True)
    # The lane executors reserve disjoint slot pools, so both lanes can make
    # progress at once while their combined extraction calls remain bounded
    # by CONCURRENCY.
    with ThreadPoolExecutor(max_workers=2) as lane_pool:
        futures = [
            lane_pool.submit(_process_lane, storage, rows, lane, slots, retry_counts)
            for lane, slots, rows in lane_rows
            if slots > 0
        ]
        lane_stats = [future.result() for future in futures]

    _advance_lane_cursor(lane_stats)
    attempted = sum(item["attempted"] for item in lane_stats)
    processed = sum(item["processed"] for item in lane_stats)
    failed = sum(item["failed"] for item in lane_stats)
    dead_lettered = sum(item["dead_lettered"] for item in lane_stats)
    skipped = sum(item["skipped"] for item in lane_stats)
    skip_reasons: dict[str, int] = {}
    for item in lane_stats:
        for reason, count in item["skip_reasons"].items():
            skip_reasons[reason] = skip_reasons.get(reason, 0) + count

    if dead_lettered:
        print(
            f"[worker] dead-lettered {dead_lettered} messages "
            f"(exceeded {MAX_RETRIES} retries)",
            flush=True,
        )
    if skipped:
        detail = " ".join(f"{k}={v}" for k, v in sorted(skip_reasons.items()))
        print(f"[worker] skipped {skipped} non-listing messages ({detail})", flush=True)
    return attempted, processed, failed, dead_lettered, skipped


def main():
    parser = argparse.ArgumentParser(description="Extraction worker")
    parser.add_argument("--poll", type=int, default=POLL_INTERVAL, help="Poll interval in seconds")
    args = parser.parse_args()

    storage = get_storage()
    # The API web workers never import scheduler.py by design; this dedicated
    # single-process worker owns the hourly transient-media TTL sweep and the
    # daily 30d backstop.
    from scheduler import start_media_retention, start_raw_message_retention
    start_media_retention()
    print("[worker] media retention sweeper started (hourly TTL sweep, daily backstop)", flush=True)
    start_raw_message_retention()
    print("[worker] raw-message retention runner started (daily, report-only unless RAW_MESSAGE_RETENTION_DELETE_ENABLED=true)", flush=True)
    retry_counts: dict[int, int] = {}
    try:
        _write_heartbeat(storage)
    except Exception:
        print("[worker] unable to write initial extraction heartbeat", flush=True)
        traceback.print_exc()
    print(
        f"[worker] Extraction worker started — build={EXTRACTION_WORKER_BUILD} "
        f"polling every {args.poll}s "
        f"(batch={BATCH_SIZE} concurrency={CONCURRENCY} max_retries={MAX_RETRIES} "
        f"recent_window_hours={RECENT_WINDOW_HOURS:g} "
        f"live_only={LIVE_ONLY} "
        f"live_cutoff_at={LIVE_CUTOFF_AT.isoformat() if LIVE_CUTOFF_AT else 'rolling-window'} "
        f"lane_slots=fast:{FAST_LANE_SLOTS}/backlog:{BACKLOG_LANE_SLOTS} "
        f"reconcile_pending_on_cycle={RECONCILE_PENDING_ON_CYCLE} "
        f"budget={'$' + format(EXTRACTION_BUDGET_USD, '.2f') if EXTRACTION_BUDGET_USD is not None else 'unlimited'})",
        flush=True,
    )

    last_heartbeat = 0.0
    last_error = None
    started_at = datetime.now(timezone.utc).isoformat()
    totals = {"attempted": 0, "stored": 0, "failed": 0, "dead_lettered": 0, "skipped": 0}
    metrics = {"started_at": started_at, "last_cycle_at": None, "last_work_at": None, "last_success_at": None, "last_cycle": {}, "totals": totals}
    while True:
        try:
            now = time.monotonic()
            if now - last_heartbeat >= 30:
                try:
                    _write_heartbeat(storage, last_error=last_error, metrics=metrics)
                    last_heartbeat = now
                    last_error = None
                except Exception:
                    print("[worker] unable to write extraction heartbeat", flush=True)
                    traceback.print_exc()
            if remaining_budget(storage, EXTRACTION_BUDGET_USD) == 0.0:
                spent = _cumulative_extraction_spend(storage)
                print(
                    f"[worker] EXTRACTION_BUDGET_USD reached (${spent:.2f} spent) — stopping.",
                    flush=True,
                )
                break
            # Do not run a global existence query before the lane fetches.
            # That query is not tenant/lane scoped and can block on the large
            # raw_messages table under Supabase I/O pressure. The fast and
            # backlog fetches are already bounded and indexed; an empty pair
            # of lane results is the queue-empty signal.
            attempted, stored, failed, dead_lettered, skipped = run_cycle(storage, retry_counts)
            cycle_now = datetime.now(timezone.utc).isoformat()
            cycle = {"attempted": attempted, "stored": stored, "failed": failed, "dead_lettered": dead_lettered, "skipped": skipped}
            for key, value in cycle.items():
                totals[key] += value
            metrics["last_cycle_at"] = cycle_now
            metrics["last_cycle"] = cycle
            if attempted or stored or dead_lettered or skipped:
                metrics["last_work_at"] = cycle_now
            if stored:
                metrics["last_success_at"] = cycle_now
            if attempted or dead_lettered or skipped:
                cleared = stored + dead_lettered + skipped
                print(
                    f"[worker] cycle done: attempted={attempted} stored={stored} failed={failed} "
                    f"skipped={skipped} dead_lettered={dead_lettered} "
                    f"remaining=not_counted cleared={cleared}",
                    flush=True,
                )
                # A cycle that cleared rows means more work is probably queued.
                # Go straight into the next fetch instead of paying the poll
                # interval with a full queue behind us. The poll interval still
                # waits whenever a cycle found nothing to do.
                continue
        except Exception as exc:
            last_error = str(exc)[:500]
            print("[worker] Cycle error:", flush=True)
            traceback.print_exc()
        time.sleep(args.poll)


if __name__ == "__main__":
    main()
