"""Materialized dedup index service."""

from __future__ import annotations

import json
from typing import Any, Sequence
from urllib.parse import quote

from core.logging import get_biz_logger_adapter

from ..models.index import GroupPageQuery, IndexedFile, IndexedGroup, IndexState, RecommendedFileChange, SnapshotSummary
from ..models.media import MediaFile
from ..models.provenance import MediaProvenance
from ..stores.result_index_store import SORT_COLUMNS, ResultIndexStore
from .file_ops import FileDetail
from .group_media_enrichment import media_lookup_id

logger = get_biz_logger_adapter(__name__)

_VALID_SORT_ORDERS = {"asc", "desc"}


class IndexUnavailableError(RuntimeError):
    """Raised when a materialized snapshot failed to build."""


class IndexService:
    """Read-only SQL index facade for dedup GET endpoints."""

    def __init__(self, result_store: ResultIndexStore | None = None) -> None:
        self._result_store = result_store or ResultIndexStore()

    async def replace_task_snapshot(self, task_id: str, groups: Sequence[Any], *, connection: Any | None = None) -> None:
        await self._result_store.replace_task_snapshot(task_id, groups, connection=connection)

    async def state(self, task_id: str | None) -> IndexState:
        return await self._result_store.state(task_id)

    async def list_groups(
        self,
        *,
        task_id: str | None,
        page: int,
        page_size: int,
        sort_by: str,
        sort_order: str,
        media_type: str | None,
        match_type: str | None,
        path_filter: str | None,
        api_prefix: str,
    ) -> dict[str, Any]:
        query = GroupPageQuery(
            task_id=_normalize_task_id(task_id),
            page=_normalize_page(page),
            page_size=_normalize_page_size(page_size),
            sort_by=_normalize_sort_by(sort_by),
            sort_order=_normalize_sort_order(sort_order),
            media_type=_normalize_optional_text(media_type),
            match_type=_normalize_optional_text(match_type),
            path_filter=_normalize_optional_text(path_filter),
        )
        page_data = await self._result_store.list_groups(query)
        if page_data.index_status == "failed":
            raise IndexUnavailableError(f"result index failed: {page_data.task_id or task_id or 'unknown'}")
        if page_data.index_status != "ready":
            # 未就绪快照对外不可见：统计与列表一样按空处理，避免顶部统计行露出半成品数字。
            return {
                "groups": [],
                "total_count": 0,
                "page": query.page,
                "page_size": query.page_size,
                "total_pages": 0,
                "sort_by": query.sort_by,
                "sort_order": query.sort_order,
                "filters": {
                    "media_type": query.media_type,
                    "match_type": query.match_type,
                    "path_filter": query.path_filter,
                },
                "index_status": page_data.index_status,
                "task_id": page_data.task_id,
                "snapshot_summary": _snapshot_summary_payload(SnapshotSummary()),
            }
        groups = [_group_listing_payload(group, page_data.files_by_group.get(group.group_id, ()), api_prefix=api_prefix) for group in page_data.items]
        return {
            "groups": groups,
            "total_count": page_data.total_count,
            "page": page_data.page,
            "page_size": page_data.page_size,
            "total_pages": page_data.total_pages,
            "sort_by": query.sort_by,
            "sort_order": query.sort_order,
            "filters": {
                "media_type": query.media_type,
                "match_type": query.match_type,
                "path_filter": query.path_filter,
            },
            "index_status": page_data.index_status,
            "task_id": page_data.task_id,
            "snapshot_summary": _snapshot_summary_payload(page_data.summary),
        }

    async def get_group_detail(self, task_id: str | None, group_id: str, *, api_prefix: str) -> dict[str, Any] | None:
        state = await self._result_store.state(task_id)
        _raise_if_failed(state)
        if state.status != "ready":
            return None
        normalized_task_id = state.task_id
        if normalized_task_id is None:
            return None
        detail = await self._result_store.get_group(normalized_task_id, group_id)
        if detail is None:
            return None
        group_payload = _group_detail_payload(detail.group, api_prefix=api_prefix)
        group_payload["media_lookup_id"] = _group_media_lookup_id(detail.group, detail.files)
        group_payload["files"] = [_group_file_payload(file) for file in detail.files]
        return group_payload

    async def get_file(self, task_id: str | None, file_id: str) -> MediaFile | None:
        state = await self._result_store.state(task_id)
        _raise_if_failed(state)
        if state.status != "ready":
            return None
        normalized_task_id = state.task_id
        if normalized_task_id is None:
            return None
        indexed_file = await self._result_store.get_file(normalized_task_id, file_id)
        if indexed_file is None:
            return None
        return _media_file_from_indexed_file(indexed_file)

    async def get_file_detail(self, task_id: str | None, file_id: str) -> FileDetail | None:
        state = await self._result_store.state(task_id)
        _raise_if_failed(state)
        if state.status != "ready":
            return None
        normalized_task_id = state.task_id
        if normalized_task_id is None:
            return None
        indexed_file = await self._result_store.get_file(normalized_task_id, file_id)
        if indexed_file is None:
            return None
        group = await self._result_store.get_group(normalized_task_id, indexed_file.group_id)
        return _file_detail_from_index(indexed_file, group.group.media_title if group else None)

    async def get_kept_file(self, task_id: str | None, file_id: str) -> MediaFile | None:
        """文件所在重复组当前的保留版本；清理预览用它确认要清理的是同一作品的另一个版本。"""
        state = await self._result_store.state(task_id)
        _raise_if_failed(state)
        if state.status != "ready" or state.task_id is None:
            return None
        indexed_file = await self._result_store.get_file(state.task_id, file_id)
        if indexed_file is None:
            return None
        detail = await self._result_store.get_group(state.task_id, indexed_file.group_id)
        if detail is None:
            return None
        kept = next((file for file in detail.files if file.file_id == detail.group.recommended_file_id), None)
        return _media_file_from_indexed_file(kept) if kept is not None else None

    async def mark_file_cleaned(self, task_id: str | None, file_id: str, *, plan_id: str) -> None:
        await self._result_store.mark_file_cleaned(task_id, file_id, plan_id=plan_id)

    async def set_recommended_file(self, task_id: str | None, file_id: str) -> RecommendedFileChange | None:
        """设为组内保留版本；快照失败抛 IndexUnavailableError，未就绪或文件不存在返回 None。"""
        state = await self._result_store.state(task_id)
        _raise_if_failed(state)
        if state.status != "ready" or state.task_id is None:
            return None
        return await self._result_store.set_recommended_file(state.task_id, file_id)


