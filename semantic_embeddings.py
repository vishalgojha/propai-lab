"""Durable semantic indexing for PropAI entities.

Embeddings are an asynchronous retrieval aid. They never create inventory,
change canonical identities, or auto-merge entities.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Iterable

import httpx

log = logging.getLogger(__name__)

DEFAULT_MODEL = "voyageai/voyage-4-lite"
DEFAULT_DIMENSIONS = 1024
EVAL_THRESHOLDS = {
    "broker_alias": {"metric": "recall_at_5", "minimum": 0.90},
    "building_alias": {"metric": "recall_at_5", "minimum": 0.90},
    "broker": {"metric": "recall_at_5", "minimum": 0.90},
    "building": {"metric": "recall_at_5", "minimum": 0.90},
    "listing": {"metric": "recall_at_10", "minimum": 0.80},
    "requirement": {"metric": "recall_at_10", "minimum": 0.80},
    "locality": {"metric": "recall_at_5", "minimum": 0.90},
}
_PHONE_RE = re.compile(r"(?<!\d)[6-9]\d{9}(?!\d)")
_RAW_PHONE_RE = re.compile(r"(?<!\d)(?:(?:\+?91|0)[\s-]?)?[6-9](?:[\s-]?\d){9}(?!\d)")
# Keep phone-like aliases out of the retrieval document while preserving the
# original alias in the authenticated broker view. This also catches values
# already polluted with masking, e.g. "+23509 80XXXXXX90".
_MASKED_PHONE_RE = re.compile(
    r"(?<!\w)\+?\d{2,5}[\s-]+\d{2,4}[xX]{2,}\d{2,4}(?!\w)"
)
_SPACE_RE = re.compile(r"\s+")
_EMOJI_RE = re.compile(
    "["
    "\\U0001F1E0-\\U0001F1FF"
    "\\U0001F300-\\U0001FAFF"
    "\\u200d\\ufe0f"
    "\\u2600-\\u27bf"
    "]+",
    flags=re.UNICODE,
)
_ALIAS_NOISE_RE = re.compile(
    r"(?:for more details|multiple options|ready to move|contact|call|whatsapp|regards|"
    r"configuration|negotiable|air conditioned|sea view|student|looking for).*$",
    flags=re.IGNORECASE,
)


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        value = ", ".join(str(item) for item in value if item not in (None, ""))
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = _EMOJI_RE.sub(" ", str(value))
    text = _MASKED_PHONE_RE.sub("", text)
    text = _PHONE_RE.sub("", text)
    return _SPACE_RE.sub(" ", text).strip(" ,|-")


def _clean_alias(value: Any) -> str:
    """Clean presentation noise from an alias without changing the source row."""
    text = _clean(value)
    text = re.sub(r"^[\s:;|•▪▫◽♦️👉✨]+", "", text).strip()
    text = _ALIAS_NOISE_RE.sub("", text).strip(" ,|;:-")
    return _SPACE_RE.sub(" ", text).strip()


def _parts(*pairs: tuple[str, Any]) -> str:
    return " | ".join(f"{label}: {text}" for label, value in pairs if (text := _clean(value)))


def build_semantic_document(entity_type: str, row: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return privacy-safe retrieval text and a small display metadata snapshot."""
    if entity_type in {"listing", "requirement"}:
        role = "property listing" if entity_type == "listing" else "property requirement"
        content = _parts(
            ("role", role),
            ("asset", row.get("asset_type")),
            ("transaction", row.get("transaction_type")),
            ("building", row.get("building_name")),
            ("locality", row.get("micro_market") or row.get("locality_resolved") or row.get("locality_raw")),
            ("landmark", row.get("landmark_name")),
            ("configuration", row.get("bhk") or row.get("bhk_options")),
            ("use", row.get("commercial_use_type")),
            ("area sqft", row.get("carpet_area_sqft") or row.get("area_min_sqft")),
            ("furnishing", row.get("furnishing_status") or row.get("fitout_status") or row.get("furnishing_preference")),
            ("title", row.get("summary_title")),
            ("evidence", row.get("normalized_message")),
        )
    elif entity_type == "raw_message":
        raw_payload = row.get("raw_payload") if isinstance(row.get("raw_payload"), dict) else {}
        payload_data = raw_payload.get("data") if isinstance(raw_payload.get("data"), dict) else {}
        chat_label = payload_data.get("conversationName") or row.get("group_name")
        chat_label = _RAW_PHONE_RE.sub(" ", str(chat_label or ""))
        if str(chat_label or "").endswith(("@g.us", "@s.whatsapp.net", "@lid")):
            chat_label = None
        sender_label = _RAW_PHONE_RE.sub(" ", str(row.get("sender") or ""))
        message_text = _RAW_PHONE_RE.sub(" ", str(row.get("message") or ""))
        content = _parts(
            ("entity", "WhatsApp message"),
            ("chat", chat_label),
            ("sender", sender_label),
            ("message type", row.get("message_type")),
            ("message", message_text),
        )
    elif entity_type in {"building", "building_alias"}:
        alias = _clean_alias(row.get("alias"))
        content = _parts(
            ("entity", "building"),
            ("name", alias if entity_type == "building_alias" else row.get("canonical_name")),
            ("canonical", row.get("canonical_name")),
            ("aliases", row.get("aliases")),
            ("locality", row.get("micro_market")),
            ("address", row.get("address")),
            ("developer", row.get("developer")),
            ("pincode", row.get("pincode")),
            ("landmarks", row.get("nearby_landmarks")),
            ("roads", row.get("nearby_roads")),
        )
    elif entity_type == "locality":
        content = _parts(
            ("entity", "locality"),
            ("sub locality", row.get("sub_locality")),
            ("parent locality", row.get("parent_locality")),
            ("city", row.get("city")),
            ("alternate names", row.get("alternate_names")),
            ("landmarks", row.get("landmarks")),
        )
    elif entity_type == "broker":
        content = _parts(
            ("entity", "real estate broker"),
            ("name", row.get("canonical_name") or row.get("alias")),
            ("aliases", row.get("aliases")),
            ("listings", row.get("listing_count")),
            ("requirements", row.get("requirement_count")),
            ("rentals", row.get("rental_count")),
            ("commercial", row.get("commercial_count")),
            ("markets", row.get("market_count")),
            ("buildings", row.get("building_count")),
        )
    elif entity_type == "broker_alias":
        alias = _clean_alias(row.get("alias"))
        canonical_name = _clean(row.get("canonical_name"))
        content = _parts(
            ("entity", "real estate broker alias"),
            ("alias", alias),
            ("canonical broker", canonical_name),
            ("relationship", f"alias of {canonical_name}" if canonical_name else "broker name variant"),
            ("listings", row.get("listing_count")),
            ("requirements", row.get("requirement_count")),
            ("markets", row.get("market_count")),
        )
    else:
        content = _parts(("entity", entity_type), ("text", row))

    metadata = {
        key: row.get(key)
        for key in (
            "id", "alias", "raw_alias", "building_id", "broker_id", "raw_message_id", "canonical_name",
            "primary_phone",
            "building_name", "micro_market", "locality_resolved", "summary_title",
            "asset_type", "transaction_type", "bhk", "commercial_use_type",
            "total_asking_price", "monthly_rent", "budget_min", "budget_max",
            "visibility", "source_scope", "created_at", "updated_at",
            "group_name", "sender", "timestamp", "source", "is_group", "message_type",
        )
        if row.get(key) is not None
    }
    if entity_type == "raw_message" and metadata.get("sender") is not None:
        metadata["sender"] = _clean(_RAW_PHONE_RE.sub("", str(metadata["sender"])))
    return content[:12000], metadata


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def dedupe_plan(prepared: list[tuple], existing_ids: dict[tuple[str, str], int]):
    """Split prepared (job, row, content, metadata, digest) items into work that
    needs a provider call versus duplicates of an already-embedded text.

    Returns (to_embed, links_now, links_after) where links_now holds
    (job, embedding_id) for texts already stored, and links_after holds
    (job, key) for within-batch duplicates whose embedding lands in this run.
    Only raw_message jobs with a tenant dedupe; everything else embeds as before.
    """
    to_embed: list[tuple] = []
    links_now: list[tuple[dict, int]] = []
    links_after: list[tuple[dict, tuple[str, str]]] = []
    seen_new: dict[tuple[str, str], None] = {}
    for item in prepared:
        job, _row, _content, _metadata, digest = item
        if job.get("entity_type") != "raw_message" or not job.get("tenant_id"):
            to_embed.append(item)
            continue
        key = (str(job["tenant_id"]), digest)
        existing = existing_ids.get(key)
        if existing is not None:
            links_now.append((job, existing))
        elif key in seen_new:
            links_after.append((job, key))
        else:
            seen_new[key] = None
            to_embed.append(item)
    return to_embed, links_now, links_after


