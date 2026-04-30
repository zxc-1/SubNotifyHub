# -*- coding: utf-8 -*-
"""Canonical helper owner for hint pack construction."""

from __future__ import annotations

import re
from dataclasses import asdict
from importlib import import_module
from typing import Any, Dict, List, Optional

from core.exceptions import build_degraded_context
from core.logging import get_biz_logger_adapter

from ..batch_group import dedup_by_episode, standard_se_rate
from ..ports_access import tmdb
from . import hints_episode_metrics as hints_episode_metrics
from . import hints_message_state as hints_message_state
from . import hints_query_resolution as hints_query_resolution
from . import hints_share_evidence as hints_share_evidence
from .hints_validation import _is_garbage_hint, clean_hints

biz = get_biz_logger_adapter(__name__)
logger = get_biz_logger_adapter(__name__)


def _warn_hints_support(
    message: str,
    *,
    site: str,
    reason: str,
    exc_info: Any = False,
    adapter: Any | None = None,
    **kwargs: Any,
) -> None:
    payload = {
        "site": site,
        "reason": reason,
        "degraded": asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="share_resolver.hints_support.warn_once",
                impact_scope="share_resolver_pre_resolve",
            )
        ),
        **kwargs,
    }
    if adapter is not None and adapter is not logger:
        adapter.warn_once(
            message,
            key=f"share_resolver.hints_support:{reason}",
            exc_info=exc_info,
            **payload,
        )
        return
    logger.warn_once(
        message,
        key=f"share_resolver.hints_support:{reason}",
        exc_info=exc_info,
        **payload,
    )


def _tmdb_lookup_module():
    return import_module("application.usecases.share_resolver.tmdb_lookup")


class _LocalHintTmdbMatcher:
    YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")
    TV_HINT_RE = re.compile(r"(?i)(?:\bS\d{1,2}(?:E\d{1,3}|P\d{1,3})\b|\bSeason\s*\d+\b|\bE\d{1,3}\b|第\s*\d+\s*季|全\d+集|合集)")
    _TRIM_RE = re.compile(r"^[^0-9A-Za-z\u4e00-\u9fff]+|[^0-9A-Za-z\u4e00-\u9fff]+$")

    def parse_title_year_from_filename(self, name: str) -> tuple[str, Optional[int], None]:
        text = str(name or "").strip()
        if not text:
            return "", None, None
        text = re.split(r"[\\/]", text)[-1]
        text = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", text)
        text = re.sub(r"[._]+", " ", text)
        text = re.sub(r"\s+", " ", text).strip()

        year_match = self.YEAR_RE.search(text)
        year = int(year_match.group(1)) if year_match else None
        title_part = text[: year_match.start()] if year_match else text
        title_part = re.sub(r"[\(\[\{]\s*$", "", title_part).strip()
        title_part = self._TRIM_RE.sub("", title_part).strip()
        return title_part, year, None

    def detect_tv_hint(self, name: str) -> bool:
        return bool(self.TV_HINT_RE.search(str(name or "")))


def _append_valid_hint(target: List[str], value: str) -> None:
    """Append a hint only when it is non-empty and non-garbage."""
    text = str(value or "").strip()
    if text and (not _is_garbage_hint(text)):
        target.append(text)


def _get_tmdb_matcher(tmdb_factory: Any | None = None):
    factory = tmdb_factory or tmdb
    factory_error: Exception | None = None
    try:
        return factory()
    except Exception as exc:
        factory_error = exc

    try:
        return _tmdb_lookup_module().tmdb()
    except Exception as exc:
        _warn_hints_support(
            "hint pack TMDB matcher 不可用，已降级到本地轻量 matcher；不会影响 clean-title / TV hint 主路径。",
            site="share_resolver.hints_support._get_tmdb_matcher",
            reason="tmdb_matcher_fallback",
            factory_error=(type(factory_error).__name__ if factory_error is not None else None),
            legacy_error=type(exc).__name__,
        )
        return _LocalHintTmdbMatcher()


