from __future__ import annotations

import re
import uuid
from typing import Any, Callable, List, Optional
from urllib.parse import parse_qs, urlsplit

from ..core.episode_identity import episode_group_key, version_key
from ..models.scoring import ScoreBreakdown
from . import scanner as core


def _score_group_files(scanner: Any, files: List[Any]) -> List[Any]:
    scored_files = []
    for media_file in files:
        is_adult = media_file.is_adult or core.is_av_style(media_file.path, media_file.name)
        media_file.is_adult = is_adult
        score, details = scanner._quality_scorer.score(media_file)
        media_file.quality_score = score
        media_file.score_breakdown = _score_breakdown(score, details, is_adult=is_adult)
        scored_files.append(media_file)
    return scored_files


def _score_breakdown(score: float, details: dict[str, float], *, is_adult: bool) -> ScoreBreakdown:
    breakdown = ScoreBreakdown(total=score, details=details)
    if is_adult:
        breakdown.subtitle_score = details.get("字幕", 0.0)
        breakdown.mosaic_score = details.get("马赛克", 0.0)
        breakdown.resolution_score = details.get("分辨率", 0.0)
        breakdown.source_score = details.get("画质来源", 0.0)
        breakdown.studio_score = details.get("片商", 0.0)
        breakdown.special_tags_score = details.get("特殊标签", 0.0)
    else:
        breakdown.resolution_score = details.get("分辨率", 0.0)
        breakdown.codec_score = details.get("编码", 0.0)
        breakdown.source_score = details.get("来源", 0.0)
        breakdown.hdr_score = details.get("HDR", 0.0)
        breakdown.audio_score = details.get("音轨", 0.0)
        breakdown.release_group_score = details.get("大小/发布组", 0.0)
    return breakdown


def _recommend_keep(scanner: Any, files: List[Any]) -> Any:
    temp_group = core.DuplicateGroup(
        group_id=str(uuid.uuid4()),
        media_title="",
        media_id="",
        media_type="movie",
        files=files,
    )
    return scanner._quality_scorer.recommend_keep(temp_group)


def _score_bounds(files: List[Any]) -> tuple[float, float]:
    if not files:
        return 0.0, 0.0
    scores = [float(getattr(media_file, "quality_score", 0.0) or 0.0) for media_file in files]
    return max(scores), min(scores)


def _apply_recommendation(files: List[Any], recommended: Any) -> None:
    for media_file in files:
        media_file.is_recommended = media_file.file_id == recommended.file_id


def extract_media_title(scanner: Any, files: List[Any]) -> str:
    del scanner
    if not files:
        return "未知"

    raw_name = files[0].name or ""
    raw_path = files[0].path or ""
    decoded_file_name = _extract_mediahelp_file_name(raw_name) or _extract_mediahelp_file_name(raw_path)
    if decoded_file_name:
        return _strip_video_extension(decoded_file_name) or "未知"

    name = raw_name
    name = _strip_video_extension(name)

    for pattern in (r"\[.*?\]", r"\(.*?\)", r"\{.*?\}", r"\.(?:mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso|bdmv)"):
        name = re.sub(pattern, "", name, flags=re.IGNORECASE)
    return name.strip() or "未知"


def _extract_mediahelp_file_name(value: str) -> str:
    raw = str(value or "").strip()
    if "fileName=" not in raw:
        return ""
    query = urlsplit(raw).query or (raw.split("?", 1)[1] if "?" in raw else raw)
    try:
        file_name = parse_qs(query).get("fileName", [""])[0]
    except ValueError:
        return ""
    return str(file_name or "").strip()


def _strip_video_extension(value: str) -> str:
    return re.sub(r"\.(?:mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso|bdmv)$", "", str(value or "").strip(), flags=re.IGNORECASE)


def _contains_episode_marker(files: List[Any]) -> bool:
    return any(re.search(r"s\d{1,3}[\s._-]*e\d{1,4}", _similarity_raw_name(file_obj), flags=re.IGNORECASE) for file_obj in files)