def _normalize_task_id(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _normalize_page(value: int) -> int:
    try:
        page = int(value)
    except (TypeError, ValueError):
        return 1
    return page if page > 0 else 1


def _normalize_page_size(value: int) -> int:
    try:
        page_size = int(value)
    except (TypeError, ValueError):
        return 20
    if page_size < 1:
        return 1
    if page_size > 100:
        return 100
    return page_size


def _normalize_sort_by(value: str) -> str:
    normalized = str(value or "").strip()
    return normalized if normalized in SORT_COLUMNS else "reclaimable_size"


def _normalize_sort_order(value: str) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if normalized in _VALID_SORT_ORDERS else "desc"


def _payload_dict(payload_json: str | None) -> dict[str, Any]:
    raw = str(payload_json or "").strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _raise_if_failed(state: IndexState) -> None:
    if state.status == "failed":
        raise IndexUnavailableError(f"result index failed: {state.task_id or 'unknown'}")


def _display_path(file: IndexedFile) -> str:
    provenance = file.provenance or {}
    strm_path = str(provenance.get("strm_path") or "").strip()
    return strm_path or file.path


def _group_summary_payload(group: IndexedGroup, *, api_prefix: str) -> dict[str, Any]:
    payload = _payload_dict(group.payload_json)
    return {
        "group_id": group.group_id,
        "media_title": group.media_title,
        "media_id": group.media_id or None,
        "media_type": group.media_type,
        "match_type": group.match_type,
        "file_count": group.file_count,
        "total_size": group.total_size,
        "reclaimable_size": group.reclaimable_size,
        "recommended_file_id": group.recommended_file_id,
        "best_score": group.best_score,
        "worst_score": group.worst_score,
        "is_exact_duplicate": bool(payload.get("is_exact_duplicate", group.match_type == "sha1")),
        "poster_url": _poster_url_from_path(group.poster_path, api_prefix=api_prefix),
    }


def _group_media_lookup_id(group: IndexedGroup, files: Sequence[IndexedFile]) -> str | None:
    paths = [path for file in files for path in (_display_path(file), file.path, file.name)]
    return media_lookup_id(group.media_id, media_type=group.media_type, paths=paths)


def _group_listing_payload(group: IndexedGroup, files: Sequence[IndexedFile], *, api_prefix: str) -> dict[str, Any]:
    return {
        **_group_summary_payload(group, api_prefix=api_prefix),
        "media_lookup_id": _group_media_lookup_id(group, files),
        "files": [_group_file_payload(file) for file in files],
    }


def _snapshot_summary_payload(summary: SnapshotSummary) -> dict[str, Any]:
    return {
        "groups": summary.groups,
        "files": summary.files,
        "reclaimable_size": summary.reclaimable_size,
        "by_media_type": dict(summary.by_media_type),
    }


def _group_detail_payload(group: IndexedGroup, *, api_prefix: str) -> dict[str, Any]:
    payload = _group_summary_payload(group, api_prefix=api_prefix)
    return {
        **payload,
        "poster_url": _poster_url_from_path(group.poster_path, api_prefix=api_prefix),
    }


def _group_file_payload(file: IndexedFile) -> dict[str, Any]:
    payload = _payload_dict(file.payload_json)
    score_breakdown = payload.get("score_breakdown")
    return {
        "file_id": file.file_id,
        "path": _display_path(file),
        "name": file.name,
        "size": file.size,
        "sha1": file.sha1,
        "pick_code": payload.get("pick_code"),
        "resolution": payload.get("resolution"),
        "codec": payload.get("codec"),
        "source": payload.get("source"),
        "quality_score": float(payload.get("quality_score", 0.0) or 0.0),
        "is_recommended": file.is_recommended,
        "is_adult": bool(payload.get("is_adult", False)),
        "data_source": file.data_source,
        "score_breakdown": _group_file_score_breakdown(score_breakdown),
        "subtitle_type": payload.get("subtitle_type"),
        "mosaic_status": payload.get("mosaic_status"),
        "studio": payload.get("studio"),
        "hdr_type": payload.get("hdr_type"),
        "audio_format": payload.get("audio_format"),
        "release_group": payload.get("release_group"),
    }


def _file_detail_from_index(file: IndexedFile, group_title: str | None) -> FileDetail:
    payload = _payload_dict(file.payload_json)
    score_breakdown = payload.get("score_breakdown")
    return FileDetail(
        file_id=file.file_id,
        path=_display_path(file),
        name=file.name,
        size=file.size,
        sha1=file.sha1,
        pick_code=_optional_str(payload.get("pick_code")),
        resolution=_optional_str(payload.get("resolution")),
        codec=_optional_str(payload.get("codec")),
        source=_optional_str(payload.get("source")),
        quality_score=float(payload.get("quality_score", 0.0) or 0.0),
        is_recommended=file.is_recommended,
        is_adult=bool(payload.get("is_adult", False)),
        data_source=file.data_source,
        score_breakdown=score_breakdown if isinstance(score_breakdown, dict) else {},
        subtitle_type=_optional_str(payload.get("subtitle_type")),
        mosaic_status=_optional_str(payload.get("mosaic_status")),
        studio=_optional_str(payload.get("studio")),
        hdr_type=_optional_str(payload.get("hdr_type")),
        audio_format=_optional_str(payload.get("audio_format")),
        release_group=_optional_str(payload.get("release_group")),
        group_id=file.group_id,
        group_title=group_title,
        thumbnail_url=None,
    )


def _media_file_from_indexed_file(file: IndexedFile) -> MediaFile:
    payload = _payload_dict(file.payload_json)
    parent_id = payload.get("parent_id")
    if parent_id is None:
        parent_id = payload.get("parent_cid")
    if parent_id is None:
        parent_id = file.parent_cid
    provenance = file.provenance
    if provenance is None and str(file.data_source or "").strip().lower() == "115":
        # Rows written before credential-bound provenance existed must never be
        # treated as owned after a credential switch.  Force a marker so the
        # resolver can fail closed until the source is rescanned.
        provenance = MediaProvenance(
            data_source="115",
            strm_path=None,
            playback_identity=None,
            cloud115_file_id=None,
            cloud115_parent_cid=None,
            emby_item_id=None,
            ownership="unresolved",
        ).to_dict()
    data = {
        **payload,
        "file_id": file.file_id,
        "path": _display_path(file),
        "name": file.name,
        "size": file.size,
        "sha1": file.sha1,
        "is_recommended": file.is_recommended,
        "data_source": file.data_source,
        "parent_id": parent_id,
        "provenance": provenance,
    }
    data.pop("parent_cid", None)
    return MediaFile.from_dict(data)


def _poster_url_from_path(poster_path: str | None, *, api_prefix: str) -> str | None:
    if not poster_path:
        return None
    return f"{api_prefix}/poster?path={quote(poster_path, safe='')}"


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    return raw or None


def _group_file_score_breakdown(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    details = value.get("details")
    if not isinstance(details, dict):
        details = {key: score for key, score in value.items() if isinstance(score, (int, float))}
    numeric_details = {str(key): float(score) for key, score in details.items() if isinstance(score, (int, float))}
    if not numeric_details and "total" not in value:
        return None
    return {
        "total": float(value.get("total", sum(numeric_details.values())) or 0.0),
        "details": numeric_details,
    }


_index_service: IndexService | None = None


def get_index_service() -> IndexService:
    global _index_service
    if _index_service is None:
        _index_service = IndexService()
    return _index_service


def set_index_service(service: IndexService | None) -> None:
    """Publish the index snapshot used by scan finalization and GET APIs."""

    global _index_service
    _index_service = service
