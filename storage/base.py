"""Storage abstraction — all database access goes through here."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional


# ── Failure classification ────────────────────────────────────────

#: Machine causes a caller can act on differently. Anything the storage layer
#: raises that is not one of these stays an ``upstream_error``.
STATEMENT_TIMEOUT = "statement_timeout"
QUERY_TIMEOUT = "query_timeout"
UPSTREAM_UNAVAILABLE = "upstream_unavailable"
UPSTREAM_ERROR = "upstream_error"


class StorageError(RuntimeError):
    """A storage failure that keeps its cause instead of only its message.

    Subclasses RuntimeError so every existing ``except Exception`` and
    ``except RuntimeError`` handler keeps working unchanged, and adds the two
    facts an API layer needs to choose between retry, narrower work and a
    plain report: the classified cause and the upstream HTTP status.
    """

    def __init__(self, message: str, *, code: str = UPSTREAM_ERROR, upstream_status: int | None = None):
        super().__init__(message)
        self.code = code
        self.upstream_status = upstream_status


def classify_storage_failure(status: int | None, body: str) -> str:
    """Map an upstream failure to a cause the caller can act on.

    PostgREST reports a server-side statement timeout as HTTP 500 with
    PostgreSQL SQLSTATE 57014 ("canceling statement due to statement
    timeout"). That is a different situation from the database being down:
    one is fixed by asking for less work, the other by waiting.
    """
    text = str(body or "").lower()
    timeout_marker = (
        "57014" in text
        or "statement timeout" in text
        or "canceling statement" in text
        or "cancelling statement" in text
        or "timeout expired" in text
    )
    if status in (500, 503, 504) and timeout_marker:
        return STATEMENT_TIMEOUT
    if status == 408:
        return QUERY_TIMEOUT
    if status in (502, 503, 504):
        return UPSTREAM_UNAVAILABLE
    return UPSTREAM_ERROR


# ── Domain models ─────────────────────────────────────────────────


@dataclass
class RawMessage:
    id: int = 0
    group_name: str = ""
    sender: str = ""
    sender_jid: Optional[str] = None
    sender_phone: Optional[str] = None
    message: str = ""
    message_hash: Optional[str] = None
    author_content_fingerprint: Optional[str] = None
    repeat_of_raw_message_id: Optional[int] = None
    message_type: str = "text"
    attachments: str = "[]"
    reply_context: str = "{}"
    timestamp: str = ""
    source: str = "WHATSAPP"
    raw_payload: str = "{}"
    message_uid: Optional[str] = None
    pipeline_version: Optional[str] = None
    synced_at: Optional[str] = None
    event_id: Optional[str] = None
    is_group: bool = False
    processed: bool = False
    processed_at: Optional[str] = None
    tenant_id: Optional[str] = None
    parent_message_id: Optional[int] = None
    split_index: Optional[int] = None
    extraction_superseded: bool = False
    created_at: str = ""


@dataclass
class ParsedObservation:
    id: int = 0
    raw_message_id: int = 0
    message_type: Optional[str] = None
    intent: Optional[str] = None
    principal: Optional[str] = None
    bhk: Optional[str] = None
    configuration: Optional[str] = None
    price: Optional[float] = None
    price_unit: Optional[str] = None
    price_model: Optional[str] = None
    price_per_sqft: Optional[float] = None
    rent_per_sqft: Optional[float] = None
    budget_max: Optional[float] = None
    monthly_rent: Optional[float] = None
    total_asking_price: Optional[float] = None
    area_sqft: Optional[float] = None
    area_min_sqft: Optional[float] = None
    area_max_sqft: Optional[float] = None
    furnishing: Optional[str] = None
    furnishing_canonical: Optional[str] = None
    location_raw: Optional[str] = None
    location: Optional[str] = None       # JSON: structured location from parse_location()
    building_name: Optional[str] = None
    building_id: Optional[int] = None
    landmark_name: Optional[str] = None
    street_name: Optional[str] = None
    area: Optional[str] = None
    micro_market: Optional[str] = None
    locality_id: Optional[int] = None
    locality_match_status: Optional[str] = None
    locality_confidence: Optional[str] = None
    developer: Optional[str] = None
    asset_type: Optional[str] = None
    property_type: Optional[str] = None
    transaction_type: Optional[str] = None
    commercial_use_type: Optional[str] = None
    fitout_status: Optional[str] = None
    occupancy_type: Optional[str] = None
    floor_range: Optional[str] = None
    availability_status: Optional[str] = None
    possession_status: Optional[str] = None
    possession_date: Optional[str] = None
    available_from: Optional[str] = None
    ready_by: Optional[str] = None
    construction_stage: Optional[str] = None
    launch_timeline: Optional[str] = None
    expected_possession: Optional[str] = None
    broker_name: Optional[str] = None
    # Transport identity (WhatsApp sender/display name) is provenance metadata,
    # not a broker name inferred from the listing body. Carry the marker through
    # the legacy adapter so the typed persistence guard makes the same decision.
    _broker_name_from_transport: bool = False
    broker_phone: Optional[str] = None
    profile_name: Optional[str] = None
    listing_index: int = 0
    forwarded: int = 0
    confidence: float = 0.0
    extraction_confidence_score: float = 0.0
    raw_payload: str = "{}"
    event_id: Optional[str] = None
    created_at: str = ""
    embedding: Optional[bytes] = None  # float32 numpy array packed via pack_embedding
    summary_title: Optional[str] = None
    normalized_message: Optional[str] = None
    tenant_id: Optional[str] = None
    ai_extraction: Optional[dict] = None
    # Structural classification produced before provider extraction. This is
    # audit metadata, not a source-of-truth property field.
    preflight: Optional[dict] = None
    deal_tags: list[str] = field(default_factory=list)
    additional_charges: list[dict] = field(default_factory=list)
    broker_notes: list[dict] = field(default_factory=list)
    broker_id: Optional[int] = None
    group_name: Optional[str] = None
    source_schema: Optional[str] = None

    # Requirement-specific fields retained for the admin extraction audit.
    budget_min: Optional[float] = None
    locality_options: list[str] = field(default_factory=list)
    bhk_options: list[str] = field(default_factory=list)
    tenant_type: Optional[str] = None
    sharing_acceptable: Optional[bool] = None
    food_preference: Optional[str] = None
    car_parking_min: Optional[int] = None
    amenity_requirements: list[str] = field(default_factory=list)
    urgency: Optional[str] = None
    needs_review: bool = False
    write_blocked: bool = False

    # v2 schema — physical / deal attributes (staging from AI extraction)
    carpet_area_sqft: Optional[float] = None
    built_up_area_sqft: Optional[float] = None
    bathroom_count: Optional[int] = None
    car_parking_count: Optional[int] = None
    parking_type: Optional[str] = None          # open, covered, stack
    has_lift: Optional[bool] = None
    has_power_backup: Optional[bool] = None
    power_load_kw: Optional[float] = None
    deposit_amount: Optional[float] = None
    oc_status: Optional[str] = None             # Occupancy Certificate status
    interior_value: Optional[float] = None
    ceiling_height: Optional[str] = None        # commercial/retail, e.g. "14 ft"
    price_basis: Optional[str] = None           # carpet or built_up
    brokerage_type: Optional[str] = None        # no_brokerage, direct_only, no_sub_broker
    configuration_type: Optional[str] = None    # jodi_flats, duplex, null
    configuration_details: Optional[str] = None
    is_combination_unit: Optional[bool] = None
    can_sell_separately: Optional[bool] = None
    lease_term_type: Optional[str] = None       # short_term, long_term

    # v2 schema — unit-level amenities (staging)
    amenities: list[str] = field(default_factory=list)
    amenities_unverified_claim: Optional[str] = None  # vague claims, never structured

    # v2 schema — building-shared amenities (staging, routed to buildings.amenities)
    building_amenities: list[str] = field(default_factory=list)

    # v2 schema — rental / tenancy policy (staging)
    pet_policy: Optional[str] = None
    tenant_type_preference: Optional[str] = None
    sharing_allowed: Optional[str] = None
    company_lease_criteria: Optional[dict] = None
    # IMPORTANT: tenant_nationality_preference is INTERNAL/BROKER-FACING ONLY.
    # Must NEVER appear in any public-facing API response, search filter,
    # or badge on propai.live / consumer surfaces.
    tenant_nationality_preference: Optional[str] = None
    # Validation flags — set by listing_validation.py during extraction.
    validation_flags: list[str] = field(default_factory=list)


@dataclass
class Listing:
    id: int = 0
    fingerprint: str = ""
    intent: Optional[str] = None
    asset_type: Optional[str] = None
    property_type: Optional[str] = None
    transaction_type: Optional[str] = None
    commercial_use_type: Optional[str] = None
    fitout_status: Optional[str] = None
    occupancy_type: Optional[str] = None
    bhk: Optional[str] = None
    price: Optional[float] = None
    price_unit: Optional[str] = None
    price_model: Optional[str] = None
    price_per_sqft: Optional[float] = None
    area_sqft: Optional[float] = None
    furnishing: Optional[str] = None
    location_label: Optional[str] = None
    building_name: Optional[str] = None
    landmark_name: Optional[str] = None
    micro_market: Optional[str] = None
    canonical_micro_market_slug: Optional[str] = None
    broker_name: Optional[str] = None
    broker_phone: Optional[str] = None
    first_seen: str = ""
    last_seen: str = ""
    observation_count: int = 0
    group_count: int = 0
    latest_raw_message_id: Optional[int] = None
    representative_raw_message_id: Optional[int] = None
    representative_listing_index: Optional[int] = None
    tenant_id: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""
    deal_tags: list[str] = field(default_factory=list)
    additional_charges: list[dict] = field(default_factory=list)
    broker_notes: list[dict] = field(default_factory=list)
    needs_review: bool = False
    validation_flags: list[str] = field(default_factory=list)

    # v2 schema — physical / deal attributes
    carpet_area_sqft: Optional[float] = None
    built_up_area_sqft: Optional[float] = None
    bathroom_count: Optional[int] = None
    car_parking_count: Optional[int] = None
    parking_type: Optional[str] = None
    deposit_amount: Optional[float] = None
    possession_date: Optional[str] = None
    possession_status: Optional[str] = None
    oc_status: Optional[str] = None
    interior_value: Optional[float] = None
    ceiling_height: Optional[str] = None
    price_basis: Optional[str] = None
    brokerage_type: Optional[str] = None
    configuration_type: Optional[str] = None
    lease_term_type: Optional[str] = None

    # v2 schema — unit-level amenities
    amenities: list[str] = field(default_factory=list)
    amenities_unverified_claim: Optional[str] = None

    # v2 schema — rental / tenancy policy
    pet_policy: Optional[str] = None
    tenant_type_preference: Optional[str] = None
    sharing_allowed: Optional[str] = None
    company_lease_criteria: Optional[dict] = None
    # IMPORTANT: tenant_nationality_preference is INTERNAL/BROKER-FACING ONLY.
    # Must NEVER appear in any public-facing API response, search filter,
    # or badge on propai.live / consumer surfaces.
    tenant_nationality_preference: Optional[str] = None

    # Validation flags — set by listing_validation.py during extraction.
    # Empty list = no issues.  Each entry is a short code like "price_above_range_APARTMENT_rent".
    validation_flags: list = field(default_factory=list)


@dataclass
class ResolverDecision:
    id: int = 0
    parsed_id: int = 0
    building_id: Optional[int] = None
    building_name: Optional[str] = None
    landmark_id: Optional[str] = None
    landmark_name: Optional[str] = None
    street_id: Optional[str] = None
    street_name: Optional[str] = None
    project_id: Optional[int] = None
    project_name: Optional[str] = None
    developer_name: Optional[str] = None
    parser_confidence: float = 0.0
    resolver_confidence: float = 0.0
    final_confidence: float = 0.0
    method: str = "unresolved"
    method_detail: Optional[str] = None
    candidates: str = "[]"
    failure_category: Optional[str] = None
    error: Optional[str] = None
    event_id: Optional[str] = None
    created_at: str = ""


@dataclass
class Evaluation:
    id: int = 0
    raw_message_id: int = 0
    expected_intent: Optional[str] = None
    expected_principal: Optional[str] = None
    expected_bhk: Optional[str] = None
    expected_price: Optional[float] = None
    expected_price_unit: Optional[str] = None
    expected_area_sqft: Optional[float] = None
    expected_furnishing: Optional[str] = None
    expected_building: Optional[str] = None
    expected_landmark: Optional[str] = None
    expected_street: Optional[str] = None
    expected_area: Optional[str] = None
    expected_micro_market: Optional[str] = None
    expected_developer: Optional[str] = None
    expected_broker: Optional[str] = None
    extracted_intent: Optional[str] = None
    extracted_principal: Optional[str] = None
    extracted_bhk: Optional[str] = None
    extracted_price: Optional[float] = None
    extracted_price_unit: Optional[str] = None
    extracted_area_sqft: Optional[float] = None
    extracted_furnishing: Optional[str] = None
    extracted_building: Optional[str] = None
    extracted_landmark: Optional[str] = None
    extracted_street: Optional[str] = None
    extracted_area: Optional[str] = None
    extracted_micro_market: Optional[str] = None
    extracted_developer: Optional[str] = None
    extracted_broker: Optional[str] = None
    accuracy_overall: Optional[float] = None
    correction_notes: Optional[str] = None
    evaluated_at: Optional[str] = None
    event_id: Optional[str] = None
    created_at: str = ""


@dataclass
class SyncJob:
    id: int = 0
    source: str = ""
    instance: str = ""
    group_id: str = ""
    group_name: str = ""
    participants: int = 0
    meta: str = "{}"
    status: str = "pending"
    records_found: int = 0
    records_processed: int = 0
    records_failed: int = 0
    last_cursor: Optional[str] = None
    error: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class AISuggestion:
    id: int = 0
    agent: str = ""
    suggestion_type: str = ""
    title: str = ""
    description: str = ""
    source_data: str = "{}"
    proposal_data: str = "{}"
    confidence: float = 0.0
    status: str = "pending"
    rejection_reason: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class AIUsageLog:
    id: int = 0
    agent: str = ""
    model: str = "gpt-4o-mini"
    tokens_input: int = 0
    tokens_output: int = 0
    cost_usd: float = 0.0
    source: str = "enrichment"
    source_id: Optional[int] = None
    created_at: str = ""


@dataclass
class LocationAlias:
    id: int = 0
    alias: str = ""
    canonical: str = ""
    confidence: float = 0.0
    source: str = "ai"
    created_at: str = ""


@dataclass
class BuildingAlias:
    id: int = 0
    alias: str = ""
    canonical: str = ""
    confidence: float = 0.0
    source: str = "ai"
    created_at: str = ""


@dataclass
class EnrichmentJob:
    id: int = 0
    parsed_id: int = 0
    raw_message_id: int = 0
    status: str = "pending"
    scheduled_after: str = ""
    attempts: int = 0
    last_error: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    created_at: str = ""


@dataclass
class SyncCheckpoint:
    id: int = 0
    instance_name: str = ""
    group_jid: str = ""
    group_name: str = ""
    group_owner: str = ""
    participants: int = 0
    last_message_id: Optional[str] = None
    last_message_ts: Optional[str] = None
    first_message_ts: Optional[str] = None
    last_synced_ts: Optional[str] = None
    total_available: int = 0
    synced_count: int = 0
    status: str = "pending"
    error: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class LLMProvider:
    id: int = 0
    tenant_id: Optional[str] = None
    provider_name: str = ""
    provider_type: str = "openai"
    api_key: str = ""
    base_url: str = ""
    model_name: str = ""
    is_active: int = 0
    created_at: str = ""
    updated_at: str = ""


@dataclass
class WorkspaceAISettings:
    id: int = 0
    tenant_id: Optional[str] = None
    monthly_budget_usd: Optional[float] = None
    max_rpm: int = 60
    max_concurrent_calls: int = 8
    max_browser_sessions: int = 1
    max_tool_rounds: int = 8
    browser_enabled: bool = False
    browser_provider: str = "agent-browser"
    allowed_routes: list[str] = field(default_factory=list)
    allowed_actions: list[str] = field(default_factory=list)
    notes: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class AgentBrowserSession:
    id: str = ""
    tenant_id: Optional[str] = None
    session_id: Optional[str] = None
    user_id: Optional[str] = None
    browser_provider: str = "agent-browser"
    task_label: str = ""
    start_url: str = ""
    current_url: str = ""
    status: str = "open"
    context: dict = field(default_factory=dict)
    last_error: str = ""
    started_at: str = ""
    updated_at: str = ""
    closed_at: Optional[str] = None


@dataclass
class AgentBrowserStep:
    id: int = 0
    tenant_id: Optional[str] = None
    browser_session_id: str = ""
    step_index: int = 0
    action: str = ""
    target: str = ""
    url: str = ""
    status: str = "ok"
    metadata: dict = field(default_factory=dict)
    screenshot_url: str = ""
    created_at: str = ""


@dataclass
class AgentAuditLog:
    id: int = 0
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    browser_session_id: Optional[str] = None
    event_type: str = ""
    entity_type: str = ""
    entity_id: str = ""
    status: str = "logged"
    metadata: dict = field(default_factory=dict)
    created_at: str = ""


@dataclass
class ProviderOutageEvent:
    """A single probe result for an LLM provider.

    Populated by the 60s background loop in app.py:_provider_probe_loop.
    Rendered in /admin/providers.
    """
    id: int = 0
    ts: str = ""
    provider_id: int = 0
    provider_name: str = ""
    provider_type: str = ""
    model_name: str = ""
    status: str = ""           # ok | slow | timeout | http | error
    latency_ms: int = 0
    http_status: int = 0
    error_kind: str = ""
    error_msg: str = ""


def dict_to_dataclass(cls, d):
    """Convert a dict or row object to a dataclass, skipping unknown fields."""
    if hasattr(d, 'keys'):
        d = dict(d)
    field_names = {f.name for f in cls.__dataclass_fields__.values()}
    filtered = {k: v for k, v in d.items() if k in field_names}
    return cls(**filtered)


# ── Abstract storage interface ────────────────────────────────────


class Storage(ABC):
    """Every database operation goes through this interface."""

    @abstractmethod
    def init_schema(self): ...

    # ── Raw messages ───────────────────────────────────────────

    @abstractmethod
    def get_raw_by_uid(self, message_uid: str, tenant_id: str | None = None) -> Optional[RawMessage]: ...

    @abstractmethod
    def save_raw_message(self, msg: RawMessage) -> int: ...

    @abstractmethod
    def get_raw_message(self, id: int, tenant_id: str | None = None) -> Optional[RawMessage]: ...

    @abstractmethod
    def get_raw_messages(self, limit: int = 50, offset: int = 0,
                         source: str = "", group_name: str = "",
                         sender: str = "", sender_phone: str = "",
                         sender_jid: str = "") -> list[RawMessage]: ...

    @abstractmethod
    def get_inbox_threads(self, limit: int = 500, offset: int = 0, tenant_id: str | None = None) -> list[dict]: ...

    @abstractmethod
    def get_chats(self, limit: int = 500, offset: int = 0, tenant_id: str | None = None) -> list[dict]: ...

    @abstractmethod
    def prune_whatsapp_conversations(self, tenant_id: str, broker_id: str,
                                     keep_jids: set[str],
                                     conversation_types: set[str] | None = None) -> int: ...

    @abstractmethod
    def get_chat_messages(self, chat_id: str, limit: int = 200, offset: int = 0, tenant_id: str | None = None) -> list[RawMessage]: ...

    @abstractmethod
    def get_ai_chat_messages(self, session_id: str, limit: int = 200, tenant_id: str | None = None) -> list[dict]: ...

    @abstractmethod
    def get_all_raw_for_replay(self, tenant_id: str | None = None) -> list[RawMessage]: ...

    @abstractmethod
    def get_unprocessed_raw_messages(self, limit: int = 100) -> list[RawMessage]: ...

    @abstractmethod
    def get_unprocessed_raw_messages_since(self, cutoff: str, limit: int = 100) -> list[RawMessage]: ...

    @abstractmethod
    def get_unprocessed_raw_messages_before(self, cutoff: str, limit: int = 100) -> list[RawMessage]: ...

    @abstractmethod
    def mark_raw_processed(self, raw_id: int): ...

    @abstractmethod
    def count_unprocessed_raw(self) -> int: ...

    # ── Parsed observations ────────────────────────────────────

    @abstractmethod
    def save_parsed(self, obs: ParsedObservation) -> int: ...

    def save_typed_observation(self, obs: ParsedObservation) -> int:
        """Persist an observation through the typed-table adapter.

        Concrete storage implementations may override this method.  The
        fallback keeps older test doubles/source adapters compatible while
        callers migrate away from the legacy method name.
        """
        return self.save_parsed(obs)

    @abstractmethod
    def get_parsed_by_raw(self, raw_id: int) -> Optional[ParsedObservation]: ...

    @abstractmethod
    def get_parsed(self, limit: int = 50, offset: int = 0, intent: str = "", classified_only: bool = False, asset_type: str = "") -> list[dict]: ...

    @abstractmethod
    def get_listings(self, limit: int = 50, offset: int = 0) -> list[dict]: ...

    @abstractmethod
    def rebuild_listings(self): ...

    # ── Resolver decisions ─────────────────────────────────────

    @abstractmethod
    def save_resolver_decision(self, dec: ResolverDecision) -> int: ...

    @abstractmethod
    def get_resolver_by_parsed(self, parsed_id: int) -> Optional[ResolverDecision]: ...

    @abstractmethod
    def get_resolver_decisions(self, limit: int = 50, offset: int = 0,
                               method: str = "") -> list[dict]: ...

    @abstractmethod
    def get_failed(self, limit: int = 50, offset: int = 0) -> list[dict]: ...

    # ── Evaluations ────────────────────────────────────────────

    @abstractmethod
    def save_evaluation(self, ev: Evaluation) -> int: ...

    @abstractmethod
    def get_evaluation_by_raw(self, raw_id: int) -> Optional[Evaluation]: ...

    @abstractmethod
    def get_evaluations(self, limit: int = 50, offset: int = 0) -> list[dict]: ...

    # ── Sync jobs ──────────────────────────────────────────────

    @abstractmethod
    def create_sync_job(self, job: SyncJob) -> int: ...

    @abstractmethod
    def update_sync_job(self, job_id: int, **updates): ...

    @abstractmethod
    def get_sync_job(self, job_id: int) -> Optional[SyncJob]: ...

    @abstractmethod
    def upsert_sync_job(self, source: str, instance: str = "",
                        group_id: str = "", group_name: str = "",
                        participants: int = 0,
                        status: str = "pending") -> int: ...

    @abstractmethod
    def prune_sync_jobs(self, source: str, instance: str,
                        keep_jids: set) -> int: ...

    @abstractmethod
    def get_sync_jobs(self, limit: int = 200, offset: int = 0,
                      source: str = "", status: str = "") -> list[SyncJob]: ...

    @abstractmethod
    def upsert_group_members(self, tenant_id: str, group_id: str,
                             participants: list[dict]) -> int: ...

    @abstractmethod
    def prune_group_members(self, tenant_id: str, group_id: str,
                            keep_member_jids: set) -> int: ...

    # ── Sync checkpoints ───────────────────────────────────────

    @abstractmethod
    def get_checkpoints(self, instance_name: str) -> list[SyncCheckpoint]: ...

    @abstractmethod
    def save_checkpoint(self, cp: SyncCheckpoint): ...

    @abstractmethod
    def get_checkpoint(self, instance_name: str,
                       group_jid: str) -> Optional[SyncCheckpoint]: ...

    # ── Stats ──────────────────────────────────────────────────

    @abstractmethod
    def get_stats(self) -> dict: ...

    # ── Inbox Evidence Detail ──────────────────────────────────

    @abstractmethod
    def get_inbox_evidence_detail(self, raw_message_id: int) -> dict: ...

    # ── Source summary ─────────────────────────────────────────

    @abstractmethod
    def source_summary(self) -> dict: ...

    # ── AI layer (read-only) ───────────────────────────────────

    @abstractmethod
    def get_all_parsed_with_embeddings(self) -> list[dict]: ...

    @abstractmethod
    def knn_search(self, query_embedding: bytes, k: int = 10) -> list[dict]: ...

    @abstractmethod
    def get_observations_by_broker(self, broker_name: str) -> list[dict]: ...

    @abstractmethod
    def get_observations_by_building(self, building_name: str) -> list[dict]: ...

    @abstractmethod
    def get_top_brokers_today(self, today_prefix: str, limit: int = 10) -> list[dict]: ...

    # ── Dashboard ──────────────────────────────────────────────

    @abstractmethod
    def dashboard_activity(self, today_prefix: str) -> dict: ...

    @abstractmethod
    def dashboard_feed(self, limit: int = 20) -> list[dict]: ...

    @abstractmethod
    def dashboard_heatmap(self) -> list[dict]: ...

    @abstractmethod
    def dashboard_listings(self, limit: int = 20) -> list[dict]: ...

    @abstractmethod
    def dashboard_requirements(self, limit: int = 20) -> list[dict]: ...

    @abstractmethod
    def dashboard_signals(self) -> list[dict]: ...

    @abstractmethod
    def dashboard_message_types_today(self, today_prefix: str) -> list[dict]: ...

    @abstractmethod
    def dashboard_obs_types_today(self, today_prefix: str) -> list[dict]: ...

    @abstractmethod
    def dashboard_growth(self, today_prefix: str) -> dict: ...

    # ── Enrichment jobs ────────────────────────────────────────

    @abstractmethod
    def create_enrichment_job(self, parsed_id: int, raw_message_id: int,
                              scheduled_after: str) -> int: ...

    @abstractmethod
    def get_pending_enrichment_jobs(self, limit: int = 50) -> list[dict]: ...

    @abstractmethod
    def claim_enrichment_job(self, job_id: int) -> bool: ...

    @abstractmethod
    def complete_enrichment_job(self, job_id: int, error: str = ""): ...

    @abstractmethod
    def get_enrichment_job_by_parsed(self, parsed_id: int) -> Optional[dict]: ...

    # ── Knowledge graph aliases ─────────────────────────────────

    @abstractmethod
    def create_location_alias(self, alias: str, canonical: str,
                              confidence: float = 0.0, source: str = "ai") -> bool: ...

    @abstractmethod
    def create_building_alias(self, alias: str, canonical: str,
                              confidence: float = 0.0, source: str = "ai") -> bool: ...

    @abstractmethod
    def resolve_location(self, text: str) -> Optional[str]: ...

    @abstractmethod
    def resolve_building(self, text: str) -> Optional[str]: ...

    # ── Price stats ────────────────────────────────────────────

    @abstractmethod
    def recompute_price_stats(self): ...

    @abstractmethod
    def get_price_stats(self, micro_market: str, bhk: str,
                        intent: str = "listing") -> Optional[dict]: ...

    # ── Suggestion lifecycle ───────────────────────────────────

    @abstractmethod
    def create_suggestion(self, sug: AISuggestion) -> int: ...

    @abstractmethod
    def apply_suggestion(self, sug_id: int) -> bool: ...

    @abstractmethod
    def update_suggestion_status(self, sug_id: int, status: str, rejection_reason: str = ""): ...

    @abstractmethod
    def batch_update_suggestions(self, ids: list[int], status: str, rejection_reason: str = ""): ...

    @abstractmethod
    def get_ai_memory_stats(self) -> dict: ...

    @abstractmethod
    def get_ai_usage_stats(self, days: int = 1, tenant_id: str | None = None) -> dict: ...

    # ── LLM Providers ──────────────────────────────────────────

    @abstractmethod
    def get_llm_providers(self) -> list[LLMProvider]: ...

    @abstractmethod
    def get_active_llm_provider(self) -> Optional[LLMProvider]: ...

    @abstractmethod
    def save_llm_provider(self, provider: LLMProvider) -> int: ...

    @abstractmethod
    def delete_llm_provider(self, provider_id: int) -> bool: ...

    @abstractmethod
    def get_workspace_ai_settings(self, tenant_id: str | None = None) -> Optional[WorkspaceAISettings]: ...

    @abstractmethod
    def save_workspace_ai_settings(self, settings: WorkspaceAISettings, tenant_id: str | None = None) -> int: ...

    @abstractmethod
    def create_agent_browser_session(self, session: AgentBrowserSession, tenant_id: str | None = None) -> dict | None: ...

    @abstractmethod
    def list_agent_browser_sessions(self, tenant_id: str | None = None, session_id: str | None = None, user_id: str | None = None, limit: int = 50) -> list[dict]: ...

    @abstractmethod
    def update_agent_browser_session(self, browser_session_id: str, values: dict, tenant_id: str | None = None) -> dict | None: ...

    @abstractmethod
    def add_agent_browser_step(self, step: AgentBrowserStep, tenant_id: str | None = None) -> int: ...

    @abstractmethod
    def log_agent_audit_event(self, event: AgentAuditLog, tenant_id: str | None = None) -> int: ...
