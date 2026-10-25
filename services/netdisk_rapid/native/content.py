from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import HashBundle


class ContentHandle(Protocol):
    size: int
    supports_range: bool

    async def read_range(self, offset: int, length: int) -> bytes: ...

    def iter_bytes(self, offset: int = 0) -> AsyncIterator[bytes]: ...


@dataclass(frozen=True, slots=True)
class NativeTempResource:
    resource_id: str
    kind: str
    lifecycle_version: int | None = None
    owner_id: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        resource_id = str(self.resource_id or "").strip()
        kind = str(self.kind or "").strip()
        version = self.lifecycle_version
        if not resource_id or not kind:
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource is invalid")
        if version is not None and (not isinstance(version, int) or isinstance(version, bool) or version < 1):
            raise NetdiskRapidError("NATIVE_TEMP_RESOURCE_INVALID", "native temporary resource version is invalid")
        owner_id = str(self.owner_id or "").strip() or None
        object.__setattr__(self, "resource_id", resource_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "owner_id", owner_id)


@dataclass(frozen=True, slots=True)
class ResolvedNativeSource:
    provider_id: str
    identity: str
    name: str
    size: int
    hashes: HashBundle
    content: ContentHandle | None = field(repr=False)
    temp_resource: NativeTempResource | None = None
    refresh_hint: Any | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        provider_id = str(self.provider_id or "").strip()
        identity = str(self.identity or "").strip()
        if not provider_id or not identity:
            raise NetdiskRapidError("NATIVE_SOURCE_METADATA_INVALID", "native source identity is incomplete")
        if not isinstance(self.size, int) or isinstance(self.size, bool) or self.size < 0:
            raise NetdiskRapidError("NATIVE_SOURCE_METADATA_INVALID", "native source size is invalid")
        object.__setattr__(self, "provider_id", provider_id)
        object.__setattr__(self, "identity", identity)
        object.__setattr__(self, "name", validate_source_name(self.name))


@dataclass(frozen=True, slots=True)
class UploadCheckpoint:
    upload_id: str
    callback: dict[str, object] = field(default_factory=dict, repr=False)
    endpoint: str | None = None
    object_key: str | None = None
    bucket: str = "fhnfile"
    part_size: int = 10 * 1024 * 1024
    target_file_id: str | None = None
    receipt_name: str | None = None
    receipt_size: int | None = None
    receipt_sha1: str | None = None
    receipt_reused: bool = False
    target_cid: str | None = None
    completion_requested: bool = False

    def __post_init__(self) -> None:
        upload_id = str(self.upload_id or "").strip()
        callback = _safe_checkpoint_mapping(self.callback)
        endpoint = str(self.endpoint or "").strip() or None
        if endpoint is not None:
            try:
                parsed = urlsplit(endpoint)
                port = parsed.port
            except ValueError as exc:
                raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload checkpoint endpoint is invalid") from exc
            hostname = parsed.hostname or ""
            if (
                parsed.scheme != "https"
                or not hostname.endswith(".aliyuncs.com")
                or parsed.username is not None
                or parsed.password is not None
                or port not in (None, 443)
            ):
                raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload checkpoint endpoint is invalid")
        object.__setattr__(self, "upload_id", upload_id)
        object.__setattr__(self, "callback", callback)
        object.__setattr__(self, "endpoint", endpoint)
        if not isinstance(self.part_size, int) or isinstance(self.part_size, bool) or self.part_size < 100 * 1024:
            raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload part size is invalid")
        if not isinstance(self.completion_requested, bool):
            raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload completion checkpoint is invalid")

    def to_json(self) -> str:
        return json.dumps(
            {
                "upload_id": self.upload_id,
                "callback": self.callback,
                "endpoint": self.endpoint,
                "object_key": self.object_key,
                "bucket": self.bucket,
                "part_size": self.part_size,
                "target_file_id": self.target_file_id,
                "receipt_name": self.receipt_name,
                "receipt_size": self.receipt_size,
                "receipt_sha1": self.receipt_sha1,
                "receipt_reused": self.receipt_reused,
                "target_cid": self.target_cid,
                "completion_requested": self.completion_requested,
            },
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, raw: str | None) -> UploadCheckpoint | None:
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise TypeError
            return cls(
                upload_id=str(payload.get("upload_id") or ""),
                callback=payload.get("callback") or {},
                endpoint=str(payload.get("endpoint") or "") or None,
                object_key=str(payload.get("object_key") or "") or None,
                bucket=str(payload.get("bucket") or "fhnfile"),
                part_size=payload.get("part_size", 10 * 1024 * 1024),
                target_file_id=str(payload.get("target_file_id") or "") or None,
                receipt_name=payload.get("receipt_name"),
                receipt_size=payload.get("receipt_size"),
                receipt_sha1=payload.get("receipt_sha1"),
                receipt_reused=payload.get("receipt_reused", False),
                target_cid=payload.get("target_cid"),
                completion_requested=payload.get("completion_requested", False),
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload checkpoint is invalid") from exc


@dataclass(frozen=True, slots=True)
class TargetWriteResult:
    success: bool
    target_file_id: str | None
    name: str
    size: int
    sha1: str | None = None
    reused: bool = False
    checkpoint: UploadCheckpoint | None = field(default=None, repr=False)
    error_code: str | None = None
    error_message: str | None = None
    target_cid: str | None = None


def validate_source_name(value: object, *, max_bytes: int = 255) -> str:
    name = str(value or "").strip()
    invalid = (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or any(ord(character) < 32 or ord(character) == 127 for character in name)
        or len(name.encode("utf-8")) > max_bytes
    )
    if invalid:
        raise NetdiskRapidError("NATIVE_SOURCE_NAME_INVALID", "native source name is invalid")
    return name


def _safe_checkpoint_mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload checkpoint callback is invalid")
    safe: dict[str, object] = {}
    for raw_key, item in value.items():
        key = str(raw_key)
        if any(marker in key.lower() for marker in ("authorization", "cookie", "token", "password", "secret")):
            raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload checkpoint contains a forbidden field")
        if isinstance(item, dict):
            safe[key] = _safe_checkpoint_mapping(item)
        elif isinstance(item, list):
            if not all(isinstance(entry, str | int | float | bool) or entry is None for entry in item):
                raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload checkpoint callback is invalid")
            safe[key] = list(item)
        elif isinstance(item, str | int | float | bool) or item is None:
            safe[key] = item
        else:
            raise NetdiskRapidError("TARGET_UPLOAD_CHECKPOINT_INVALID", "upload checkpoint callback is invalid")
    return safe


__all__ = [
    "ContentHandle",
    "NativeTempResource",
    "ResolvedNativeSource",
    "TargetWriteResult",
    "UploadCheckpoint",
    "validate_source_name",
]
