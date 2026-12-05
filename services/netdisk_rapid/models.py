from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Final, Literal, Protocol

from domain.netdisk_connections.enums import RouteMode


class MaterialMode(str, Enum):
    STRICT_RAPID = "strict_rapid"
    HYBRID_HASH_THEN_RAPID = "hybrid_hash_then_rapid"
    REJECT = "reject"


class TransferMode(str, Enum):
    TARGET_HASH_RAPID = "target_hash_rapid"
    # Read compatibility for tasks persisted before 115 left the Rapid workflow.
    SAME_PROVIDER_RECEIVE = "same_provider_receive"
    METADATA_BRIDGE = "metadata_bridge"
    HYBRID_HASH_THEN_RAPID = "hybrid_hash_then_rapid"
    RAPID_THEN_UPLOAD = "rapid_then_upload"
    TARGET_NATIVE_UPLOAD = "target_native_upload"
    OPENLIST_MOVE = "openlist_move"
    OPENLIST_COPY = "openlist_copy"
    DIRECT_LINK_ONLY = "direct_link_only"
    REJECT = "reject"


class SourceDisposition(str, Enum):
    OWNED_TEMPORARY = "owned_temporary"
    TEMPORARY_READONLY_MOUNT = "temporary_readonly_mount"
    PERSISTENT_PATH = "persistent_path"


class OpenListTransferOperation(str, Enum):
    COPY = "copy"
    MOVE = "move"


class SourceStage(str, Enum):
    NATIVE = "native"
    OPENLIST = "openlist"
    HYBRID = "hybrid"
    NONE = "none"


class TaskStatus(str, Enum):
    PENDING = "pending"
    DETECTING = "detecting"
    PROBING_NATIVE = "probing_native"
    # Read/resume compatibility for historical same-provider tasks.
    RECEIVING = "receiving"
    RESOLVING_OPENLIST = "resolving_openlist"
    PREFLIGHTING = "preflighting"
    HASHING = "hashing"
    RAPIDING = "rapiding"
    UPLOADING = "uploading"
    MOVING = "moving"
    CANCEL_REQUESTED = "cancel_requested"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
    CLEANING = "cleaning"
    CLEANED = "cleaned"


class BatchStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    PARTIAL_SUCCESS = "partial_success"
    FAILED = "failed"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"


class BatchExpansionStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class _UnsetPatchValue:
    __slots__ = ()


UNSET_PATCH_VALUE: Final = _UnsetPatchValue()


@dataclass(frozen=True)
class RapidSubmitReceipt:
    task_id: str
    kind: Literal["task"]
    status: Literal["pending"]
    accepted_at: datetime


@dataclass(frozen=True)
class RapidBatchSubmitReceipt:
    batch_id: str
    kind: Literal["batch"]
    status: Literal["pending"]
    expansion_status: Literal["pending"]
    total_count: int | None
    discovered_count: int
    accepted_at: datetime


@dataclass(frozen=True)
class TargetResultView:
    target_type: Literal["115_normal", "115_open"]
    target_cid: str
    status: str
    task_id: str | None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class RapidTaskView:
    task_id: str
    batch_id: str | None
    parent_task_id: str | None
    source_type: str
    provider: str
    source_identity: str
    source_path: str
    target_type: Literal["115_normal", "115_open"]
    target_cid: str
    status: str
    transfer_mode: str | None
    material_mode: str | None
    source_stage: str | None
    progress_bytes: int
    total_bytes: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    pending_reason: str | None = None
    pending_name: str | None = None


@dataclass(frozen=True)
class RapidBatchView:
    batch_id: str
    status: str
    expansion_status: Literal["pending", "running", "completed", "failed"]
    total_count: int | None
    discovered_count: int
    runnable_count: int
    success_count: int
    failed_count: int
    skipped_count: int
    running_count: int
    cancelled_count: int
    total_bytes: int
    processed_bytes: int
    created_at: datetime
    updated_at: datetime
    target_results: dict[str, TargetResultView] | None = None


@dataclass(frozen=True)
class RapidAttemptView:
    transfer_mode: str
    phase: str | None
    material_mode: str
    source_stage: str
    reason: str | None
    error_code: str | None
    error_message: str | None
    run_no: int
    created_at: datetime


