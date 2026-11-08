"""Materialized dedup result index models."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping

IndexStatus = Literal["building", "ready", "failed", "stale"]
GroupSortBy = Literal["reclaimable_size", "file_count", "score_diff", "total_size"]
SortOrder = Literal["asc", "desc"]


def _row_value(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (IndexError, KeyError, TypeError):
        if hasattr(row, "get"):
            return row.get(key)
    return None


def _str_value(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _optional_str_value(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _int_value(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    return int(value)


def _float_value(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    return float(value)


def _json_object_or_none(value: Any) -> dict[str, object] | None:
    if value is None:
        return None
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _status_value(value: Any) -> IndexStatus:
    raw = str(value or "").strip().lower()
    if raw in {"building", "ready", "failed", "stale"}:
        return raw  # type: ignore[return-value]
    return "stale"


@dataclass(frozen=True, slots=True)
class IndexedGroup:
    task_id: str
    group_id: str
    media_title: str
    media_id: str
    media_type: str
    match_type: str
    file_count: int
    total_size: int
    reclaimable_size: int
    recommended_file_id: str
    best_score: float
    worst_score: float
    poster_path: str | None
    payload_json: str

    @classmethod
    def from_row(cls, row: Any) -> "IndexedGroup":
        return cls(
            task_id=_str_value(_row_value(row, "task_id")),
            group_id=_str_value(_row_value(row, "group_id")),
            media_title=_str_value(_row_value(row, "media_title")),
            media_id=_str_value(_row_value(row, "media_id")),
            media_type=_str_value(_row_value(row, "media_type"), "movie"),
            match_type=_str_value(_row_value(row, "match_type"), "media_id"),
            file_count=_int_value(_row_value(row, "file_count")),
            total_size=_int_value(_row_value(row, "total_size")),
            reclaimable_size=_int_value(_row_value(row, "reclaimable_size")),
            recommended_file_id=_str_value(_row_value(row, "recommended_file_id")),
            best_score=_float_value(_row_value(row, "best_score")),
            worst_score=_float_value(_row_value(row, "worst_score")),
            poster_path=_optional_str_value(_row_value(row, "poster_path")),
            payload_json=_str_value(_row_value(row, "payload_json"), "{}"),
        )


@dataclass(frozen=True, slots=True)
class IndexedFile:
    task_id: str
    group_id: str
    file_id: str
    path: str
    name: str
    size: int
    data_source: str
    parent_cid: int | None
    is_recommended: bool
    sha1: str | None
    payload_json: str
    provenance: dict[str, object] | None

    @classmethod
    def from_row(cls, row: Any) -> "IndexedFile":
        parent_cid = _row_value(row, "parent_cid")
        size_value = _row_value(row, "size_bytes")
        if size_value is None:
            size_value = _row_value(row, "size")
        return cls(
            task_id=_str_value(_row_value(row, "task_id")),
            group_id=_str_value(_row_value(row, "group_id")),
            file_id=_str_value(_row_value(row, "file_id")),
            path=_str_value(_row_value(row, "path")),
            name=_str_value(_row_value(row, "name")),
            size=_int_value(size_value),
            data_source=_str_value(_row_value(row, "data_source"), "115"),
            parent_cid=None if parent_cid is None else int(parent_cid),
            is_recommended=bool(_int_value(_row_value(row, "is_recommended"))),
            sha1=_optional_str_value(_row_value(row, "sha1")),
            payload_json=_str_value(_row_value(row, "payload_json"), "{}"),
            provenance=_json_object_or_none(_row_value(row, "provenance_json")),
        )


@dataclass(frozen=True, slots=True)
class IndexedGroupDetail:
    group: IndexedGroup
    files: tuple[IndexedFile, ...]


@dataclass(frozen=True, slots=True)
class StrmCatalogRow:
    strm_path: str
    target_url: str
    playback_identity: str
    cloud115_reference: str | None
    cloud115_file_id: str | None
    cloud115_parent_cid: int | None
    ownership_hint: str
    verified_account_identity: str | None
    media_key: str
    loose_key: str
    poster_path: str | None
    mtime_ns: int | None
    size_bytes: int
    indexed_at: str

    @classmethod
    def from_row(cls, row: Any) -> "StrmCatalogRow":
        parent_cid = _row_value(row, "cloud115_parent_cid")
        mtime_ns = _row_value(row, "mtime_ns")
        return cls(
            strm_path=_str_value(_row_value(row, "strm_path")),
            target_url=_str_value(_row_value(row, "target_url")),
            playback_identity=_str_value(_row_value(row, "playback_identity")),
            cloud115_reference=_optional_str_value(_row_value(row, "cloud115_reference")),
            cloud115_file_id=_optional_str_value(_row_value(row, "cloud115_file_id")),
            cloud115_parent_cid=None if parent_cid is None else int(parent_cid),
            ownership_hint=_str_value(_row_value(row, "ownership_hint")),
            verified_account_identity=_optional_str_value(_row_value(row, "verified_account_identity")),
            media_key=_str_value(_row_value(row, "media_key")),
            loose_key=_str_value(_row_value(row, "loose_key")),
            poster_path=_optional_str_value(_row_value(row, "poster_path")),
            mtime_ns=None if mtime_ns is None else int(mtime_ns),
            size_bytes=_int_value(_row_value(row, "size_bytes")),
            indexed_at=_str_value(_row_value(row, "indexed_at")),
        )


@dataclass(frozen=True, slots=True)
class IndexState:
    task_id: str | None
    status: IndexStatus
    started_at: str | None
    built_at: str | None
    group_count: int
    file_count: int
    error_code: str
    error_message: str

    @classmethod
    def stale(cls, task_id: str | None) -> "IndexState":
        return cls(
            task_id=task_id,
            status="stale",
            started_at=None,
            built_at=None,
            group_count=0,
            file_count=0,
            error_code="",
            error_message="",
        )

    @classmethod
    def from_row(cls, row: Any) -> "IndexState":
        return cls(
            task_id=_optional_str_value(_row_value(row, "task_id")),
            status=_status_value(_row_value(row, "status")),
            started_at=_optional_str_value(_row_value(row, "started_at")),
            built_at=_optional_str_value(_row_value(row, "built_at")),
            group_count=_int_value(_row_value(row, "group_count")),
            file_count=_int_value(_row_value(row, "file_count")),
            error_code=_str_value(_row_value(row, "error_code")),
            error_message=_str_value(_row_value(row, "error_message")),
        )


@dataclass(frozen=True, slots=True)
class GroupPageQuery:
    task_id: str | None
    page: int
    page_size: int
    sort_by: GroupSortBy
    sort_order: SortOrder
    media_type: str | None
    match_type: str | None
    path_filter: str | None


@dataclass(frozen=True, slots=True)
class SnapshotSummary:
    """整份快照的聚合统计（与列表筛选 / 分页无关），口径与列表行一致。"""

    groups: int = 0
    files: int = 0
    reclaimable_size: int = 0
    by_media_type: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class GroupPage:
    items: list[IndexedGroup]
    total_count: int
    page: int
    page_size: int
    total_pages: int
    index_status: str
    task_id: str | None
    summary: SnapshotSummary
    # 本页各组的文件（与组详情同序），卡片不打开抽屉就能列出每个版本
    files_by_group: Mapping[str, tuple[IndexedFile, ...]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RecommendedFileChange:
    """把某个文件设为组内保留版本后的结果；``changed=False`` 表示它本来就是保留版本。"""

    file_id: str
    group_id: str
    old_recommended_id: str
    new_reclaimable_size: int
    changed: bool
