"""JSON encoding, validated scalar decoding and KV key texts for the SQLite netdisk rapid store."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    LinkCacheRecord,
    MaterialCacheKey,
    MaterialCacheRecord,
    ProofCacheKey,
    SourceStage,
    TransferTaskRecord,
)
from services.netdisk_rapid.temporary_marker import TemporaryMark


def _encode(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return _encode(asdict(value))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _encode(item) for key, item in value.items() if not (key == "source_temp_resource_version" and item is None)}
    if isinstance(value, list | tuple):
        return [_encode(item) for item in value]
    return value


def _dt(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise NetdiskRapidError("PERSISTENT_STATE_INVALID", "persistent datetime field is invalid") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _decode_material(payload: dict[str, Any]) -> MaterialCacheRecord:
    key_payload = payload["key"]
    key = MaterialCacheKey(key_payload["source_identity"], _non_negative_int(key_payload["size"]), key_payload["marker"])
    return MaterialCacheRecord(key, payload["full_sha1"], payload["preid"], SourceStage(payload["source_stage"]), _dt(payload["created_at"]))


def _decode_link(payload: dict[str, Any]) -> LinkCacheRecord:
    expires_at = payload.get("expires_at")
    headers = payload.get("headers")
    record = LinkCacheRecord(
        payload["source_identity"],
        str(payload.get("url") or ""),
        dict(headers) if isinstance(headers, dict) else {},
        _dt(expires_at) if expires_at else None,
        _dt(payload["created_at"]),
        payload.get("url_hash"),
        payload.get("headers_hash"),
        payload.get("host"),
    )
    return __import__("services.netdisk_rapid.task_store", fromlist=["_sanitize_link_record"])._sanitize_link_record(record)


def _bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


def _non_negative_int(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        return 0
    return max(0, value)


def _strict_lifecycle_version(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise NetdiskRapidError("PERSISTENT_STATE_INVALID", "persistent lifecycle version is invalid")
    return value


def _task_without_plain_secret(record: TransferTaskRecord) -> dict[str, Any]:
    sanitized = record
    if record.source_password is not None:
        sanitized = replace(
            record,
            source_password=None,
            source_password_required=record.source_password_required or bool(str(record.source_password).strip()),
        )
    return asdict(sanitized)


def _material_key_text(key: MaterialCacheKey) -> str:
    return json.dumps([key.source_identity, key.size, key.marker], ensure_ascii=False)


def _proof_key_text(key: ProofCacheKey) -> str:
    return json.dumps([key.full_sha1.upper(), key.size, key.sign_check], ensure_ascii=False)


def _batch_item_key_text(batch_id: str, source_identity: str, target_type: str, target_cid: str) -> str:
    return json.dumps([batch_id, source_identity, target_type, target_cid], ensure_ascii=False)


def _owner_key_text(resource_id: str, owner_id: str) -> str:
    return json.dumps([resource_id, owner_id], ensure_ascii=False)


def _temporary_mark_key_text(kind: str, provider: str, file_id: str) -> str:
    return json.dumps([kind, provider, file_id], ensure_ascii=False)


def _decode_temporary_mark(payload: dict[str, Any]) -> TemporaryMark:
    return TemporaryMark(
        str(payload["kind"]),
        str(payload["provider"]),
        str(payload["file_id"]),
        _dt(payload["expires_at"]),
    )