@dataclass(frozen=True)
class ShareInput:
    raw_url: str
    password: str | None = field(default=None, repr=False)
    provider_hint: str | None = None


@dataclass(frozen=True)
class DetectedShare:
    provider: str
    share_id: str
    password: str | None = field(repr=False)
    raw_url: str
    confidence: Literal["high", "medium", "low"]
    root_entry_ref: str | None = None

    @property
    def resource_identity(self) -> str:
        return f"{self.share_id}/folder/{self.root_entry_ref}" if self.root_entry_ref is not None else self.share_id


@dataclass(frozen=True)
class OpenListInput:
    kind: Literal["path", "share"]
    path: str | None
    share_id: str | None
    password: str | None = field(repr=False)
    provider: str | None


@dataclass(frozen=True)
class NativeSourceSubmit:
    source_type: Literal["provider_share_entry", "provider_share_directory"]
    provider_id: str
    source_share_id: str
    source_entry_ref: str
    source_entry_path: str
    password: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class HashBundle:
    sha1: str | None = None
    md5: str | None = None
    slice_md5: str | None = None
    crc32: str | None = None
    gcid: str | None = None
    provider_hash: dict[str, str] = field(default_factory=dict)
    provenance: Literal["native_share", "openlist", "streamed", "bridge", "unknown"] = "unknown"


@dataclass(frozen=True)
class SourceCapability:
    can_list: bool = False
    can_read_range: bool = False
    can_get_download_link: bool = False
    requires_source_session: bool = False
    anonymous_metadata_only: bool = False


@dataclass(frozen=True)
class ProviderMetadataBundle:
    file_id: str | None = None
    pickcode: str | None = None
    gcid: str | None = None
    raw: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SourceObject:
    provider: str
    identity: str
    path: str
    name: str
    size: int
    is_dir: bool
    hashes: HashBundle = field(default_factory=HashBundle)
    capability: SourceCapability = field(default_factory=SourceCapability)
    link_url: str | None = None
    link_headers: dict[str, str] = field(default_factory=dict)
    provider_metadata: ProviderMetadataBundle = field(default_factory=ProviderMetadataBundle)


@dataclass(frozen=True)
class OpenListMovePreview:
    name: str
    size: int


@dataclass(frozen=True)
class RapidShareEntry:
    """分享内某一层的一条目录项（文件或目录），供 TG 选择清单渲染与钻入。"""

    name: str
    size: int
    is_dir: bool
    ref: str  # 文件：file_id/path；目录：cid/path，供钻入下一层


@dataclass(frozen=True)
class RapidShareListing:
    """分享内某一层的完整列表（不递归），total 为本层项数，供分页。"""

    entries: tuple[RapidShareEntry, ...]
    total: int


@dataclass(frozen=True, slots=True)
class RapidSharePage:
    entries: tuple[RapidShareEntry, ...]
    next_cursor: str | None
    total: int | None = None


class RangeReader(Protocol):
    async def read_range(self, offset: int, length: int) -> bytes:
        """Read the requested range or raise NetdiskRapidError."""


@dataclass(frozen=True)
class RapidMaterial:
    mode: MaterialMode
    source_stage: SourceStage
    name: str
    size: int
    full_sha1: str | None
    preid: str | None
    range_reader_available: bool
    reason: str


@dataclass(frozen=True)
class RapidUploadRequest:
    file_name: str
    file_size: int
    full_sha1: str
    preid: str
    target_cid: str
    source_identity: str