def _extract_message_state(
    *,
    share_url: str,
    hint_text: Optional[str],
    hint_text_raw: Optional[str],
) -> Dict[str, Any]:
    """Collect message hints and high-confidence clean title extraction."""
    return hints_message_state.extract_message_state(
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        append_valid_hint=_append_valid_hint,
        warn_adapter=biz,
    )


def _collect_best_evidence(
    *,
    best: Optional[Dict[str, Any]],
    hints_main: List[str],
    hints_extra: List[str],
) -> Dict[str, Any]:
    """Extract and normalize share evidence returned by 115 best-video probing."""
    return hints_share_evidence.collect_best_evidence(
        best=best,
        hints_main=hints_main,
        hints_extra=hints_extra,
        append_valid_hint=_append_valid_hint,
        is_garbage_hint=_is_garbage_hint,
        warn=_warn_hints_support,
    )


def _parse_best_video_count(best_payload: Dict[str, Any]) -> int:
    """Parse video_count from best payload with safe fallback."""
    return hints_share_evidence.parse_best_video_count(best_payload, warn=_warn_hints_support)


def _extract_dir_path(best_payload: Dict[str, Any]) -> List[str]:
    """Extract normalized dir_path list from best payload."""
    return hints_share_evidence.extract_dir_path(best_payload)


def _share_title_has_cjk(share_title: str) -> bool:
    """Detect whether share_title contains CJK characters."""
    return hints_share_evidence.share_title_has_cjk(share_title, warn=_warn_hints_support)


def _append_best_primary_hints(
    *,
    hints_main: List[str],
    share_title: str,
    filename: str,
    hint_name: str,
    has_cjk_share_title: bool,
) -> None:
    """Append high-priority title hints from best evidence."""
    hints_share_evidence.append_best_primary_hints(
        hints_main=hints_main,
        share_title=share_title,
        filename=filename,
        hint_name=hint_name,
        has_cjk_share_title=has_cjk_share_title,
        append_valid_hint=_append_valid_hint,
    )


def _collect_best_video_samples(
    *,
    b: Dict[str, Any],
    filename: str,
    hint_name: str,
    hints_extra: List[str],
) -> List[str]:
    """Collect sample filenames from best payload."""
    return hints_share_evidence.collect_best_video_samples(
        b=b,
        filename=filename,
        hint_name=hint_name,
        hints_extra=hints_extra,
        append_valid_hint=_append_valid_hint,
        is_garbage_hint=_is_garbage_hint,
        warn=_warn_hints_support,
    )


def _collect_best_video_files(
    best_payload: Dict[str, Any],
) -> tuple[List[dict], List[str]]:
    """Collect detailed video file list plus plain filename list."""
    return hints_share_evidence.collect_best_video_files(best_payload, warn=_warn_hints_support)


def _append_best_dir_hint(
    *,
    hints_main: List[str],
    share_title: str,
    dir_path: List[str],
    has_cjk_share_title: bool,
) -> None:
    """Append fallback share title and best directory hint."""
    hints_share_evidence.append_best_dir_hint(
        hints_main=hints_main,
        share_title=share_title,
        dir_path=dir_path,
        has_cjk_share_title=has_cjk_share_title,
        append_valid_hint=_append_valid_hint,
        is_garbage_hint=_is_garbage_hint,
    )


def _pick_best_title_year(
    *,
    sources: List[str],
    share_title: str,
    clean_title: str,
    tmdb_matcher: Any,
) -> tuple[str, Optional[int]]:
    """Choose the best title/year pair from available evidence sources."""
    from ..scoring import _title_quality_score

    return hints_query_resolution.pick_best_title_year(
        sources=sources,
        share_title=share_title,
        clean_title=clean_title,
        tmdb_matcher=tmdb_matcher,
        title_quality_score=_title_quality_score,
        warn=_warn_hints_support,
    )


def _derive_batch_title(
    video_file_names: List[str],
    tmdb_matcher: Any,
) -> str:
    """Derive a stable common title from a batch of filenames."""
    return hints_query_resolution.derive_batch_title(
        video_file_names,
        tmdb_matcher,
        warn=_warn_hints_support,
        warn_adapter=biz,
    )


def _rescue_year_from_texts(texts: List[str]) -> Optional[int]:
    """Pick a plausible year from raw evidence texts when parser missed it."""
    return hints_query_resolution.rescue_year_from_texts(texts, warn=_warn_hints_support)