def normalize_vector(values: Iterable[float], dimensions: int = DEFAULT_DIMENSIONS) -> list[float]:
    vector = [float(value) for value in values]
    if len(vector) < dimensions:
        raise ValueError(f"embedding has {len(vector)} dimensions, expected at least {dimensions}")
    vector = vector[:dimensions]
    norm = math.sqrt(sum(value * value for value in vector))
    if not norm:
        raise ValueError("embedding vector has zero norm")
    return [value / norm for value in vector]


SARVAM_ALLOWED_ENTITY_TYPES = ("raw_message",)
SARVAM_QUERY_PREFIX = "task: search result | query: "
SARVAM_DOCUMENT_PREFIX = "title: none | text: "


def is_sarvam(base_url: str) -> bool:
    return "api.sarvam.ai" in (base_url or "")


def pad_vector(values: Iterable[float], dimensions: int = DEFAULT_DIMENSIONS) -> list[float]:
    """Unit vector narrower than the fixed pgvector width: append zeros. Dot products and cosine are unchanged."""
    vector = [float(value) for value in values]
    if len(vector) > dimensions:
        raise ValueError(f"embedding has {len(vector)} dimensions, more than {dimensions}")
    norm = math.sqrt(sum(value * value for value in vector))
    if not norm:
        raise ValueError("embedding vector has zero norm")
    return [value / norm for value in vector] + [0.0] * (dimensions - len(vector))


def token_upper_bound(texts: Iterable[str], input_type: str = "search_document") -> int:
    """Safe upper bound on billed input tokens for the Sarvam model: one token per UTF-8 byte of the prefixed text,
    plus 4 for special tokens. A subword tokenizer with byte fallback never emits more tokens than bytes, so this
    holds for Indic scripts too (it is deliberately loose, not an estimate)."""
    prefix = SARVAM_QUERY_PREFIX if input_type == "search_query" else SARVAM_DOCUMENT_PREFIX
    return sum(len((prefix + t).encode("utf-8")) + 4 for t in texts)


