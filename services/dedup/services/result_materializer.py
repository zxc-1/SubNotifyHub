"""Prepare duplicate groups for the immutable SQL result index."""

from __future__ import annotations

import copy
import hashlib
import re
from typing import Any, Iterable, Sequence

from ..core.episode_identity import EpisodeIdentity, file_episode_identity
from ..models.media import DuplicateGroup

# sha1 完全一致的组是同一份字节，文件名标的集号不同也不拆；这种组单独成桶，不和别的组合并。
_MIXED_EPISODES = "group:"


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
    """按 media_id + 集号合并同一集的扫描组；同一部剧的不同集共用一个 tmdb id，不能合并。

    扫描阶段拿不到 .strm 路径（Emby 只有播放 URL），这里按 .strm 的季目录再认一次集号：
    组里集号不一致的先拆开，拆出来只剩一个文件、也没和别的组合并的部分不再算重复组。
    """
    buckets: dict[tuple[str, str], list[Any]] = {}
    identities: dict[tuple[str, str], EpisodeIdentity | None] = {}
    passthrough: list[Any] = []
    split_parts: set[int] = set()
    for group in copy.deepcopy(list(groups or ())):
        parts = _split_by_episode(group)
        if len(parts) > 1:
            split_parts.update(id(part) for part in parts)
        for part in parts:
            key, identity = _bucket_key(part)
            if not key[0]:
                passthrough.append(part)
                continue
            buckets.setdefault(key, []).append(part)
            identities.setdefault(key, identity)

    merged = [part for part in passthrough if _keeps(part, split_parts)]
    for key, bucket in buckets.items():
        media_id = _bucket_media_id(key, identities[key])
        if len(bucket) > 1:
            merged.append(_merge_bucket(media_id, bucket, group_id=_merged_group_id(media_id, key[1])))
        elif _keeps(bucket[0], split_parts):
            bucket[0].media_id = media_id
            merged.append(bucket[0])
    return merged


def _bucket_key(group: Any) -> tuple[tuple[str, str], EpisodeIdentity | None]:
    """(media_id 主体, 集号分组键)；主体为空的组不参与合并。"""
    identities = [identity for file_obj in getattr(group, "files", ()) or () if (identity := file_episode_identity(file_obj)) is not None]
    keys = {identity.group_key for identity in identities}
    configured = _base_media_id(getattr(group, "media_id", ""))
    if len(keys) > 1:
        # 只有 sha1 组会走到这里（其余组已按集号拆开）
        return (configured, f"{_MIXED_EPISODES}{getattr(group, 'group_id', '')}"), None
    base_id = configured or _common_file_media_id(group)
    return (base_id, next(iter(keys), "")), identities[0] if identities else None


def _bucket_media_id(key: tuple[str, str], identity: EpisodeIdentity | None) -> str:
    """季号认得出时 media_id 带 |SxxExx（与反查键约定一致）；季号不明时保持裸 id，靠 group_id 区分。"""
    base_id, episode_key = key
    if episode_key.startswith(_MIXED_EPISODES):
        return f"{base_id}|{episode_key}"
    if identity is not None and identity.marker:
        return f"{base_id}|{identity.marker}"
    return base_id


def _base_media_id(value: Any) -> str:
    # 旧快照的 media_id 可能已带 |S01E02 或 |group: 后缀；集号统一按文件重新认。
    return str(value or "").strip().partition("|")[0]


def _common_file_media_id(group: Any) -> str:
    """组没有 media_id（相似度组）时，所有文件的 media_id 或 .strm 路径 tmdb 标签一致才采用。"""
    ids = {_file_media_id(file_obj) for file_obj in getattr(group, "files", ()) or ()}
    ids.discard("")
    return next(iter(ids)) if len(ids) == 1 else ""


def _file_media_id(file_obj: Any) -> str:
    return _base_media_id(getattr(file_obj, "media_id", "")) or _tmdb_id_from_path(_resolved_path(file_obj))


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