def _similarity_raw_name(file_obj: Any) -> str:
    """取用于相似度归一化的原始文件名（basename）。
    Emby 路径常是 MediaHelp 代理 URL（?...&fileName=真实名.mkv），带唯一 shareCode/fileId。
    不先解码出真实文件名，取 basename 会得到整段 query，每条各自成组、永远凑不成重复组。"""
    raw_name = str(getattr(file_obj, "name", "") or "")
    raw_path = str(getattr(file_obj, "path", "") or "")
    decoded = _extract_mediahelp_file_name(raw_name) or _extract_mediahelp_file_name(raw_path)
    raw = decoded or raw_name or raw_path
    return raw.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _extract_similarity_year(file_obj: Any) -> str:
    """提取作品年份（1900-2099）。同名不同年份是不同作品（翻拍/重映/不同季），
    必须并入分组键，否则《悲惨世界(1998)/(2012)/(1958)》会被当成同一部误并成假重复组。
    分辨率 2160p/1080p/720p 等不会误匹配（21/10/72 均非 19|20 前缀）。"""
    match = re.search(r"(?:19|20)\d{2}", _similarity_raw_name(file_obj))
    return match.group(0) if match else ""


def _normalize_similarity_name(file_obj: Any) -> str:
    name = _similarity_raw_name(file_obj).lower()
    name = re.sub(r"\.(?:mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso|bdmv)$", "", name, flags=re.IGNORECASE)
    for pattern in (r"\[.*?\]", r"\(.*?\)", r"\{.*?\}"):
        name = re.sub(pattern, " ", name)
    name = re.sub(r"[._\-]+", " ", name)
    for pattern in (
        r"\b(?:2160p|1080p|720p|480p|8k|4k|uhd)\b",
        r"\b(?:hevc|x265|x264|avc|h\s*265|h\s*264)\b",
        r"\b(?:remux|bluray|blu ray|web dl|webrip|hdtv|hdrip|bdrip)\b",
        r"\b(?:dts|truehd|atmos|aac|ac3)\b",
        r"\b(?:hdr|hdr10|dolby vision|dv)\b",
    ):
        name = re.sub(pattern, " ", name, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", name).strip()


def create_duplicate_group(
    scanner: Any,
    files: List[Any],
    match_type: str = "exact",
    is_exact_duplicate: bool = False,
) -> Any:
    scored_files = _score_group_files(scanner, files)
    recommended = _recommend_keep(scanner, scored_files)
    _apply_recommendation(scored_files, recommended)

    total_size = sum(media_file.size for media_file in scored_files)
    reclaimable_size = total_size - recommended.size
    media_title = extract_media_title(scanner, scored_files)
    media_id = scored_files[0].media_id or core.extract_media_id_from_path(scored_files[0].path) or ""
    media_type = "adult" if scored_files[0].is_adult else ("tv" if _contains_episode_marker(scored_files) else "movie")
    best_score, worst_score = _score_bounds(scored_files)

    return core.DuplicateGroup(
        group_id=str(uuid.uuid4()),
        media_title=media_title,
        media_id=media_id,
        media_type=media_type,
        file_count=len(scored_files),
        total_size=total_size,
        reclaimable_size=reclaimable_size,
        files=scored_files,
        recommended_file_id=recommended.file_id,
        best_score=best_score,
        worst_score=worst_score,
        match_type=match_type,
        is_exact_duplicate=is_exact_duplicate,
    )


def _split_sha1_groups(files: List[Any]) -> tuple[dict[str, List[Any]], List[Any]]:
    sha1_groups: dict[str, List[Any]] = {}
    remaining_files: List[Any] = []
    for media_file in files:
        if media_file.sha1:
            sha1_groups.setdefault(media_file.sha1, []).append(media_file)
        else:
            remaining_files.append(media_file)
    return sha1_groups, remaining_files


def _apply_sha1_groups(scanner: Any, sha1_groups: dict[str, List[Any]], remaining_files: List[Any], groups: List[Any]) -> List[Any]:
    next_remaining = list(remaining_files)
    for _sha1, group_files in sha1_groups.items():
        if len(group_files) >= 2:
            groups.append(create_duplicate_group(scanner, group_files, match_type="exact", is_exact_duplicate=True))
        else:
            next_remaining.extend(group_files)
    return next_remaining


def _split_media_id_groups(files: List[Any]) -> tuple[dict[str, List[Any]], List[Any]]:
    """按 media_id + 版本键分组。一整部剧共用一个 tmdb id，不带集号会把整季当成同一作品的多个版本；
    集号不同、一个有集号一个没有、认不出集号但剩下的数字 / 文字不同（裸集号、CD2、花絮）的文件不会进同一组。"""
    media_id_groups: dict[str, List[Any]] = {}
    remaining: List[Any] = []
    for media_file in files:
        media_id = media_file.media_id or core.extract_media_id_from_path(media_file.path)
        if media_id:
            media_id_groups.setdefault(f"{media_id}|{version_key(media_file)}", []).append(media_file)
        else:
            remaining.append(media_file)
    return media_id_groups, remaining


def _apply_media_id_groups(scanner: Any, media_id_groups: dict[str, List[Any]], groups: List[Any]) -> None:
    for _media_id, group_files in media_id_groups.items():
        if len(group_files) >= 2:
            groups.append(create_duplicate_group(scanner, group_files, match_type="media_id", is_exact_duplicate=False))


def _split_similarity_groups(files: List[Any]) -> dict[str, List[Any]]:
    """按 归一化标题|集号|年份 分组。同名不同年份是不同作品，不能合并；
    不同季目录里的「第01集」文件名相同，靠集号（含季号 / 所在目录）区分。
    无年份文件先暂存，最后兜底并入同名唯一年份组（仅当该标题只有一个年份，避免歧义归属）。"""
    similarity_groups: dict[str, List[Any]] = {}
    years_by_title: dict[str, set[str]] = {}
    pending_no_year: dict[str, List[Any]] = {}
    for media_file in files:
        normalized = _normalize_similarity_name(media_file)
        if not normalized:
            continue
        normalized = f"{normalized}|{episode_group_key(media_file)}"
        year = _extract_similarity_year(media_file)
        if year:
            similarity_groups.setdefault(f"{normalized}|{year}", []).append(media_file)
            years_by_title.setdefault(normalized, set()).add(year)
        else:
            pending_no_year.setdefault(normalized, []).append(media_file)

    for normalized, no_year_files in pending_no_year.items():
        years = years_by_title.get(normalized)
        if years and len(years) == 1:
            # 同名只有唯一年份：无年份文件很可能是同片，兜底并入。
            only_year = next(iter(years))
            similarity_groups[f"{normalized}|{only_year}"].extend(no_year_files)
        else:
            # 无同名年份组，或存在多个年份无法判定归属：无年份文件自成一组（同名无年份彼此仍可成重复）。
            similarity_groups.setdefault(f"{normalized}|", []).extend(no_year_files)
    return similarity_groups


def _apply_similarity_groups(scanner: Any, similarity_groups: dict[str, List[Any]], groups: List[Any]) -> None:
    for _normalized, group_files in similarity_groups.items():
        if len(group_files) >= 2:
            groups.append(create_duplicate_group(scanner, group_files, match_type="similarity", is_exact_duplicate=False))


async def _notify_grouping_progress(scanner: Any, task_id: str, progress_callback: Optional[Callable[[Any], None]]) -> None:
    await scanner._task_store.update_task(task_id, progress=90.0, current_path="分组完成")
    if progress_callback:
        task = await scanner._task_store.get_task(task_id)
        if task:
            try:
                progress_callback(task)
            except Exception:
                core.logger.warn(
                    "⚠️ 扫描进度通知已降级：grouping 阶段进度回调抛出异常，已忽略回调失败并继续扫描。建议检查上层订阅者实现。",
                    任务ID=task_id,
                    exc_info=True,
                )


async def group_duplicates(
    scanner: Any,
    task_id: str,
    files: List[Any],
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> List[Any]:
    del options
    if not files:
        return []

    groups: List[Any] = []
    sha1_groups, remaining_files = _split_sha1_groups(files)
    remaining_after_sha1 = _apply_sha1_groups(scanner, sha1_groups, remaining_files, groups)
    media_id_groups, still_remaining = _split_media_id_groups(remaining_after_sha1)
    _apply_media_id_groups(scanner, media_id_groups, groups)
    similarity_groups = _split_similarity_groups(still_remaining)
    _apply_similarity_groups(scanner, similarity_groups, groups)
    await _notify_grouping_progress(scanner, task_id, progress_callback)
    return groups
