"""
Sync Scheduler — manages background sync jobs across all sources.

Architecture:
    Source → discover_jobs() → SyncJob → fetch_records() → SourceRecord
                                                              ↓
    Pipeline: store_raw → parse → resolve → observation (with version tracking)

Worker pool runs jobs concurrently. Each job has its own checkpoint.
The scheduler is resumable, rate-limited, and never blocks live ingestion.
"""

import json
import logging
import os
import sys
import time
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from queue import Queue, Empty
from typing import Optional

from lab.ingestion import BaseSource, SourceRegistry, SourceRecord, SyncJob
from lab.ingestion.registry import get_registry
from lab.storage import SyncJob as StorageSyncJob

logger = logging.getLogger(__name__)

# Pipeline version — bump when parser or resolver logic changes
PIPELINE_VERSION = "1.0.0"

# Max concurrent sync jobs
MAX_WORKERS = 3


class PeriodicCorrectionRunner:
    """Run the post-parse correction pass every two hours without retries."""

    def __init__(self):
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        # Correction is maintenance work, not part of the live request path.
        # Keep it opt-in so a Supabase slowdown cannot take down the app.
        enabled = os.getenv("AI_CORRECTION_SCHEDULE_ENABLED", "false").lower() == "true"
        if not enabled or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(
            target=self._loop,
            daemon=True,
            name="ai-correction-scheduler",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        initial_delay = max(0, int(os.getenv("AI_CORRECTION_INITIAL_DELAY_SECONDS", "60")))
        interval = max(300, int(os.getenv("AI_CORRECTION_INTERVAL_SECONDS", "7200")))
        if self._stop.wait(initial_delay):
            return
        while not self._stop.is_set():
            self._run_cycle()
            self._stop.wait(interval)

    def _run_cycle(self) -> None:
        from correction_layer import (
            RunSummary,
            claim_scheduled_run,
            finish_scheduled_run,
            run_corrections,
        )
        from storage.supabase import SupabaseStorage

        storage = SupabaseStorage()
        try:
            run_id = claim_scheduled_run(storage)
        except Exception:
            logger.exception("AI correction cycle could not claim a run slot")
            return
        if run_id is None:
            logger.info("AI correction cycle already claimed by another worker")
            return

        # Keep the periodic maintenance pass small enough that it cannot
        # monopolize Supabase while live phone/admin requests are running.
        limit = max(1, int(os.getenv("AI_CORRECTION_SCHEDULE_LIMIT", "20")))
        threshold = float(os.getenv("AI_CORRECTION_CONFIDENCE_THRESHOLD", "0.7"))
        summary = RunSummary()
        try:
            summary = run_corrections(
                limit=limit,
                dry_run=False,
                threshold=threshold,
                storage=storage,
            )
        except Exception as exc:
            summary.status = "failed"
            summary.error = str(exc)
            logger.exception("AI correction cycle failed; next cycle will run normally")
        finally:
            try:
                finish_scheduled_run(storage, run_id, summary)
            except Exception:
                logger.exception("Could not persist AI correction run summary")
        logger.info("AI correction cycle summary: %s", json.dumps(asdict(summary), default=str))



class MediaRetentionRunner:
    """Hourly transient-media sweeper.

    Deletes stored WhatsApp media objects (bucket whatsapp-media, inbound
    broker/chat/message paths only) once their raw_messages row expires
    (72h TTL) plus a daily backstop that removes inbound objects older than
    30 days whose row may already be purged. All deletes go through the
    Storage API; storage.objects is never touched with raw SQL.
    """

    def __init__(self):
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_backstop = 0.0

    def start(self) -> None:
        enabled = os.getenv("MEDIA_RETENTION_SWEEP_ENABLED", "true").lower() == "true"
        if not enabled or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="media-retention-sweeper"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        initial_delay = max(0, int(os.getenv("MEDIA_RETENTION_INITIAL_DELAY_SECONDS", "120")))
        interval = max(600, int(os.getenv("MEDIA_RETENTION_INTERVAL_SECONDS", "3600")))
        if self._stop.wait(initial_delay):
            return
        while not self._stop.is_set():
            try:
                self._run_cycle()
            except Exception:
                logger.exception("media retention cycle failed")
            self._stop.wait(interval)

    @staticmethod
    def _attachment_path(row: dict) -> str:
        import json as _json
        attachments = row.get("attachments")
        if isinstance(attachments, str):
            try:
                attachments = _json.loads(attachments)
            except Exception:
                return ""
        if isinstance(attachments, list):
            attachment = attachments[0] if attachments and isinstance(attachments[0], dict) else {}
        elif isinstance(attachments, dict):
            attachment = attachments
        else:
            attachment = {}
        return str(attachment.get("storage_path") or "").strip().lstrip("/")

    def _run_cycle(self) -> None:
        from datetime import datetime, timedelta, timezone
        storage = _media_runner_storage()
        client = storage.client
        bucket = client.storage.from_("whatsapp-media")
        now = datetime.now(timezone.utc)

        # 1. Expired transient media: delete the object, then mark the row.
        rows = client.table("raw_messages").select("id,attachments")             .lt("media_expires_at", now.isoformat())             .is_("media_deleted_at", "null")             .limit(500).execute().data or []
        swept = 0
        for row in rows:
            path = self._attachment_path(row)
            if not path:
                continue
            try:
                bucket.remove([path])
            except Exception as exc:
                logger.warning("media sweep delete failed for raw_message %s: %s", row.get("id"), exc)
                continue
            client.table("raw_messages").update(
                {"media_deleted_at": now.isoformat()}
            ).eq("id", row["id"]).execute()
            swept += 1
        if swept or rows:
            logger.info("media retention sweep: %d expired objects deleted (%d candidates)", swept, len(rows))

        # 2. Daily backstop: inbound objects older than the backstop age whose
        # raw row may already be purged. Inbound paths are broker/chat/message;
        # outbound prefixes (e.g. listing-uploads/) are never scanned.
        if time.time() - self._last_backstop < 24 * 3600:
            return
        self._last_backstop = time.time()
        max_age = int(os.getenv("MEDIA_BACKSTOP_MAX_AGE_SECONDS", str(30 * 24 * 3600)))
        cutoff = now - timedelta(seconds=max_age)
        brokers = {
            str(r.get("broker_id") or "").strip()
            for r in (client.table("org_whatsapp_connections").select("broker_id").execute().data or [])
        }
        brokers.discard("")
        removed = 0
        for broker in sorted(brokers):
            if removed >= 500:
                break
            try:
                chats = bucket.list(f"{broker}/", 1000, 0)
            except Exception as exc:
                logger.warning("media backstop list failed for a broker prefix: %s", exc)
                continue
            for chat in chats:
                chat_name = str(chat.get("name") or "")
                if not chat_name.endswith("@g.us"):
                    continue
                try:
                    files = bucket.list(f"{broker}/{chat_name}/", 1000, 0)
                except Exception:
                    continue
                stale = []
                for item in files:
                    if not item.get("id"):
                        continue
                    created = str(item.get("created_at") or "")
                    try:
                        created_ts = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if created_ts < cutoff:
                        stale.append(f"{broker}/{chat_name}/{item['name']}")
                for i in range(0, min(len(stale), 500 - removed), 100):
                    batch = stale[i:i + 100]
                    try:
                        bucket.remove(batch)
                        removed += len(batch)
                    except Exception as exc:
                        logger.warning("media backstop delete failed: %s", exc)
        if removed:
            logger.info("media retention backstop: %d leftover objects deleted", removed)


class RawMessageRetentionRunner:
    """Daily raw-message retention runner, report-only by default.

    Privacy policy commitment: raw WhatsApp messages are retained for 30 days
    and then deleted. This runner measures rows older than
    RAW_MESSAGE_RETENTION_DAYS (default 30) on created_at — the moment PropAI
    stored the message — and logs a per-tenant dry-run summary. The same
    cutoff on the message's own timestamp is reported alongside for drift.

    Deletion exists but is gated behind RAW_MESSAGE_RETENTION_DELETE_ENABLED=true
    and ships disabled: the default mode only reports. When deletion is one day
    enabled, remember dependent tables (extraction results, claims, caches,
    submitted-post sharing, review queues) reference raw_messages with
    ON DELETE CASCADE, so a purge cascades there too.
    """

    def __init__(self):
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        enabled = os.getenv("RAW_MESSAGE_RETENTION_ENABLED", "true").lower() == "true"
        if not enabled or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="raw-message-retention"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        initial_delay = max(0, int(os.getenv("RAW_MESSAGE_RETENTION_INITIAL_DELAY_SECONDS", "300")))
        interval = max(3600, int(os.getenv("RAW_MESSAGE_RETENTION_INTERVAL_SECONDS", "86400")))
        if self._stop.wait(initial_delay):
            return
        while not self._stop.is_set():
            try:
                self._run_cycle()
            except Exception:
                logger.exception("raw message retention cycle failed")
            self._stop.wait(interval)

    @staticmethod
    def _cutoff(days: int) -> str:
        from datetime import datetime, timedelta, timezone
        return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    def _run_cycle(self) -> None:
        days = max(1, int(os.getenv("RAW_MESSAGE_RETENTION_DAYS", "30")))
        delete_enabled = os.getenv("RAW_MESSAGE_RETENTION_DELETE_ENABLED", "false").lower() == "true"
        batch = max(100, int(os.getenv("RAW_MESSAGE_RETENTION_BATCH", "1000")))
        storage = _media_runner_storage()
        client = storage.client
        cutoff = self._cutoff(days)

        # Headline numbers as single aggregate queries: paging the whole
        # table to count it hits the PostgREST statement timeout under load
        # (HTTP 500, code 57014), so count exactly and cheaply instead.
        total = self._count_older_than(client, "created_at", cutoff)
        ts_total = self._count_older_than(client, "timestamp", cutoff)
        oldest = self._oldest_created(client, cutoff)

        # The per-tenant breakdown still needs a scan. Keyset-paginate by id
        # (the pinned client's query builder has no .range()), one retry per
        # page, and degrade to totals-only if a page keeps timing out.
        per_tenant: dict[str, int] = {}
        breakdown_complete = True
        last_id = 0
        while True:
            rows = self._breakdown_page(client, cutoff, batch, last_id)
            if rows is None:
                breakdown_complete = False
                break
            if not rows:
                break
            for row in rows:
                tenant = str(row.get("tenant_id") or "unknown")
                per_tenant[tenant] = per_tenant.get(tenant, 0) + 1
            last_id = rows[-1]["id"]
            if len(rows) < batch:
                break

        if delete_enabled:
            deleted = self._delete_expired(client, cutoff, batch)
            # print, not logger.info: the worker process never configures INFO
            # logging, so operational reports must go through print like the
            # other [worker] lines or they never reach the Coolify logs.
            print(
                "raw message retention: DELETE ENABLED — %d rows older than %dd deleted "
                "(cascade covers extraction results, claims, caches, sharing rows); "
                "dry-run count was %d across %d tenants"
                % (deleted, days, total, len(per_tenant)), flush=True)
            return

        # print for the same reason: logger.info never reaches the logs here.
        print(
            "raw message retention dry-run: %d rows older than %dd (created_at), "
            "%d by message timestamp, %d tenants, oldest=%s; breakdown=%s%s. "
            "Deletion is disabled (RAW_MESSAGE_RETENTION_DELETE_ENABLED=false)."
            % (total, days, ts_total, len(per_tenant), oldest,
               {t: n for t, n in sorted(per_tenant.items(), key=lambda kv: -kv[1])},
               "" if breakdown_complete else " (INCOMPLETE: page timed out twice)"),
            flush=True)

    @staticmethod
    def _count_older_than(client, field: str, cutoff: str) -> int:
        res = client.table("raw_messages").select("id", count="exact") \
            .lt(field, cutoff).limit(1).execute()
        return int(res.count or 0)

    @staticmethod
    def _oldest_created(client, cutoff: str):
        rows = client.table("raw_messages").select("created_at") \
            .lt("created_at", cutoff).order("created_at").limit(1).execute().data or []
        return str(rows[0].get("created_at")) if rows else None

    @staticmethod
    def _breakdown_page(client, cutoff: str, batch: int, last_id: int):
        for attempt in (1, 2):
            try:
                return client.table("raw_messages").select("id,tenant_id") \
                    .lt("created_at", cutoff).gt("id", last_id).order("id") \
                    .limit(batch).execute().data or []
            except Exception:
                if attempt == 2:
                    logger.exception(
                        "raw message retention breakdown page failed twice; "
                        "reporting totals without the full per-tenant breakdown")
                    return None

    @staticmethod
    def _delete_expired(client, cutoff: str, batch: int) -> int:
        deleted = 0
        while True:
            rows = client.table("raw_messages").select("id") \
                .lt("created_at", cutoff).order("id").limit(batch).execute().data or []
            if not rows:
                return deleted
            ids = [row["id"] for row in rows]
            client.table("raw_messages").delete().in_("id", ids).execute()
            deleted += len(ids)
            if len(rows) < batch:
                return deleted


_raw_message_retention_runner = RawMessageRetentionRunner()


def start_raw_message_retention() -> None:
    """Start the daily raw-message retention reporter in the worker process.

    Same placement rule as the media sweeper: API web workers never import
    scheduler.py, so the dedicated worker entrypoint starts this explicitly.
    """
    _raw_message_retention_runner.start()


def _media_runner_storage():
    """Storage for the media sweeper.

    Inside the API process reuse the initialized FastAPI storage; in the
    dedicated extraction worker there is no app module, so build a direct
    Supabase client from the environment instead.
    """
    try:
        return get_app_storage()
    except RuntimeError:
        from storage.supabase import SupabaseStorage
        url = os.getenv("SUPABASE_URL", "")
        key = os.getenv("SUPABASE_SERVICE_KEY", "")
        if not url or not key:
            raise
        return SupabaseStorage(url, key)


_media_retention_runner = MediaRetentionRunner()


def start_media_retention() -> None:
    """Start the hourly transient-media sweeper in a long-lived worker process.

    app.py deliberately keeps maintenance consumers out of the API web
    workers (nothing there imports scheduler.py), so the dedicated worker
    entrypoint must start the sweeper explicitly.
    """
    _media_retention_runner.start()


_periodic_correction_runner = PeriodicCorrectionRunner()
_periodic_correction_runner.start()


def get_app_storage():
    """Return the initialized FastAPI storage object without capturing a stale import."""
    app_mod = sys.modules.get("app") or sys.modules.get("lab.app")
    storage = getattr(app_mod, "storage", None) if app_mod else None
    if storage is None:
        raise RuntimeError("PropAI storage is not initialized")
    return storage


# ── Sync Job Lifecycle ────────────────────────────────────────────

JOB_STATUS_PENDING = "pending"
JOB_STATUS_RUNNING = "running"
JOB_STATUS_COMPLETE = "complete"
JOB_STATUS_FAILED = "failed"
JOB_STATUS_CANCELLED = "cancelled"


def create_job_in_db(source: str, instance: str, group_id: str,
                     group_name: str = "", meta: str = "{}") -> int:
    job = StorageSyncJob(source=source, instance=instance, group_id=group_id,
                         group_name=group_name, meta=meta, status=JOB_STATUS_PENDING)
    return get_app_storage().create_sync_job(job)


def update_job(job_id: int, **kwargs):
    get_app_storage().update_sync_job(job_id, **kwargs)


def get_job(job_id: int) -> Optional[dict]:
    job = get_app_storage().get_sync_job(job_id)
    if job:
        return {f.name: getattr(job, f.name) for f in job.__dataclass_fields__.values()}
    return None


def get_jobs(source: str = "", status: str = "", limit: int = 50) -> list[dict]:
    jobs = get_app_storage().get_sync_jobs(limit=limit, source=source, status=status)
    return [{f.name: getattr(j, f.name) for f in j.__dataclass_fields__.values()} for j in jobs]


# ── Pipeline ──────────────────────────────────────────────────────

def process_record(record: SourceRecord, pipeline_version: str = PIPELINE_VERSION) -> dict:
    """
    Run a SourceRecord through the full pipeline with version tracking.

    Stages:
        1. store_raw — save to raw_messages
        2. process_raw_message — the shared LLM extraction, validation, and
           typed persistence path used by live ingestion

    Returns dict with raw_id, parsed_id, resolver result.
    """
    storage = get_app_storage()
    from lab.storage import RawMessage
    tenant_id = str(record.meta.get("tenant_id") or getattr(storage, "_tenant_id", "") or "")
    if tenant_id:
        storage.tenant_id = tenant_id

    # Stage 1: Store raw (idempotent via message_uid)
    raw_msg = RawMessage(
        group_name=record.meta.get("group_name") or record.group_id,
        sender=record.sender,
        sender_jid=str(record.meta.get("sender_jid") or "") or None,
        sender_phone=str(record.meta.get("sender_phone") or "") or None,
        message=record.text,
        message_type="text",
        timestamp=record.timestamp_iso,
        source=record.source.upper(),
        raw_payload=json.dumps(record.raw),
        message_uid=record.message_uid,
        tenant_id=tenant_id or None,
        is_group=not bool(record.meta.get("is_dm", False)),
    )
    raw_id = storage.save_raw_message(raw_msg)

    from extraction import process_raw_message

    return process_raw_message(raw_id, {
        "tenant_id": tenant_id,
        "sender_name": record.sender or "",
        "push_name": record.sender or "",
        "sender_jid": str(record.meta.get("sender_jid") or ""),
        "sender_phone": str(record.meta.get("sender_phone") or ""),
        "group": record.group_id,
        "group_name": record.meta.get("group_name") or record.group_id,
        "msg_text": record.text,
        "instance": record.instance,
        "is_dm": False,
        "message_uid": record.message_uid,
        "message_id": record.record_id,
        "msg": record.raw,
        "timestamp": record.timestamp_iso,
        "source": record.source.upper(),
        "raw_payload": record.raw,
        "pipeline_version": pipeline_version,
    }, storage=storage)


# ── Scheduler ─────────────────────────────────────────────────────

class SyncScheduler:
    """
    Background scheduler that runs sync jobs across all sources.

    Features:
        - Discovers jobs from source plugins
        - Runs jobs in a worker pool (configurable concurrency)
        - Each job: fetch records → process pipeline → update DB checkpoint
        - Resumable: skips records already processed via message_uid dedup
        - Rate-limited: configurable delay between API calls
        - Never blocks: runs entirely in background threads
    """

    def __init__(self):
        self._registry: Optional[SourceRegistry] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._status = {
            "overall": "idle",
            "active_jobs": 0,
            "total_jobs": 0,
            "completed_jobs": 0,
            "failed_jobs": 0,
            "records_processed": 0,
            "records_failed": 0,
            "started_at": None,
            "completed_at": None,
            "error": None,
        }

    # ── Properties ───────────────────────────────────────────

    @property
    def registry(self) -> SourceRegistry:
        if self._registry is None:
            self._registry = get_registry()
        return self._registry

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running

    # ── Lifecycle ────────────────────────────────────────────

    def start(self, source: str = "") -> bool:
        """
        Start the scheduler. If source is specified, only sync that source.
        Returns False if already running or no sources available.
        """
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._status["overall"] = "running"
            self._status["started_at"] = datetime.now(timezone.utc).isoformat()

        self._thread = threading.Thread(
            target=self._run, args=(source,), daemon=True, name="sync-scheduler"
        )
        self._thread.start()
        logger.info(f"Sync scheduler started (source={source or 'all'})")
        return True

    def stop(self):
        """Gracefully stop the scheduler."""
        with self._lock:
            self._running = False
        logger.info("Sync scheduler stop requested")

    def status(self) -> dict:
        with self._lock:
            return dict(self._status)

    # ── Internal ─────────────────────────────────────────────

    def _run(self, source_filter: str = ""):
        """Main loop — discover jobs and dispatch to workers."""
        try:
            sources = self.registry.all()
            if source_filter:
                src = self.registry.get(source_filter)
                if not src:
                    raise ValueError(f"Unknown source: {source_filter}")
                sources = [src]

            all_jobs: list[dict] = []

            for src in sources:
                if not self._running:
                    break
                if not src.validate_connection():
                    logger.warning(f"Source {src.name} not connected, skipping")
                    continue

                logger.info(f"Discovering jobs from {src.name}")
                try:
                    discovered = src.discover_jobs()
                except Exception as e:
                    logger.error(f"Failed to discover jobs from {src.name}: {e}")
                    continue

                # Create DB records for each job
                for job in discovered:
                    jid = create_job_in_db(
                        source=job.source,
                        instance=job.instance,
                        group_id=job.group_id,
                        group_name=job.group_name,
                        meta=json.dumps(job.meta),
                    )
                    all_jobs.append({"id": jid, "source": src, "job": job})

            with self._lock:
                self._status["total_jobs"] = len(all_jobs)

            if not all_jobs:
                logger.info("No jobs to process")
                self._mark_complete()
                return

            # Process jobs with worker pool (sequential for now, concurrent via threads)
            completed = 0
            failed = 0

            for entry in all_jobs:
                if not self._running:
                    break
                success = self._process_job(entry["id"], entry["source"], entry["job"])
                if success:
                    completed += 1
                else:
                    failed += 1
                with self._lock:
                    self._status["completed_jobs"] = completed
                    self._status["failed_jobs"] = failed

            self._mark_complete()

        except Exception as e:
            logger.exception("Scheduler failed")
            with self._lock:
                self._status["overall"] = "error"
                self._status["error"] = str(e)

    def _process_job(self, job_id: int, source: BaseSource, job: SyncJob) -> bool:
        """Process one sync job: fetch records → pipeline."""
        update_job(job_id, status=JOB_STATUS_RUNNING, started_at=datetime.now(timezone.utc).isoformat())

        processed = 0
        failed = 0
        last_cursor = job.meta.get("last_cursor", "0") if job.meta else "0"
        found = 0

        try:
            for record in source.fetch_records(job):
                if not self._running:
                    update_job(job_id, status=JOB_STATUS_CANCELLED, records_processed=processed,
                               records_failed=failed, last_cursor=str(processed + found))
                    return False

                found += 1
                try:
                    result = process_record(record)
                    processed += 1
                    with self._lock:
                        self._status["records_processed"] += 1
                    # Publish sync progress event (lazy import to avoid circular)
                    try:
                        from lab.events import get_bus
                        get_bus().publish("sync.progress", {
                            "job_id": job_id, "group": job.group_name,
                            "processed": processed, "found": found,
                            "total_processed": self._status.get("records_processed", 0),
                        })
                    except Exception:
                        pass
                except Exception as e:
                    failed += 1
                    with self._lock:
                        self._status["records_failed"] += 1
                    logger.error(f"Failed to process record {record.record_id}: {e}")

                # Update job progress periodically
                if (found + processed) % 20 == 0:
                    update_job(job_id, records_processed=processed, records_failed=failed,
                               last_cursor=str(found))

            status = JOB_STATUS_COMPLETE if failed == 0 else JOB_STATUS_FAILED
            update_job(job_id, status=status, records_found=found, records_processed=processed,
                       records_failed=failed, last_cursor=str(found),
                       finished_at=datetime.now(timezone.utc).isoformat())
            try:
                from lab.events import get_bus
                get_bus().publish("sync.completed", {
                    "job_id": job_id, "group": job.group_name,
                    "status": status, "processed": processed, "found": found, "failed": failed,
                })
            except Exception:
                pass
            return status == JOB_STATUS_COMPLETE

        except Exception as e:
            logger.error(f"Job {job_id} failed: {e}")
            update_job(job_id, status=JOB_STATUS_FAILED, records_processed=processed,
                       records_failed=failed, error=str(e),
                       finished_at=datetime.now(timezone.utc).isoformat())
            return False

    def _mark_complete(self):
        with self._lock:
            self._running = False
            self._status["overall"] = "complete"
            self._status["completed_at"] = datetime.now(timezone.utc).isoformat()