class BudgetExhausted(RuntimeError):
    pass


class InputTooLong(ValueError):
    pass


SARVAM_MAX_INPUT_TOKENS = 8192


def estimated_input_tokens(text: str) -> int:
    """Mirror of the provider's pre-tokenisation estimate (about 1.25 tokens per word), kept deliberately high:
    the larger of word-based and byte/6 so long scripts without spaces are caught too."""
    return max(int(len(text.split()) * 1.25) + 1, len(text.encode("utf-8")) // 6)


def reserve_budget(client: Any, texts: list[str], input_type: str) -> tuple[int | None, int]:
    """Atomic durable reservation against the authorization-scoped ceiling, BEFORE any provider call.
    Fails closed: no grant id, RPC error, or ceiling reached all raise BudgetExhausted."""
    grant = os.getenv("SEMANTIC_BUDGET_GRANT", "").strip()
    if not grant:
        raise BudgetExhausted("semantic_budget_grant_not_configured")
    tokens = token_upper_bound(texts, input_type)
    try:
        reservation = _rpc_data(client, "reserve_embedding_budget", {"p_grant": grant, "p_tokens": tokens})
    except Exception as exc:  # RPC missing, network, permission: never proceed without a reservation
        raise BudgetExhausted(f"semantic_budget_unavailable: {type(exc).__name__}") from exc
    if not reservation:
        raise BudgetExhausted("semantic_budget_ceiling_reached")
    return int(reservation), tokens


def valid_usage(value: Any) -> bool:
    """A usable usage report is a finite, non-negative whole number that is not a bool. Missing is not zero."""
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, float):
        return math.isfinite(value) and value >= 0 and value == int(value)
    return isinstance(value, int) and value >= 0


def settle_budget(client: Any, reservation: int | None, actual_tokens: Any) -> None:
    """Refund only on a valid usage report. Missing/invalid usage keeps the full reservation. Usage above the reserved
    bound halts the grant in the database; raise so callers stop instead of silently continuing."""
    if reservation is None:
        return
    grant = os.getenv("SEMANTIC_BUDGET_GRANT", "").strip()
    if not valid_usage(actual_tokens):
        log.error("embedding usage missing or invalid; reservation stays fully counted")
        return
    try:
        outcome = _rpc_data(client, "settle_embedding_budget", {"p_grant": grant, "p_reservation": reservation, "p_actual_tokens": int(actual_tokens)})
    except Exception:
        log.warning("embedding budget settle failed; reservation stays counted")
        return
    if outcome == "halted":
        raise BudgetExhausted("semantic_budget_halted_usage_exceeded_bound")


def sarvam_message_text(row: dict[str, Any]) -> str:
    """The only text sent to Sarvam for a raw message: the message body itself (phone-like digit runs stripped by the
    same pattern the local document uses). Chat name, sender and type labels are not sent. Names or numbers written
    inside the message text are NOT redacted."""
    return _RAW_PHONE_RE.sub(" ", str(row.get("message") or "")).strip()


def budgeted_embed(storage_client: Any, client: "EmbeddingClient", texts: list[str], *, input_type: str) -> list[list[float]]:
    """Every provider call goes through here. Sarvam calls reserve budget first (fail closed) and settle afterwards."""
    if not is_sarvam(getattr(client.config, "base_url", "")):
        return client.embed(texts, input_type=input_type)
    for text in texts:
        if estimated_input_tokens(text) > SARVAM_MAX_INPUT_TOKENS:
            raise InputTooLong("sarvam_input_too_long")  # never truncate silently; no reservation, no call
    reservation, _tokens = reserve_budget(storage_client, texts, input_type)
    try:
        vectors = client.embed(texts, input_type=input_type)
    except Exception:
        # Outcome unknown (timeout or HTTP error may still have billed): reservation stays counted.
        raise
    settle_budget(storage_client, reservation, client.last_usage_tokens)
    return vectors


def vector_literal(values: Iterable[float]) -> str:
    return "[" + ",".join(f"{value:.9g}" for value in values) + "]"


def _rpc_data(client: Any, name: str, params: dict[str, Any]) -> Any:
    """Support both supabase-py builders and PropAI's direct REST client."""
    result = client.rpc(name, params)
    if hasattr(result, "execute"):
        result = result.execute()
    return getattr(result, "data", result)


@dataclass(frozen=True)
class EmbeddingConfig:
    api_key: str
    base_url: str
    model: str
    dimensions: int
    timeout_seconds: float

    @classmethod
    def from_env(cls) -> "EmbeddingConfig":
        return cls(
            api_key=(
                os.getenv("EMBEDDING_API_KEY")
                or os.getenv("OPENROUTER_API_KEY")
                or os.getenv("DOUBLEWORD_EMBEDDING_API_KEY")
                or os.getenv("DOUBLEWORD_API_KEY")
                or ""
            ).strip(),
            base_url=(os.getenv("EMBEDDING_BASE_URL") or "https://openrouter.ai/api/v1").rstrip("/"),
            model=(os.getenv("EMBEDDING_MODEL") or DEFAULT_MODEL).strip(),
            dimensions=int(os.getenv("EMBEDDING_DIMENSIONS") or DEFAULT_DIMENSIONS),
            timeout_seconds=float(os.getenv("EMBEDDING_TIMEOUT_SECONDS") or 30),
        )


