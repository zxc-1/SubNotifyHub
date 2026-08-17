"""Prepare duplicate groups for the immutable SQL result index."""

from __future__ import annotations

import copy
import re
from typing import Any, Iterable, Sequence

from ..models.media import DuplicateGroup


def materialize_result_groups(groups: Sequence[Any], catalog_rows: Iterable[Any]) -> list[Any]:
    """Coalesce resolved media groups and freeze their local poster paths."""

    materialized = _coalesce_groups(groups)
    posters = {
        str(getattr(row, "strm_path", "") or "").strip(): str(getattr(row, "poster_path", "") or "").strip()
        for row in catalog_rows
        if str(getattr(row, "strm_path", "") or "").strip() and str(getattr(row, "poster_path", "") or "").strip()
    }
    for group in materialized:
        poster_path = _poster_for_group(group, posters)
        if poster_path:
            group.poster_path = poster_path
    return materialized


def _coalesce_groups(groups: Sequence[Any]) -> list[Any]:
    buckets: dict[str, list[Any]] = {}
    passthrough: list[Any] = []
    for group in copy.deepcopy(list(groups or ())):
        media_id = _resolved_media_id_for_group(group)
        if not media_id:
            passthrough.append(group)
            continue
        buckets.setdefault(media_id, []).append(group)

    merged = list(passthrough)
    for media_id, bucket in buckets.items():
        if len(bucket) == 1:
            group = bucket[0]
            group.media_id = media_id
            merged.append(group)
        else:
            merged.append(_merge_bucket(media_id, bucket))
    return merged


def _resolved_media_id_for_group(group: Any) -> str:
    configured = str(getattr(group, "media_id", "") or "").strip()
    episode_markers = {_episode_marker(_resolved_path(file)) for file in getattr(group, "files", ()) or ()}
    episode_markers.discard("")
    if configured:
        if "|S" in configured.upper():
            return configured
        if len(episode_markers) == 1:
            return f"{configured}|{next(iter(episode_markers))}"
        if len(episode_markers) > 1:
            return f"{configured}|group:{getattr(group, 'group_id', '')}"
        return configured

    resolved_ids = {_resolved_media_id_for_file(file) for file in getattr(group, "files", ()) or ()}
    resolved_ids.discard("")
    if len(resolved_ids) == 1:
        return next(iter(resolved_ids))
    return ""


def _resolved_media_id_for_file(file_obj: Any) -> str:
    configured = str(getattr(file_obj, "media_id", "") or "").strip()
    path = _resolved_path(file_obj)
    base_id = configured or _tmdb_id_from_path(path)
    if not base_id:
        return ""
    episode = _episode_marker(path)
    if episode and "|S" not in base_id.upper():
        return f"{base_id}|{episode}"
    return base_id


def _resolved_path(file_obj: Any) -> str:
    provenance = getattr(file_obj, "provenance", None)
    if isinstance(provenance, dict):
        strm_path = provenance.get("strm_path")
    else:
        strm_path = getattr(provenance, "strm_path", None)
    return str(strm_path or getattr(file_obj, "path", "") or "")


def _tmdb_id_from_path(path: str) -> str:
    match = re.search(r"(?:\[tmdbid=(\d+)\]|\{tmdb[-_]?(\d+)\})", str(path or ""), flags=re.IGNORECASE)
    if not match:
        return ""
    return f"tmdb:{match.group(1) or match.group(2)}"


def _episode_marker(path: str) -> str:
    match = re.search(r"[Ss](\d{1,3})[\s._-]*[Ee](\d{1,4})", str(path or ""))
    if not match:
        return ""
    return f"S{int(match.group(1)):02d}E{int(match.group(2)):02d}"


def _merge_bucket(media_id: str, groups: list[Any]) -> DuplicateGroup:
    files_by_key: dict[str, Any] = {}
    for group in groups:
        for file_obj in getattr(group, "files", ()) or ():
            key = str(getattr(file_obj, "file_id", "") or getattr(file_obj, "path", "") or id(file_obj))
            files_by_key.setdefault(key, file_obj)

    files = list(files_by_key.values())
    recommended = max(
        files,
        key=lambda file_obj: (
            float(getattr(file_obj, "quality_score", 0.0) or 0.0),
            int(getattr(file_obj, "size", 0) or 0),
        ),
        default=None,
    )
    recommended_file_id = str(getattr(recommended, "file_id", "") or "") if recommended is not None else ""
    for file_obj in files:
        file_obj.media_id = getattr(file_obj, "media_id", None) or media_id
        file_obj.is_recommended = bool(recommended_file_id and getattr(file_obj, "file_id", "") == recommended_file_id)

    total_size = sum(int(getattr(file_obj, "size", 0) or 0) for file_obj in files)
    recommended_size = int(getattr(recommended, "size", 0) or 0) if recommended is not None else 0
    scores = [float(getattr(file_obj, "quality_score", 0.0) or 0.0) for file_obj in files]
    first = groups[0]
    media_type = "adult" if any(str(getattr(group, "media_type", "")) == "adult" for group in groups) else "movie"
    if media_type != "adult" and ("|S" in media_id.upper() or any(str(getattr(group, "media_type", "")) in {"tv", "series"} for group in groups)):
        media_type = "tv"
    group_id_suffix = re.sub(r"[^0-9A-Za-z._-]+", "-", media_id).strip("-")
    return DuplicateGroup(
        group_id=f"merged-{group_id_suffix}",
        media_title=str(getattr(first, "media_title", "") or "未知"),
        media_id=media_id,
        media_type=media_type,  # type: ignore[arg-type]
        match_type="media_id",
        file_count=len(files),
        total_size=total_size,
        reclaimable_size=max(0, total_size - recommended_size),
        files=files,
        recommended_file_id=recommended_file_id,
        best_score=max(scores) if scores else 0.0,
        worst_score=min(scores) if scores else 0.0,
        is_exact_duplicate=False,
    )


def _poster_for_group(group: Any, posters: dict[str, str]) -> str:
    files = list(getattr(group, "files", ()) or ())
    recommended_id = str(getattr(group, "recommended_file_id", "") or "")
    files.sort(key=lambda file_obj: 0 if recommended_id and getattr(file_obj, "file_id", "") == recommended_id else 1)
    for file_obj in files:
        poster = posters.get(_resolved_path(file_obj))
        if poster:
            return poster
    return ""


__all__ = ["materialize_result_groups"]