@dataclass(frozen=True)
class RapidUploadResult:
    success: bool
    target_file_id: str | None
    status_code: int | None
    reuse: bool
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class TransferAttemptRecord:
    transfer_mode: TransferMode
    error_code: str | None = None
    error_message: str | None = None
    material_mode: MaterialMode = MaterialMode.REJECT
    source_stage: SourceStage = SourceStage.NONE
    reason: str | None = None
    phase: str | None = None
    run_no: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class TransferTaskRecord:
    task_id: str
    source_type: Literal["share_url", "openlist_path", "openlist_share", "dynamic_share", "provider_share_entry"]
    provider: str
    source_identity: str
    source_path: str
    target_type: Literal["115_normal", "115_open"]
    target_cid: str
    transfer_mode: TransferMode
    material_mode: MaterialMode
    source_stage: SourceStage
    status: TaskStatus
    created_at: datetime
    updated_at: datetime
    error_code: str | None = None
    error_message: str | None = None
    batch_id: str | None = None
    parent_task_id: str | None = None
    progress_bytes: int = 0
    total_bytes: int = 0
    run_no: int = 1
    source_share_id: str | None = None
    source_password: str | None = field(default=None, repr=False)
    source_password_required: bool = False
    # 历史版本可能留下 awaiting_confirmation；新流程不再产生该状态。
    pending_reason: str | None = None
    pending_name: str | None = None
    owned_temp_resource_id: str | None = None
    source_disposition: SourceDisposition | None = None
    source_temp_resource_id: str | None = None
    source_temp_resource_version: int | None = None
    openlist_transfer_operation: OpenListTransferOperation | None = None
    openlist_transfer_task_id: str | None = None
    openlist_transfer_source_path: str | None = None
    openlist_transfer_target_path: str | None = None
    openlist_transfer_retry_requested: bool = False
    source_account_id: str | None = None
    target_account_id: str | None = None
    route_mode: RouteMode | str | None = None
    route_revision: int | None = None
    source_credential_revision: int | None = None
    target_credential_revision: int | None = None
    source_entry_ref: str | None = None
    source_entry_path: str | None = None
    source_secret_ref: str | None = None
    upload_checkpoint_json: str | None = None
    spool_path: str | None = None
    spool_sha1: str | None = None
    allow_ordinary_upload: bool | None = None
    target_credential_fingerprint: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.source_type not in {
            "share_url",
            "openlist_path",
            "openlist_share",
            "dynamic_share",
            "provider_share_entry",
        }:
            raise ValueError("unsupported task source_type")
        _validate_snapshot_fields(self)
        if self.allow_ordinary_upload is not None and type(self.allow_ordinary_upload) is not bool:
            raise ValueError("invalid task upload policy")


@dataclass(frozen=True)
class TransferTaskPatch:
    status: TaskStatus | None = None
    provider: str | None = None
    transfer_mode: TransferMode | None = None
    material_mode: MaterialMode | None = None
    source_stage: SourceStage | None = None
    progress_bytes: int | None = None
    total_bytes: int | None = None
    error_code: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    error_message: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    increment_run_no: bool = False
    updated_at: datetime | None = None
    pending_reason: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    pending_name: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    owned_temp_resource_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_disposition: SourceDisposition | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_temp_resource_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_temp_resource_version: int | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_transfer_operation: OpenListTransferOperation | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_transfer_task_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_transfer_source_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_transfer_target_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_transfer_retry_requested: bool | None = None
    source_password: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_password_required: bool | None = None
    source_secret_ref: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_share_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_entry_ref: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_entry_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_account_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    target_account_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    route_mode: RouteMode | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    route_revision: int | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    source_credential_revision: int | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    target_credential_revision: int | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    upload_checkpoint_json: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    spool_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    spool_sha1: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    allow_ordinary_upload: bool | None | _UnsetPatchValue = UNSET_PATCH_VALUE


@dataclass(frozen=True)
class BatchTaskRecord:
    batch_id: str
    status: BatchStatus
    expansion_status: BatchExpansionStatus
    target_type: Literal["115_normal", "115_open"]
    target_cid: str
    source_path: str
    created_at: datetime
    updated_at: datetime
    provider: str = "openlist"
    source_disposition: SourceDisposition | None = None
    source_temp_resource_id: str | None = None
    source_temp_resource_version: int | None = None
    total_count: int | None = None
    discovered_count: int = 0
    runnable_count: int = 0
    success_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0
    running_count: int = 0
    cancelled_count: int = 0
    total_bytes: int = 0
    processed_bytes: int = 0
    run_no: int = 1
    cursor: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    recursive: bool = False
    concurrency: int = 2
    source_type: Literal["openlist_directory", "provider_share_directory"] = "openlist_directory"
    source_account_id: str | None = None
    target_account_id: str | None = None
    route_mode: RouteMode | str | None = None
    route_revision: int | None = None
    source_credential_revision: int | None = None
    target_credential_revision: int | None = None
    source_share_id: str | None = None
    source_entry_ref: str | None = None
    source_entry_path: str | None = None
    source_secret_ref: str | None = None

    def __post_init__(self) -> None:
        if self.source_type not in {"openlist_directory", "provider_share_directory"}:
            raise ValueError("unsupported batch source_type")
        _validate_snapshot_fields(self)