class EmbeddingClient:
    def __init__(self, config: EmbeddingConfig | None = None):
        self.config = config or EmbeddingConfig.from_env()
        if self.config.dimensions != DEFAULT_DIMENSIONS:
            raise ValueError(f"EMBEDDING_DIMENSIONS must be {DEFAULT_DIMENSIONS}")

    @property
    def configured(self) -> bool:
        return bool(self.config.api_key and self.config.model)

    last_usage_tokens: int | None = None

    def _embed_sarvam(self, texts: list[str], *, input_type: str) -> list[list[float]]:
        # Sarvam EmbeddingGemma 2 (POST /v2/embeddings): task prefix required, `dimensions` rejected, 768-d unit vectors.
        prefix = SARVAM_QUERY_PREFIX if input_type == "search_query" else SARVAM_DOCUMENT_PREFIX
        self.last_usage_tokens = None
        response = httpx.post(
            f"{self.config.base_url}/embeddings",
            headers={"api-subscription-key": self.config.api_key, "Content-Type": "application/json"},
            json={"model": self.config.model, "input": [prefix + text for text in texts], "encoding_format": "float"},
            timeout=self.config.timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
        usage = body.get("usage") or {}
        tokens = usage.get("total_tokens", usage.get("prompt_tokens"))
        self.last_usage_tokens = int(tokens) if isinstance(tokens, (int, float)) else None
        items = sorted((body.get("data") or []), key=lambda item: int(item.get("index", 0)))
        if len(items) != len(texts):
            raise RuntimeError(f"embedding provider returned {len(items)} vectors for {len(texts)} texts")
        return [pad_vector(item.get("embedding") or [], self.config.dimensions) for item in items]

    def embed(self, texts: list[str], *, input_type: str) -> list[list[float]]:
        if not self.configured:
            raise RuntimeError("EMBEDDING_API_KEY/OPENROUTER_API_KEY is not configured")
        if is_sarvam(self.config.base_url):
            return self._embed_sarvam(texts, input_type=input_type)
        is_openrouter = "openrouter.ai" in self.config.base_url
        is_openrouter_nvidia = is_openrouter and self.config.model.startswith("nvidia/")
        is_openrouter_voyage = is_openrouter and self.config.model.startswith("voyageai/")
        provider_input_type = input_type
        if is_openrouter_nvidia:
            provider_input_type = {
                "search_query": "query",
                "search_document": "passage",
            }.get(input_type, input_type)
        elif is_openrouter_voyage:
            provider_input_type = {
                "search_query": "query",
                "search_document": "document",
            }.get(input_type, input_type)
        payload: dict[str, Any] = {
            "model": self.config.model,
            "input": texts,
            "encoding_format": "float",
            "input_type": provider_input_type,
        }
        # OpenRouter's NVIDIA endpoint currently exposes only its native 2048
        # dimensions. Fetch that vector and deterministically slice/normalize
        # it below for PropAI's fixed 1024-dimension pgvector index.
        if not is_openrouter_nvidia:
            payload["dimensions"] = self.config.dimensions
        response = httpx.post(
            f"{self.config.base_url}/embeddings",
            headers={"Authorization": f"Bearer {self.config.api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=self.config.timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
        items = sorted(body.get("data") or [], key=lambda item: int(item.get("index", 0)))
        if len(items) != len(texts):
            raise RuntimeError(f"embedding provider returned {len(items)} vectors for {len(texts)} texts")
        return [normalize_vector(item.get("embedding") or [], self.config.dimensions) for item in items]


class SemanticIndexWorker:
    def __init__(self, storage: Any, *, batch_size: int = 16, poll_seconds: float = 5, max_attempts: int = 5, backfill_enqueue_interval_seconds: float = 60):
        self.storage = storage
        self.client = EmbeddingClient()
        self.batch_size = max(1, min(batch_size, 64))
        self.poll_seconds = max(1.0, poll_seconds)
        self.max_attempts = max_attempts
        self.backfill_enqueue_interval_seconds = max(30.0, backfill_enqueue_interval_seconds)
        self.provider_pause_hours = max(1.0, float(os.getenv("SEMANTIC_PROVIDER_PAUSE_HOURS", "24")))
        self._provider_paused_until = 0.0
        self._last_backfill_enqueue_at = 0.0
        self.last_run_stats = {"attempted": 0, "succeeded": 0, "failed": 0}

    @staticmethod
    def _is_billing_failure(exc: BaseException) -> bool:
        response = getattr(exc, "response", None)
        return getattr(response, "status_code", None) == 402 or "402 Payment Required" in str(exc)

    def _pause_provider(self, jobs: list[dict[str, Any]], exc: BaseException) -> None:
        """Stop a provider billing outage from becoming a hot retry loop."""
        self._provider_paused_until = time.time() + self.provider_pause_hours * 3600
        scheduled = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._provider_paused_until))
        reason = f"provider_paused: HTTP 402 from embedding provider ({str(exc)[:700]})"
        for job in jobs:
            self._mark(
                job["id"],
                status="failed",
                attempts=max(self.max_attempts, int(job.get("attempts") or 0)),
                scheduled_after=scheduled,
                last_error=reason,
            )
        log.error("Pausing semantic embedding provider for %.1f hours after HTTP 402", self.provider_pause_hours)

    def _third_party(self) -> bool:
        client = getattr(self, "client", None)
        return bool(client and is_sarvam(getattr(client.config, "base_url", "")))

    def _scope_unset_logged(self) -> bool:
        if not getattr(self, "_scope_warned", False):
            log.error("sarvam_scope_not_configured: SEMANTIC_ALLOWED_TENANT_IDS is empty; third-party indexing is paused")
            self._scope_warned = True
        return True

    def _scope(self) -> tuple[list[str], list[str]] | None:
        """Activation fence for third-party providers. Fail closed: no tenant allowlist, no fetch."""
        if not self._third_party():
            return None
        tenants = [t.strip() for t in os.getenv("SEMANTIC_ALLOWED_TENANT_IDS", "").split(",") if t.strip()]
        if not tenants:
            self._scope_unset_logged()
            return ()  # unset allowlist: safe pause (empty tuple), never an exception loop
        return tenants, list(SARVAM_ALLOWED_ENTITY_TYPES)  # fixed in code: env cannot widen the rollout

    def _scoped_query(self, scope):
        return (
            self.storage.client.table("semantic_embedding_jobs")
            .select("*")
            .in_("status", ["pending", "failed"])
            .lte("scheduled_after", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            .lt("attempts", self.max_attempts)
            .in_("tenant_id", scope[0])
            .in_("entity_type", scope[1])
        )

    def _fetch_scoped_jobs(self, scope) -> list[dict[str, Any]]:
        """Select only eligible jobs. Excluded jobs are skipped in memory and never written to; a per-process id cursor
        moves the scan past them, so the shared queue is not mutated and the scan does not starve."""
        require_public = os.getenv("SEMANTIC_REQUIRE_PUBLIC_GROUP_SOURCE", "true").lower() != "false"
        max_scan = int(os.getenv("SEMANTIC_MAX_SCAN_JOBS", "500"))
        cursor = getattr(self, "_scope_cursor", 0)
        kept: list[dict[str, Any]] = []
        scanned = 0
        while len(kept) < self.batch_size and scanned < max_scan:
            page = self._scoped_query(scope).gt("id", cursor).order("id").limit(self.batch_size).execute().data or []
            if not page:
                cursor = 0
                break
            for job in page:
                cursor = max(cursor, int(job["id"]))
                scanned += 1
                if job.get("entity_type") == "raw_message" and require_public and not _rpc_data(
                    self.storage.client, "raw_message_has_public_group_source", {"p_raw_message_id": job["source_id"]}
                ):
                    continue
                kept.append(job)
                if len(kept) >= self.batch_size:
                    break
        self._scope_cursor = cursor
        return kept

    def _fetch_jobs(self) -> list[dict[str, Any]]:
        scope = self._scope()
        if scope == ():
            return []
        if scope:
            return self._fetch_scoped_jobs(scope)
        return self._fetch_unscoped_jobs()

    def _fetch_unscoped_jobs(self) -> list[dict[str, Any]]:
        result = (
            self.storage.client.table("semantic_embedding_jobs")
            .select("*")
            .in_("status", ["pending", "failed"])
            .lte("scheduled_after", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            .lt("attempts", self.max_attempts)
            .order("priority", desc=True)
            .order("id")
            .limit(self.batch_size)
            .execute()
        )
        return result.data or []

    def _fetch_source(self, job: dict[str, Any]) -> dict[str, Any] | None:
        result = (
            self.storage.client.table(job["source_table"])
            .select("*")
            .eq("id", job["source_id"])
            .limit(1)
            .execute()
        )
        row = (result.data or [None])[0]
        if row and job.get("entity_type") == "building_alias" and row.get("building_id"):
            building_result = (
                self.storage.client.table("buildings")
                .select("canonical_name,micro_market,address,developer,pincode,nearby_landmarks,nearby_roads")
                .eq("id", row["building_id"])
                .limit(1)
                .execute()
            )
            building = (building_result.data or [None])[0]
            if building:
                row = {**row, **building, "raw_alias": row.get("alias")}
        elif row and job.get("entity_type") == "building":
            alias_result = (
                self.storage.client.table("building_name_aliases")
                .select("alias")
                .eq("building_id", job["source_id"])
                .limit(20)
                .execute()
            )
            row = {**row, "aliases": [item.get("alias") for item in alias_result.data or [] if item.get("alias")]}
        elif row and job.get("entity_type") == "broker_alias" and row.get("broker_id"):
            broker_result = (
                self.storage.client.table("brokers")
                .select("canonical_name,primary_phone,listing_count,requirement_count,market_count")
                .eq("id", row["broker_id"])
                .limit(1)
                .execute()
            )
            broker = (broker_result.data or [None])[0]
            if broker:
                row = {**row, **broker, "raw_alias": row.get("alias")}
        elif row and job.get("entity_type") == "broker":
            alias_result = (
                self.storage.client.table("broker_aliases")
                .select("alias")
                .eq("broker_id", job["source_id"])
                .limit(20)
                .execute()
            )
            row = {**row, "aliases": [item.get("alias") for item in alias_result.data or [] if item.get("alias")]}
        return row

    def _existing_raw_embedding_ids(self, prepared: list[tuple]) -> dict[tuple[str, str], int]:
        """(tenant_id, content_hash) -> embedding id for raw_message vectors of the
        current model, used to dedupe before any provider call."""
        by_tenant: dict[str, set[str]] = {}
        for job, _row, _content, _metadata, digest in prepared:
            if job.get("entity_type") == "raw_message" and job.get("tenant_id"):
                by_tenant.setdefault(str(job["tenant_id"]), set()).add(digest)
        found: dict[tuple[str, str], int] = {}
        for tenant, digests in by_tenant.items():
            rows = (
                self.storage.client.table("semantic_embeddings")
                .select("id, content_hash")
                .eq("entity_type", "raw_message")
                .eq("model", self.client.config.model)
                .eq("tenant_id", tenant)
                .in_("content_hash", sorted(digests))
                .execute()
            ).data or []
            for row in rows:
                found[(tenant, row["content_hash"])] = row["id"]
        return found

    def _link_source(self, embedding_id: int, job: dict[str, Any]) -> None:
        self.storage.client.table("semantic_embedding_sources").upsert({
            "embedding_id": embedding_id,
            "source_table": job["source_table"],
            "source_id": job["source_id"],
            "tenant_id": job.get("tenant_id"),
        }, on_conflict="embedding_id,source_table,source_id").execute()

    def _mark(self, job_id: int, **values: Any) -> None:
        values["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.storage.client.table("semantic_embedding_jobs").update(values).eq("id", job_id).execute()

    def run_once(self) -> int:
        if time.time() < getattr(self, "_provider_paused_until", 0.0):
            self.last_run_stats = {"attempted": 0, "succeeded": 0, "failed": 0, "provider_paused": 1}
            return 0
        if self._third_party() and self._scope() == ():
            self.last_run_stats = {"attempted": 0, "succeeded": 0, "failed": 0, "scope_not_configured": 1}
            return 0
        jobs = self._fetch_jobs()
        if not jobs and self._third_party():
            self.last_run_stats = {"attempted": 0, "succeeded": 0, "failed": 0}
            return 0  # no global enqueue for third-party providers
        if not jobs:
            # Fresh-first bounded backfill. The RPC queues at most a small
            # page per source table and never scans historical stale inventory.
            now = time.monotonic()
            if (
                self._last_backfill_enqueue_at <= 0
                or now - self._last_backfill_enqueue_at >= self.backfill_enqueue_interval_seconds
            ):
                self._last_backfill_enqueue_at = now
                _rpc_data(self.storage.client, "enqueue_semantic_backfill", {
                    "p_limit": max(5, self.batch_size // 2),
                })
            jobs = self._fetch_jobs()
            if not jobs:
                self.last_run_stats = {"attempted": 0, "succeeded": 0, "failed": 0}
                return 0
        attempted = len(jobs)
        failed = 0
        prepared: list[tuple[dict[str, Any], dict[str, Any], str, dict[str, Any], str]] = []
        for job in jobs:
            self._mark(job["id"], status="running", attempts=int(job.get("attempts") or 0) + 1,
                       started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            try:
                row = self._fetch_source(job)
                if not row:
                    self.storage.client.table("semantic_embeddings").delete().eq("source_table", job["source_table"]).eq("source_id", job["source_id"]).execute()
                    self._mark(job["id"], status="completed", completed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                    continue
                if self._third_party() and (str(row.get("tenant_id")) != str(job.get("tenant_id")) or row.get("is_group") is not True):
                    self._fail(job, RuntimeError("sarvam_scope_mismatch: row tenant or group flag differs from job"))
                    failed += 1
                    continue
                content, metadata = build_semantic_document(job["entity_type"], row)
                if self._third_party():
                    content = sarvam_message_text(row)  # message text only: no chat name, sender or labels leave the system
                if not content:
                    raise ValueError("entity produced empty semantic content")
                prepared.append((job, row, content, metadata, content_hash(content)))
            except Exception as exc:
                self._fail(job, exc)
                failed += 1
        if not prepared:
            self.last_run_stats = {"attempted": attempted, "succeeded": 0, "failed": failed}
            return 0
        # Dedupe before any provider call: identical raw message texts (the same
        # listing cross-posted across groups) share one stored vector and only
        # link their source message to it.
        linked_now: list[tuple[dict[str, Any], int]] = []
        links_after: list[tuple[dict[str, Any], tuple[str, str]]] = []
        if any(item[0].get("entity_type") == "raw_message" and item[0].get("tenant_id") for item in prepared):
            try:
                existing_ids = self._existing_raw_embedding_ids(prepared)
            except Exception:
                existing_ids = {}  # dedupe is an optimization; never block embedding on it
            prepared, linked_now, links_after = dedupe_plan(prepared, existing_ids)
        linked = 0
        for job, embedding_id in linked_now:
            try:
                self._link_source(embedding_id, job)
                self._mark(job["id"], status="completed", last_error=None,
                           completed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                linked += 1
            except Exception as exc:
                self._fail(job, exc)
                failed += 1
        if not prepared:
            self.last_run_stats = {"attempted": attempted, "succeeded": linked, "failed": failed, "linked": linked}
            return linked
        try:
            if self._third_party():
                keep = []
                for item in prepared:
                    if estimated_input_tokens(item[2]) > SARVAM_MAX_INPUT_TOKENS:
                        self._fail(item[0], InputTooLong("sarvam_input_too_long"))  # only the offending job
                        failed += 1
                    else:
                        keep.append(item)
                prepared = keep
                if not prepared:
                    self.last_run_stats = {"attempted": attempted, "succeeded": 0, "failed": failed}
                    return 0
            vectors = budgeted_embed(self.storage.client, self.client, [item[2] for item in prepared], input_type="search_document")
        except InputTooLong as exc:
            for job, *_ in prepared:
                self._fail(job, exc)
            self.last_run_stats = {"attempted": attempted, "succeeded": 0, "failed": len(prepared)}
            return 0
        except BudgetExhausted as exc:
            # Not a job failure: hand the jobs back untouched (attempts not consumed) and stop for an hour.
            self._provider_paused_until = time.time() + 3600
            for job, *_ in prepared:
                self._mark(job["id"], status="pending", attempts=int(job.get("attempts") or 0), last_error=f"budget: {exc}"[:300])
            self.last_run_stats = {"attempted": attempted, "succeeded": 0, "failed": 0, "budget_exhausted": 1}
            return 0
        except Exception as exc:
            if self._is_billing_failure(exc):
                self._pause_provider([job for job, *_ in prepared], exc)
            else:
                for job, *_ in prepared:
                    self._fail(job, exc)
            failed += len(prepared)
            self.last_run_stats = {"attempted": attempted, "succeeded": 0, "failed": failed}
            return 0
        stored = 0
        stored_raw: list[tuple[dict[str, Any], str]] = []
        for (job, _row, content, metadata, digest), vector in zip(prepared, vectors):
            try:
                self.storage.client.table("semantic_embeddings").upsert({
                    "tenant_id": job.get("tenant_id"),
                    "entity_type": job["entity_type"],
                    "source_table": job["source_table"],
                    "source_id": job["source_id"],
                    "model": self.client.config.model,
                    "dimensions": self.client.config.dimensions,
                    "content": content,
                    "content_hash": digest,
                    "metadata": metadata,
                    "embedding": vector_literal(vector),
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }, on_conflict="source_table,source_id,model").execute()
                self._mark(job["id"], status="completed", last_error=None,
                           completed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                stored += 1
                if job.get("entity_type") == "raw_message" and job.get("tenant_id"):
                    stored_raw.append((job, digest))
            except Exception as exc:
                self._fail(job, exc)
                failed += 1
        if stored_raw or links_after:
            # Link every fresh vector to its own source message, then resolve
            # within-batch duplicates to the vector just stored.
            try:
                new_ids = self._existing_raw_embedding_ids(
                    [(j, None, None, None, d) for j, d in stored_raw]
                )
            except Exception:
                new_ids = {}
            for job, digest in stored_raw:
                embedding_id = new_ids.get((str(job["tenant_id"]), digest))
                if embedding_id is None:
                    continue
                try:
                    self._link_source(embedding_id, job)
                except Exception:
                    pass  # missing link only narrows fan-out; the vector itself is stored
            for job, key in links_after:
                embedding_id = new_ids.get(key)
                if embedding_id is None:
                    self._fail(job, RuntimeError("dedupe link target missing after store"))
                    failed += 1
                    continue
                try:
                    self._link_source(embedding_id, job)
                    self._mark(job["id"], status="completed", last_error=None,
                               completed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
                    linked += 1
                except Exception as exc:
                    self._fail(job, exc)
                    failed += 1
        self.last_run_stats = {"attempted": attempted, "succeeded": stored + linked, "failed": failed,
                               "stored": stored, "linked": linked}
        return stored + linked

    def _fail(self, job: dict[str, Any], exc: Exception) -> None:
        attempts = int(job.get("attempts") or 0) + 1
        delay = min(3600, 15 * (2 ** min(attempts, 8)))
        scheduled = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + delay))
        self._mark(job["id"], status="failed", last_error=str(exc)[:1000], scheduled_after=scheduled)


def semantic_search(storage: Any, query: str, *, entity_types: list[str] | None = None,
                    tenant_id: str | None = None, limit: int = 20,
                    min_similarity: float = 0.25) -> list[dict[str, Any]]:
    if not tenant_id:
        return []  # fail closed: a missing tenant must never reach the matcher (or the provider)
    client = EmbeddingClient()
    vector = budgeted_embed(storage.client, client, [query], input_type="search_query")[0]
    result = _rpc_data(storage.client, "match_semantic_embeddings", {
        "p_query_embedding": vector_literal(vector),
        "p_entity_types": entity_types,
        "p_tenant_id": tenant_id,
        "p_limit": limit,
        "p_min_similarity": min_similarity,
        "p_model": client.config.model,
    })
    return result or []


def run_semantic_retrieval_evals(storage: Any, *, limit: int = 100) -> dict[str, Any]:
    """Run the grounded golden retrieval set against the live search function.

    A case passes only when its expected source row appears in its configured
    top-k. This measures retrieval behaviour without allowing the evaluator to
    create, merge, or mutate any market entity.
    """
    cases_result = (
        storage.client.table("semantic_retrieval_eval_cases")
        .select("*")
        .eq("active", True)
        .order("id")
        .limit(max(1, min(int(limit), 100)))
        .execute()
    )
    cases = cases_result.data or []
    if not cases:
        return {
            "total": 0,
            "passed": 0,
            "failed": 0,
            "errors": 0,
            "model": EmbeddingClient().config.model,
            "ran_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "gate_passed": None,
            "recall_at_5": 0.0,
            "recall_at_10": 0.0,
            "mrr": 0.0,
            "by_entity": {},
            "thresholds": EVAL_THRESHOLDS,
        }

    client = EmbeddingClient()
    if not client.configured:
        raise RuntimeError("EMBEDDING_API_KEY/OPENROUTER_API_KEY is not configured")
    ran_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    passed = failed = errors = 0
    ranks_by_entity: dict[str, list[int | None]] = {}

    def record_rank(entity_type: str, rank: int | None) -> None:
        ranks_by_entity.setdefault(entity_type, []).append(rank)

    def update_case(case_id: int, values: dict[str, Any]) -> None:
        values.update({"last_run_at": ran_at, "last_model": client.config.model, "updated_at": ran_at})
        storage.client.table("semantic_retrieval_eval_cases").update(values).eq("id", case_id).execute()

    queries = [str(case.get("query") or "") for case in cases]
    for start in range(0, len(cases), 32):
        batch_cases = cases[start:start + 32]
        batch_queries = queries[start:start + 32]
        try:
            vectors = budgeted_embed(storage.client, client, batch_queries, input_type="search_query")
        except Exception as exc:
            message = str(exc)[:1000]
            for case in batch_cases:
                try:
                    update_case(int(case["id"]), {
                        "last_status": "error",
                        "last_rank": None,
                        "last_similarity": None,
                        "last_error": message,
                    })
                except Exception:
                    log.exception("Failed to record semantic eval error for case %s", case.get("id"))
                record_rank(str(case.get("entity_type") or "unknown"), None)
                errors += 1
            continue

        def evaluate_case(case: dict[str, Any], vector: list[float]) -> tuple[str, int | None, float | None, bool, int]:
            try:
                target_entity_type = str(case.get("target_entity_type") or case["entity_type"])
                rows = _rpc_data(storage.client, "match_semantic_embeddings", {
                    "p_query_embedding": vector_literal(vector),
                    "p_entity_types": [target_entity_type],
                    "p_tenant_id": case.get("tenant_id"),
                    "p_limit": max(20, int(case.get("top_k") or 5)),
                    "p_min_similarity": 0.0,
                    "p_model": client.config.model,
                }) or []
                expected_table = str(case.get("target_source_table") or case["source_table"])
                expected_id = int(case.get("target_source_id") or case["source_id"])
                expected_rank = None
                expected_similarity = None
                for index, row in enumerate(rows, start=1):
                    if str(row.get("source_table")) == expected_table and int(row.get("source_id") or 0) == expected_id:
                        expected_rank = index
                        expected_similarity = float(row.get("similarity") or 0)
                        break
                top_k = max(1, min(int(case.get("top_k") or 5), 20))
                is_pass = expected_rank is not None and expected_rank <= top_k
                update_case(int(case["id"]), {
                    "last_status": "passed" if is_pass else "failed",
                    "last_rank": expected_rank,
                    "last_similarity": expected_similarity,
                    "last_error": None,
                })
                return str(case["entity_type"]), expected_rank, expected_similarity, is_pass, 0
            except Exception as exc:
                try:
                    update_case(int(case["id"]), {
                        "last_status": "error",
                        "last_rank": None,
                        "last_similarity": None,
                        "last_error": str(exc)[:1000],
                    })
                except Exception:
                    log.exception("Failed to record semantic eval error for case %s", case.get("id"))
                return str(case.get("entity_type") or "unknown"), None, None, False, 1

        # Each retrieval RPC is independent. Running them concurrently keeps
        # the admin action below the reverse-proxy timeout for a 100-case
        # golden set without changing ranking or pass/fail semantics.
        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(evaluate_case, case, vector) for case, vector in zip(batch_cases, vectors)]
            for future in futures:
                entity_type, rank, _similarity, is_pass, is_error = future.result()
                record_rank(entity_type, rank)
                if is_error:
                    errors += 1
                elif is_pass:
                    passed += 1
                else:
                    failed += 1

    all_ranks = [rank for ranks in ranks_by_entity.values() for rank in ranks]

    def metrics(ranks: list[int | None]) -> dict[str, Any]:
        total = len(ranks)
        recall_at_5 = sum(1 for rank in ranks if rank is not None and rank <= 5) / total if total else 0.0
        recall_at_10 = sum(1 for rank in ranks if rank is not None and rank <= 10) / total if total else 0.0
        mrr = sum(1 / rank for rank in ranks if rank is not None and rank > 0) / total if total else 0.0
        return {
            "total": total,
            "recall_at_5": round(recall_at_5, 4),
            "recall_at_10": round(recall_at_10, 4),
            "mrr": round(mrr, 4),
        }

    by_entity: dict[str, dict[str, Any]] = {}
    for entity_type, ranks in ranks_by_entity.items():
        item = metrics(ranks)
        threshold = EVAL_THRESHOLDS.get(entity_type, {"metric": "recall_at_5", "minimum": 0.90})
        actual = float(item[threshold["metric"]])
        item.update({
            "threshold_metric": threshold["metric"],
            "threshold": threshold["minimum"],
            "gate_passed": item["total"] > 0 and actual >= threshold["minimum"],
        })
        by_entity[entity_type] = item

    overall = metrics(all_ranks)
    gate_passed = bool(by_entity) and errors == 0 and all(item["gate_passed"] for item in by_entity.values())
    summary = {
        "total": len(cases),
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "model": client.config.model,
        "ran_at": ran_at,
        "gate_passed": gate_passed,
        "recall_at_5": overall["recall_at_5"],
        "recall_at_10": overall["recall_at_10"],
        "mrr": overall["mrr"],
        "by_entity": by_entity,
        "thresholds": EVAL_THRESHOLDS,
    }
    recorder = getattr(storage, "record_semantic_retrieval_eval_run", None)
    if callable(recorder):
        recorder(summary)
    return summary