def _resolve_query_title_year(
    *,
    clean_title: str,
    clean_year: Optional[int],
    share_title: str,
    filename: str,
    hint_name: str,
    dir_path: List[str],
    hints2: List[str],
    hint_text: Optional[str],
    share_url: str,
    video_file_names: List[str],
    tmdb_matcher: Any,
) -> tuple[str, str, Optional[int]]:
    """Resolve batch title plus the best query title/year pair."""
    from ..scoring import _title_quality_score

    return hints_query_resolution.resolve_query_title_year(
        clean_title=clean_title,
        clean_year=clean_year,
        share_title=share_title,
        filename=filename,
        hint_name=hint_name,
        dir_path=dir_path,
        hints2=hints2,
        hint_text=hint_text,
        share_url=share_url,
        video_file_names=video_file_names,
        tmdb_matcher=tmdb_matcher,
        title_quality_score=_title_quality_score,
        warn=_warn_hints_support,
        warn_adapter=biz,
    )


def _collect_evidence_texts(items: List[Any]) -> List[str]:
    """Collect unique, non-empty evidence strings in order."""
    return hints_episode_metrics.collect_evidence_texts(items, warn=_warn_hints_support)


def _derive_episode_metrics(
    *,
    evidence_texts: List[str],
    video_file_names: List[str],
    video_samples: List[str],
    video_files: List[dict],
    season_hint: Optional[int],
    hints_msg: List[str],
    best: Optional[Dict[str, Any]],
    tmdb_matcher: Any,
) -> Dict[str, Any]:
    """Infer TV/season/episode evidence from filenames and texts."""
    from ..season import _has_explicit_season_marker, _infer_season_guess_from_texts
    from .hints_episode import _extract_episode_set

    return hints_episode_metrics.derive_episode_metrics(
        evidence_texts=evidence_texts,
        video_file_names=video_file_names,
        video_samples=video_samples,
        video_files=video_files,
        season_hint=season_hint,
        hints_msg=hints_msg,
        best=best,
        tmdb_matcher=tmdb_matcher,
        infer_season_guess_from_texts=_infer_season_guess_from_texts,
        has_explicit_season_marker=_has_explicit_season_marker,
        extract_episode_set=_extract_episode_set,
        standard_se_rate=standard_se_rate,
        dedup_by_episode=dedup_by_episode,
        warn=_warn_hints_support,
    )


def _determine_force_media_type(
    *,
    tvish: bool,
    explicit_season: bool,
    episode_count: int,
    vc_reliable: bool,
    video_count: int,
    clean_media_hint: Optional[str],
) -> Optional[str]:
    """Decide whether hints should force movie/tv media type."""
    return hints_episode_metrics.determine_force_media_type(
        tvish=tvish,
        explicit_season=explicit_season,
        episode_count=episode_count,
        vc_reliable=vc_reliable,
        video_count=video_count,
        clean_media_hint=clean_media_hint,
    )


def _compute_evidence_level(
    *,
    evidence_temp_unavailable: bool,
    video_samples: List[str],
    vc_reliable: bool,
    video_count: int,
) -> tuple[int, str]:
    """Compute initial evidence level from available video evidence."""
    return hints_episode_metrics.compute_evidence_level(
        evidence_temp_unavailable=evidence_temp_unavailable,
        video_samples=video_samples,
        vc_reliable=vc_reliable,
        video_count=video_count,
        warn=_warn_hints_support,
    )


def _maybe_promote_single_video_evidence(
    *,
    evidence_level: int,
    evidence_level_desc: str,
    vc_reliable: bool,
    video_count: int,
    filename: str,
    q_year: Optional[int],
    clean_year: Optional[int],
    force_mt: Optional[str],
    clean_media_hint: Optional[str],
    tvish: bool,
    explicit_season: bool,
    episode_count: int,
    clean_title: str,
    clean_conf: float,
) -> tuple[int, str]:
    """Promote title-only single-file evidence into L2 when constraints are strong enough."""
    from ..season import _has_explicit_season_marker

    return hints_episode_metrics.maybe_promote_single_video_evidence(
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
        vc_reliable=vc_reliable,
        video_count=video_count,
        filename=filename,
        q_year=q_year,
        clean_year=clean_year,
        force_mt=force_mt,
        clean_media_hint=clean_media_hint,
        tvish=tvish,
        explicit_season=explicit_season,
        episode_count=episode_count,
        clean_title=clean_title,
        clean_conf=clean_conf,
        has_explicit_season_marker=_has_explicit_season_marker,
        warn=_warn_hints_support,
    )


