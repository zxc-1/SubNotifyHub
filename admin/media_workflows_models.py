"""Published models for the native media management API."""

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, PositiveInt

from domain.media_workflows.models import CommandContext
from services.media_workflows.config import MediaConfig

T = TypeVar("T")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None
    total: int | None = None


EVENT_CURSOR_DESCRIPTION = "Largest event_id committed before this response was read; pass it as after_event_id to /api/media/events."


class LivePage(Page[T], Generic[T]):
    event_cursor: int = Field(ge=0, description=EVENT_CURSOR_DESCRIPTION)


class Revision(Body):
    expected_revision: PositiveInt


class ConfigPatch(Revision):
    patch: dict[str, Any]


class SearchSourceWarning(BaseModel):
    source: str
    code: str


class ConfigView(BaseModel):
    values: MediaConfig
    revision: int
    secret_status: dict[str, bool]
    warnings: list[SearchSourceWarning] = Field(default_factory=list)


class QueuePatch(Revision):
    paused: bool | None = None
    scheduler_paused: bool | None = None


class QueueView(BaseModel):
    queue_paused: bool
    scheduler_paused: bool
    revision: int


class AnalysisRef(Body):
    analysis_id: str = Field(min_length=1)
    revision: PositiveInt


class Resume(Revision):
    reason: str = Field(min_length=1, max_length=1000)
    analysis_ref: AnalysisRef | None = None


class Priority(Revision):
    priority: int = Field(ge=0, le=100)


class NotApplied(Revision):
    reason: str = Field(min_length=1, max_length=1000, description="What the administrator checked, recorded on each operation and on the job")


class ReceiptView(BaseModel):
    job_id: str
    state: str
    attempt_no: int
    revision: int
    created: bool


class FeatureView(BaseModel):
    available: bool
    reason: str | None = None
    actions: list[str] = Field(default_factory=list)


class BindingView(BaseModel):
    binding_id: str
    provider_id: Literal["pan115", "quark", "uc", "cloud189"]
    state: str
    account_hint: str | None = None
    credential_revision: int


class NotificationFeatureView(FeatureView):
    tracked_channels: list[str] = Field(description="Channels whose delivery receipts are tracked")
    unsupported_channels: list[str] = Field(description="Configured channels without delivery receipts; they are reported, never sent")
    supports_images: bool


class StrmModeFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid")
    raw: FeatureView
    organized: FeatureView


class AcquisitionFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pan115_receive: FeatureView
    pan115_offline: FeatureView
    native_receive: FeatureView
    rapid: FeatureView


class CapabilityFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: FeatureView
    directory_scan: FeatureView
    strm: FeatureView
    strm_modes: StrmModeFeatures
    organization: FeatureView
    playback: FeatureView
    subscriptions: FeatureView
    telegram_commands: FeatureView
    acquisition: AcquisitionFeatures
    automations: FeatureView
    maintenance: FeatureView
    life_events: FeatureView
    strm_conversion: FeatureView
    share_playback: FeatureView
    notifications: NotificationFeatureView


class CapabilitiesView(BaseModel):
    enabled: bool
    contract_version: str
    subscription_backend: Literal["mediahelp", "native"]
    backend_instance_id: str | None
    owner_key: str
    features: CapabilityFeatures
    search_sources: dict[str, FeatureView]
    source_providers: list[str]
    target_bindings: list[BindingView]
    limits: dict[str, int]


class QueueHistoryEntry(BaseModel):
    job_id: str
    kind: str
    subject_ref: str
    state: Literal["succeeded", "partial_success", "failed", "cancelled"]
    started_at: str | None
    finished_at: str
    active_duration_ms: int = Field(ge=0)
    wall_duration_ms: int = Field(ge=0)
    error_code: str | None


class WorkerHealth(BaseModel):
    active: int = Field(ge=0, description="Live worker loops: one per execution slot plus one control loop, so capacity + 1 when all run")
    capacity: int = Field(ge=1, description="Jobs that may execute at the same time (worker_concurrency)")
    last_tick_at: str | None


class HealthView(BaseModel):
    subscription_backend: str
    backend_instance_id: str | None
    backend_ready: bool
    backend_reason: str | None
    db: str
    worker: WorkerHealth
    scheduler: dict[str, Any]
    emby_sync: dict[str, Any] = Field(default_factory=dict)
    queue_paused: bool
    scheduler_paused: bool
    queue_revision: int
    oldest_queued_at: str | None
    last_finished_at: str | None
    job_counts: dict[str, int]
    recent_history: list[QueueHistoryEntry]
    stale_lease_count: int
    pending_unknown_count: int
    scheduler_last_tick_at: str | None
    scheduler_idle_seconds: float | None
    outbox: dict[str, int]
    event_cursor: int = Field(ge=0, description=EVENT_CURSOR_DESCRIPTION)


class EventView(BaseModel):
    event_id: int
    event_type: str
    level: Literal["INFO", "WARNING", "ERROR"]
    owner_key: str
    actor_key: str
    origin: str
    request_id: str
    trace_id: str
    backend_instance_id: str
    job_id: str | None
    subscription_id: str | None
    attempt_no: int | None
    step_key: str | None
    operation_key: str | None
    code: str | None
    created_at: str
    payload: dict[str, Any]


class ContextView(BaseModel):
    owner_key: str
    actor_key: str
    origin: str
    request_id: str
    trace_id: str
    backend_instance_id: str
    parent_trace_id: str | None = None
    parent_span_id: str | None = None

    @classmethod
    def from_command(cls, owner_key: str, command: CommandContext):
        from dataclasses import asdict

        return cls(owner_key=owner_key, **asdict(command))


class DeliveryReceipt(BaseModel):
    event_id: str
    revision: int
    state: str


class DeliverySummary(DeliveryReceipt):
    state: Literal["pending", "dispatching", "sent", "partial_success", "unknown", "failed", "skipped"]
    counts: dict[str, int]
    actions: dict[str, bool]


class JobPostprocess(BaseModel):
    emby_refresh: list[DeliverySummary]
    notify: list[DeliverySummary]


class JobEffects(BaseModel):
    verified_files: int = Field(ge=0)
    committed_artifacts: int = Field(ge=0)
    unknown_operations: int = Field(ge=0)


class JobView(BaseModel):
    task_name: str
    task_type: str
    job_id: str
    parent_job_id: str | None
    kind: str
    subject_ref: str
    state: str
    context: ContextView
    revision: int
    attempt_no: int
    priority: int
    created_at: str
    updated_at: str
    available_at: str
    started_at: str | None
    finished_at: str | None
    active_duration_ms: int
    wall_duration_ms: int
    timeout_seconds: int
    cancel_requested_at: str | None = Field(
        description="When cancellation was requested; a job waiting for review keeps it while it waits, and cancels once the review settles"
    )
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    actions: dict[str, bool]
    steps: list[dict[str, Any]] = Field(default_factory=list)
    attempts: list[dict[str, Any]] = Field(default_factory=list)
    effects: JobEffects
    postprocess: JobPostprocess
    progress: dict[str, Any] | None = None
    queue_position: int | None = None