@dataclass(frozen=True)
class BatchTaskPatch:
    status: BatchStatus | None = None
    expansion_status: BatchExpansionStatus | None = None
    total_count: int | None = None
    discovered_count: int | None = None
    runnable_count: int | None = None
    success_count: int | None = None
    failed_count: int | None = None
    skipped_count: int | None = None
    running_count: int | None = None
    cancelled_count: int | None = None
    total_bytes: int | None = None
    processed_bytes: int | None = None
    cursor: str | None = None
    source_secret_ref: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    error_code: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    error_message: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    increment_run_no: bool = False
    updated_at: datetime | None = None


@dataclass(frozen=True)
class BatchItemRecord:
    batch_id: str
    source_identity: str
    target_type: Literal["115_normal", "115_open"]
    target_cid: str
    source_path: str
    status: TaskStatus
    created_at: datetime
    updated_at: datetime
    task_id: str | None = None
    size: int = 0
    error_code: str | None = None
    error_message: str | None = None
    source_entry_ref: str | None = None
    source_entry_path: str | None = None


@dataclass(frozen=True)
class BatchItemPatch:
    status: TaskStatus | None = None
    task_id: str | None = None
    size: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class MaterialCacheKey:
    source_identity: str
    size: int
    marker: str


@dataclass(frozen=True)
class MaterialCacheRecord:
    key: MaterialCacheKey
    full_sha1: str
    preid: str
    source_stage: SourceStage
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class ProofCacheKey:
    full_sha1: str
    size: int
    sign_check: str


@dataclass(frozen=True)
class LinkCacheRecord:
    source_identity: str
    url: str
    headers: dict[str, str]
    expires_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    url_hash: str | None = None
    headers_hash: str | None = None
    host: str | None = None


@dataclass(frozen=True)
class TemporaryResourceRecord:
    resource_id: str
    resource_type: Literal["openlist_storage", "provider_saved_share", "target_temp_file", "bridge_file"]
    provider: str
    mount_path: str | None
    file_id: str | None
    source_identity: str
    expires_at: datetime
    cleanup_status: Literal["creating", "pending", "cleaning", "done", "failed", "skipped"]
    cleanup_attempt_count: int = 0
    last_error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    initialization_pending: bool = False
    cleanup_claim_expires_at: datetime | None = None
    cleanup_claim_token: str | None = field(default=None, repr=False)
    creation_claim_expires_at: datetime | None = None
    creation_claim_token: str | None = field(default=None, repr=False)
    lifecycle_version: int = 0
    account_id: str | None = None
    credential_revision: int | None = None
    provider_state: dict[str, object] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class TemporaryResourcePatch:
    mount_path: str | None = None
    file_id: str | None = None
    expires_at: datetime | None = None
    cleanup_status: Literal["creating", "pending", "cleaning", "done", "failed", "skipped"] | None = None
    cleanup_attempt_count: int | None = None
    last_error: str | None = None
    updated_at: datetime | None = None
    initialization_pending: bool | None = None
    cleanup_claim_expires_at: datetime | None = None
    cleanup_claim_token: str | None = None
    creation_claim_expires_at: datetime | None = None
    creation_claim_token: str | None = None
    lifecycle_version: int | None = None


@dataclass(frozen=True)
class TempResourceOwnerRecord:
    resource_id: str
    owner_id: str
    lease_expires_at: datetime
    lifecycle_version: int = 0
    active: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def _validate_snapshot_fields(record: TransferTaskRecord | BatchTaskRecord) -> None:
    if record.route_mode is not None:
        try:
            route_mode = record.route_mode if isinstance(record.route_mode, RouteMode) else RouteMode(str(record.route_mode))
        except ValueError as exc:
            raise ValueError("unsupported route_mode") from exc
        object.__setattr__(record, "route_mode", route_mode)
    for field_name in ("route_revision", "source_credential_revision", "target_credential_revision"):
        value = getattr(record, field_name)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
            raise ValueError(f"{field_name} must be positive")