def _downgrade_evidence_for_count_mismatch(
    *,
    count_mismatch: bool,
    evidence_level: int,
    evidence_level_desc: str,
) -> tuple[int, str]:
    """Downgrade evidence level when episode count evidence conflicts."""
    if count_mismatch and evidence_level >= 2:
        previous_level = evidence_level
        evidence_level = max(1, evidence_level - 1)
        if evidence_level != previous_level:
            evidence_level_desc = re.sub(r"^L\d+:", f"L{evidence_level}:", str(evidence_level_desc), count=1)
        evidence_level_desc = f"{evidence_level_desc}:count_mismatch"
    return evidence_level, evidence_level_desc


def _extract_subtitle_group_info(evidence_texts: List[str]) -> tuple[List[Any], List[str], float]:
    """Extract subtitle group evidence from current texts."""
    from .hints_subtitle import extract_all_subtitle_groups, get_subtitle_group_quality_score

    try:
        subtitle_groups = extract_all_subtitle_groups(evidence_texts)
        subtitle_group_names = [g.name for g in subtitle_groups]
        subtitle_group_quality = max(get_subtitle_group_quality_score(g) for g in subtitle_groups) if subtitle_groups else 0.0
        return subtitle_groups, subtitle_group_names, float(subtitle_group_quality)
    except (ValueError, TypeError, AttributeError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：字幕组检测失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._extract_subtitle_group_info",
            reason="subtitle_group_detect_failed",
        )
        return [], [], 0.0


