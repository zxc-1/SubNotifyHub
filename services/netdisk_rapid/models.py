from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Literal, Protocol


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
    SUCCESS = "success"
    FAILED = "failed"
    CLEANING = "cleaning"
    CLEANED = "cleaned"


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
