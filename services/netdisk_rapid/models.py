from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Final, Literal, Protocol


class MaterialMode(str, Enum):
    STRICT_RAPID = "strict_rapid"
    HYBRID_HASH_THEN_RAPID = "hybrid_hash_then_rapid"
    REJECT = "reject"


class TransferMode(str, Enum):
    TARGET_HASH_RAPID = "target_hash_rapid"
    SAME_PROVIDER_RECEIVE = "same_provider_receive"
    METADATA_BRIDGE = "metadata_bridge"
    HYBRID_HASH_THEN_RAPID = "hybrid_hash_then_rapid"
    RAPID_THEN_UPLOAD = "rapid_then_upload"
    OPENLIST_MOVE = "openlist_move"
    DIRECT_LINK_ONLY = "direct_link_only"
    REJECT = "reject"


class SourceStage(str, Enum):
    NATIVE = "native"
    OPENLIST = "openlist"
    HYBRID = "hybrid"
    NONE = "none"


class TaskStatus(str, Enum):
    PENDING = "pending"
    DETECTING = "detecting"
    PROBING_NATIVE = "probing_native"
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
    password: str | None = None
    provider_hint: str | None = None


@dataclass(frozen=True)
class DetectedShare:
    provider: str
    share_id: str
    password: str | None
    raw_url: str
    confidence: Literal["high", "medium", "low"]


@dataclass(frozen=True)
class OpenListInput:
    kind: Literal["path", "share"]
    path: str | None
    share_id: str | None
    password: str | None
    provider: str | None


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
    can_direct_receive: bool = False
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
class SameProviderReceiveCandidate:
    provider: str
    share_code: str
    receive_code: str | None
    snap_id: str | None
    cid: str | None
    file_id: str
    name: str
    size: int


@dataclass(frozen=True)
class NativeProbeResult:
    material: RapidMaterial | None = None
    source_object: SourceObject | None = None
    range_reader: RangeReader | None = None
    receive_candidate: SameProviderReceiveCandidate | None = None
    metadata_hashes: HashBundle | None = None
    error_code: str | None = None
    error_message: str | None = None

    @property
    def has_strict_material(self) -> bool:
        return self.material is not None and self.material.mode is MaterialMode.STRICT_RAPID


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
class SameProviderReceiveResult:
    success: bool
    target_file_id: str | None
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
    source_type: Literal["share_url", "openlist_path", "openlist_share", "dynamic_share"]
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
    allow_hybrid_hash: bool = False
    hybrid_max_bytes: int = 0
    allow_upload_fallback: bool = False
    upload_fallback_max_bytes: int = 0
    # 单文件确认软阈值（确认点 A）：随任务持久化，供恢复/重跑时判定闸门。0 = 关闭。
    single_confirm_max_bytes: int = 0
    # 待确认闸门（awaiting_confirmation）：为空表示无待确认。
    # pending_reason ∈ {"oversize"(确认点A), "upload_fallback"(确认点B), "openlist_move"}。
    pending_reason: str | None = None
    pending_name: str | None = None
    # 确认放行标记：确认点 A 恢复后跳过大小闸门。随记录持久化——已确认的大文件
    # 在重启/恢复时不再重复弹确认（这是期望行为，非静默放行）。
    skip_confirm_gate: bool = False
    # 确认点 B（上传兜底确认）：upload_fallback_confirm 随任务持久化，为 True 时真实上传前先弹确认；
    # upload_fallback_confirmed 是确认后的放行标记，确认恢复重跑时置 True 放行真实上传。
    upload_fallback_confirm: bool = False
    upload_fallback_confirmed: bool = False
    owned_temp_resource_id: str | None = None
    openlist_move_confirmed: bool = False
    openlist_move_task_id: str | None = None
    openlist_move_source_path: str | None = None
    openlist_move_target_path: str | None = None
    openlist_move_retry_requested: bool = False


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
    skip_confirm_gate: bool | None = None
    allow_upload_fallback: bool | None = None
    upload_fallback_confirmed: bool | None = None
    owned_temp_resource_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_move_confirmed: bool | None = None
    openlist_move_task_id: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_move_source_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_move_target_path: str | None | _UnsetPatchValue = UNSET_PATCH_VALUE
    openlist_move_retry_requested: bool | None = None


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
    allow_hybrid_hash: bool = False
    hybrid_max_bytes: int = 0
    allow_upload_fallback: bool = False
    upload_fallback_max_bytes: int = 0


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
    cleanup_status: Literal["pending", "done", "failed", "skipped"]
    cleanup_attempt_count: int = 0
    last_error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class TemporaryResourcePatch:
    mount_path: str | None = None
    file_id: str | None = None
    expires_at: datetime | None = None
    cleanup_status: Literal["pending", "done", "failed", "skipped"] | None = None
    cleanup_attempt_count: int | None = None
    last_error: str | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class TempResourceOwnerRecord:
    resource_id: str
    owner_id: str
    lease_expires_at: datetime
    active: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