def _build_hint_pack_impl(
    *,
    share_url: str,
    hint_text: Optional[str],
    hint_text_raw: Optional[str] = None,
    season_hint: Optional[int],
    best: Optional[Dict[str, Any]],
    evidence_temp_unavailable: bool = False,
    evidence_weak: bool = False,
    tmdb_factory: Any | None = None,
) -> Dict[str, Any]:
    """Build a structured hint pack from message + share evidence.

    Returns a dict that contains:
      - hints_main/hints_msg/hints_extra
      - hints2: cleaned unique hints (order-preserved)
      - q_title/q_year: best-effort parsed title/year
      - evidence_texts, season_infer, tvish, season_hint_eff
      - share evidence fields: share_title/filename/hint_name/dir_path/video_samples/video_count/vc_reliable

    This is the canonical helper implementation consumed by facade wrappers.
    """
    m = _get_tmdb_matcher(tmdb_factory=tmdb_factory)
    message_state = _extract_message_state(
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
    )
    hints_main = message_state["hints_main"]
    hints_msg = message_state["hints_msg"]
    hints_extra = message_state["hints_extra"]

    evidence_state = _collect_best_evidence(
        best=best,
        hints_main=hints_main,
        hints_extra=hints_extra,
    )

    hints = hints_main + hints_msg + hints_extra
    hints2 = clean_hints(hints, max_items=24)
    batch_title, q_title, q_year = _resolve_query_title_year(
        clean_title=message_state["clean_title"],
        clean_year=message_state["clean_year"],
        share_title=evidence_state["share_title"],
        filename=evidence_state["filename"],
        hint_name=evidence_state["hint_name"],
        dir_path=evidence_state["dir_path"],
        hints2=hints2,
        hint_text=hint_text,
        share_url=share_url,
        video_file_names=evidence_state["video_file_names"],
        tmdb_matcher=m,
    )

    evidence_texts = _collect_evidence_texts(
        [
            evidence_state["filename"],
            evidence_state["hint_name"],
            evidence_state["share_title"],
            *(evidence_state["dir_path"] or []),
            *(evidence_state["video_file_names"] or []),
            *(evidence_state["video_samples"] or []),
            *(hints_msg or []),
        ]
    )
    episode_state = _derive_episode_metrics(
        evidence_texts=evidence_texts,
        video_file_names=evidence_state["video_file_names"],
        video_samples=evidence_state["video_samples"],
        video_files=evidence_state["video_files"],
        season_hint=season_hint,
        hints_msg=hints_msg,
        best=best,
        tmdb_matcher=m,
    )
    force_mt = _determine_force_media_type(
        tvish=episode_state["tvish"],
        explicit_season=episode_state["explicit_season"],
        episode_count=episode_state["episode_count"],
        vc_reliable=evidence_state["vc_reliable"],
        video_count=evidence_state["video_count"],
        clean_media_hint=message_state["clean_media_hint"],
    )
    evidence_level, evidence_level_desc = _compute_evidence_level(
        evidence_temp_unavailable=evidence_temp_unavailable,
        video_samples=evidence_state["video_samples"],
        vc_reliable=evidence_state["vc_reliable"],
        video_count=evidence_state["video_count"],
    )
    evidence_level, evidence_level_desc = _maybe_promote_single_video_evidence(
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
        vc_reliable=evidence_state["vc_reliable"],
        video_count=evidence_state["video_count"],
        filename=evidence_state["filename"],
        q_year=q_year,
        clean_year=message_state["clean_year"],
        force_mt=force_mt,
        clean_media_hint=message_state["clean_media_hint"],
        tvish=episode_state["tvish"],
        explicit_season=episode_state["explicit_season"],
        episode_count=episode_state["episode_count"],
        clean_title=message_state["clean_title"],
        clean_conf=message_state["clean_conf"],
    )
    evidence_level, evidence_level_desc = _downgrade_evidence_for_count_mismatch(
        count_mismatch=episode_state["count_mismatch"],
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
    )

    subtitle_groups, subtitle_group_names, subtitle_group_quality = _extract_subtitle_group_info(evidence_texts)

    return {
        "hints_main": hints_main,
        "hints_msg": hints_msg,
        "hints_extra": hints_extra,
        "hints2": hints2,
        "q_title": q_title,
        "q_year": q_year,
        "evidence_texts": evidence_texts,
        "season_infer": episode_state["season_infer"],
        "season_level": episode_state["season_level"],
        "season_source": episode_state["season_source"],
        "tvish": episode_state["tvish"],
        "season_hint_eff": episode_state["season_hint_eff"],
        "episode_set": episode_state["episode_set"],
        "episode_count": int(episode_state["episode_count"]),
        "standard_rate": float(episode_state["standard_rate"]),
        "batch_title": str(batch_title or ""),
        "episode_best_files": episode_state["episode_best_files"],
        "episode_dup_count": int(episode_state["episode_dup_count"]),
        "count_mismatch": bool(episode_state["count_mismatch"]),
        "paging": episode_state["paging"],
        "has_msg_hints": episode_state["has_msg_hints"],
        "force_mt": force_mt,
        "share_title": evidence_state["share_title"],
        "filename": evidence_state["filename"],
        "hint_name": evidence_state["hint_name"],
        "dir_path": evidence_state["dir_path"],
        "video_samples": evidence_state["video_samples"],
        "video_count": evidence_state["video_count"],
        "video_files": evidence_state["video_files"],
        "vc_reliable": evidence_state["vc_reliable"],
        "evidence_temp_unavailable": bool(evidence_temp_unavailable),
        "evidence_weak": bool(evidence_weak),
        "evidence_level": int(evidence_level),
        "evidence_level_desc": str(evidence_level_desc),
        # Subtitle group info (Requirement 5)
        "subtitle_groups": subtitle_groups,
        "subtitle_group_names": subtitle_group_names,
        "subtitle_group_quality": float(subtitle_group_quality),
        # Clean message extraction (for logs/debug)
        "clean_title": message_state["clean_title"],
        "clean_year": message_state["clean_year"],
        "clean_conf": float(message_state["clean_conf"]),
        "clean_media_hint": message_state["clean_media_hint"],
        "clean_source_line": message_state["clean_source_line"],
        "clean_dropped_lines": int(message_state["clean_dropped_lines"]),
    }