def _split_by_episode(group: Any) -> list[Any]:
    """组里的文件集号不一致时按集号拆开；sha1 完全一致的组是同一份字节，不拆。"""
    if str(getattr(group, "match_type", "") or "") in {"exact", "sha1"}:
        return [group]
    files_by_key: dict[str, list[Any]] = {}
    for file_obj in getattr(group, "files", ()) or ():
        identity = file_episode_identity(file_obj)
        files_by_key.setdefault(identity.group_key if identity is not None else "", []).append(file_obj)
    if len(files_by_key) <= 1:
        return [group]
    return [_rebuild_group(group, files, index) for index, files in enumerate(files_by_key.values(), start=1)]


def _rebuild_group(group: Any, files: list[Any], index: int) -> DuplicateGroup:
    """拆出来的部分重新选保留版本、算大小和标题；标题沿用扫描阶段的提取规则。"""
    from .scanner_grouping import extract_media_title

    stats = _recommend(files)
    return DuplicateGroup(
        group_id=f"{getattr(group, 'group_id', '')}-part{index}",
        media_title=extract_media_title(None, files),
        media_id=str(getattr(group, "media_id", "") or ""),
        media_type=str(getattr(group, "media_type", "") or "movie"),  # type: ignore[arg-type]
        match_type=str(getattr(group, "match_type", "") or "media_id"),  # type: ignore[arg-type]
        files=files,
        is_exact_duplicate=bool(getattr(group, "is_exact_duplicate", False)),
        **stats,
    )


def _keeps(group: Any, split_parts: set[int]) -> bool:
    # 拆出来只剩一个文件、又没和别的组合并的部分不是重复组；扫描时本来就只有一个文件的组照旧保留。
    return id(group) not in split_parts or len(getattr(group, "files", ()) or ()) > 1


def _merge_bucket(media_id: str, groups: list[Any], *, group_id: str) -> DuplicateGroup:
    files_by_key: dict[str, Any] = {}
    for group in groups:
        for file_obj in getattr(group, "files", ()) or ():
            key = str(getattr(file_obj, "file_id", "") or getattr(file_obj, "path", "") or id(file_obj))
            files_by_key.setdefault(key, file_obj)

    files = list(files_by_key.values())
    for file_obj in files:
        file_obj.media_id = getattr(file_obj, "media_id", None) or media_id
    stats = _recommend(files)
    first = groups[0]
    media_type = "adult" if any(str(getattr(group, "media_type", "")) == "adult" for group in groups) else "movie"
    if media_type != "adult" and ("|S" in media_id.upper() or any(str(getattr(group, "media_type", "")) in {"tv", "series"} for group in groups)):
        media_type = "tv"
    return DuplicateGroup(
        group_id=group_id,
        media_title=str(getattr(first, "media_title", "") or "未知"),
        media_id=media_id,
        media_type=media_type,  # type: ignore[arg-type]
        match_type="media_id",
        files=files,
        is_exact_duplicate=False,
        **stats,
    )


def _recommend(files: list[Any]) -> dict[str, Any]:
    """保留评分最高、同分时体积最大的版本（与扫描阶段 QualityScorer.recommend_keep 一致）。"""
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
        file_obj.is_recommended = bool(recommended_file_id and getattr(file_obj, "file_id", "") == recommended_file_id)
    total_size = sum(int(getattr(file_obj, "size", 0) or 0) for file_obj in files)
    recommended_size = int(getattr(recommended, "size", 0) or 0) if recommended is not None else 0
    scores = [float(getattr(file_obj, "quality_score", 0.0) or 0.0) for file_obj in files]
    return {
        "file_count": len(files),
        "total_size": total_size,
        "reclaimable_size": max(0, total_size - recommended_size),
        "recommended_file_id": recommended_file_id,
        "best_score": max(scores) if scores else 0.0,
        "worst_score": min(scores) if scores else 0.0,
    }


def _merged_group_id(media_id: str, episode_key: str) -> str:
    suffix = re.sub(r"[^0-9A-Za-z._-]+", "-", media_id).strip("-")
    if episode_key and "|" not in media_id:
        # 季号不明的剧集 media_id 是裸 id，同一部剧的各集要靠集号分组键区分（键里可能有中文目录名）。
        suffix = f"{suffix}-{hashlib.sha256(episode_key.encode('utf-8')).hexdigest()[:12]}"
    return f"merged-{suffix}"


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
