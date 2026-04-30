# -*- coding: utf-8 -*-
"""Episode metrics and evidence level helpers for hint packs."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from ..batch_group import EpisodeFile


def collect_evidence_texts(items: List[Any], *, warn: Callable[..., None]) -> List[str]:
    """Collect unique, non-empty evidence strings in order."""
    evidence_texts: List[str] = []
    for item in items:
        try:
            text = str(item or "").strip()
        except (ValueError, TypeError, AttributeError) as e:
            warn(
                f"⚠️ 非关键异常已忽略：证据文本转换失败（已忽略） - _x={item}, 类型={type(item).__name__}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.hints_support._collect_evidence_texts.cast_text",
                reason="evidence_text_cast_failed",
            )
            text = ""
        if text and (text not in evidence_texts):
            evidence_texts.append(text)
    return evidence_texts


def derive_episode_metrics(
    *,
    evidence_texts: List[str],
    video_file_names: List[str],
    video_samples: List[str],
    video_files: List[dict],
    season_hint: Optional[int],
    hints_msg: List[str],
    best: Optional[Dict[str, Any]],
    tmdb_matcher: Any,
    infer_season_guess_from_texts: Callable[[List[str]], Any],
    has_explicit_season_marker: Callable[[List[str] | str], bool],
    extract_episode_set: Callable[[List[str]], tuple[Optional[int], list[int]]],
    standard_se_rate: Callable[[List[str]], float],
    dedup_by_episode: Callable[..., tuple[dict[int, EpisodeFile], list[EpisodeFile]]],
    warn: Callable[..., None],
) -> Dict[str, Any]:
    """Infer TV/season/episode evidence from filenames and texts."""
    season_guess = infer_season_guess_from_texts(evidence_texts)
    season_infer = season_guess.season
    try:
        tvish = any(tmdb_matcher.detect_tv_hint(x) for x in evidence_texts[:12])
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：TV 提示检测失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._derive_episode_metrics.detect_tv_hint",
            reason="tv_hint_detect_failed",
        )
        tvish = False

    season_hint_eff: Optional[int] = season_hint if season_hint is not None else season_infer
    explicit_season = bool(season_hint is not None) or has_explicit_season_marker(evidence_texts)

    ep_season_from_name, episode_set = extract_episode_set(list(video_file_names or []) + list(video_samples or []) + list(evidence_texts or []))
    episode_count = len(episode_set or [])
    if season_hint_eff is None and isinstance(ep_season_from_name, int) and ep_season_from_name > 0:
        season_hint_eff = int(ep_season_from_name)

    try:
        standard_rate = float(standard_se_rate(video_file_names or video_samples))
    except (ValueError, TypeError, AttributeError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：标准化率计算失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._derive_episode_metrics.standard_se_rate",
            reason="standard_rate_failed",
        )
        standard_rate = 0.0

    episode_best_files: List[dict] = []
    episode_dup_count = 0
    try:
        if video_files and (season_hint_eff is not None or episode_count >= 2):
            ep_files = [
                EpisodeFile(name=str(it.get("name") or ""), size=int(it.get("size") or 0))
                for it in (video_files or [])
                if isinstance(it, dict) and str(it.get("name") or "").strip()
            ]
            best_map, dups = dedup_by_episode(ep_files, season_hint=season_hint_eff)
            episode_best_files = [{"episode": int(e), "name": f.name, "size": int(f.size or 0)} for e, f in sorted(best_map.items(), key=lambda kv: kv[0])]
            episode_dup_count = int(len(dups))
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：质量去重失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._derive_episode_metrics.episode_quality_dedup",
            reason="episode_quality_dedup_failed",
        )
        episode_best_files = []
        episode_dup_count = 0

    try:
        paging = dict((best or {}).get("paging") or {}) if isinstance(best, dict) else {}
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：paging 字典提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._derive_episode_metrics.extract_paging",
            reason="paging_extract_failed",
        )
        paging = {}
    try:
        count_mismatch = bool(paging.get("count_mismatch"))
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：count_mismatch 提取失败（已忽略） - 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._derive_episode_metrics.extract_count_mismatch",
            reason="count_mismatch_extract_failed",
        )
        count_mismatch = False

    return {
        "season_infer": season_infer,
        "season_level": str(getattr(season_guess, "level", "none") or "none"),
        "season_source": str(getattr(season_guess, "source", "无") or "无"),
        "tvish": bool(tvish),
        "season_hint_eff": season_hint_eff,
        "explicit_season": bool(explicit_season),
        "episode_set": episode_set,
        "episode_count": int(episode_count),
        "standard_rate": float(standard_rate),
        "episode_best_files": episode_best_files,
        "episode_dup_count": int(episode_dup_count),
        "paging": paging,
        "count_mismatch": bool(count_mismatch),
        "has_msg_hints": bool(hints_msg),
    }


def determine_force_media_type(
    *,
    tvish: bool,
    explicit_season: bool,
    episode_count: int,
    vc_reliable: bool,
    video_count: int,
    clean_media_hint: Optional[str],
) -> Optional[str]:
    """Decide whether hints should force movie/tv media type."""
    force_mt: Optional[str] = "tv" if (tvish or explicit_season or episode_count >= 2) else ("tv" if (vc_reliable and video_count >= 6) else None)
    if clean_media_hint == "movie" and (not explicit_season) and episode_count < 2:
        force_mt = "movie"
    return force_mt


def compute_evidence_level(
    *,
    evidence_temp_unavailable: bool,
    video_samples: List[str],
    vc_reliable: bool,
    video_count: int,
    warn: Callable[..., None],
) -> tuple[int, str]:
    """Compute initial evidence level from available video evidence."""
    try:
        vsn = len(video_samples or [])
    except (ValueError, TypeError, AttributeError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：video_samples 长度计算失败（已忽略） - 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._compute_evidence_level.video_samples_len",
            reason="video_samples_len_failed",
        )
        vsn = 0

    if evidence_temp_unavailable:
        return 0, "L0:share_unavailable"
    if vsn >= 3 or (vc_reliable and video_count >= 6):
        return 3, "L3:multi_video_samples"
    if vsn >= 1:
        return 2, "L2:video_sample"
    return 1, "L1:title_only"


def maybe_promote_single_video_evidence(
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
    has_explicit_season_marker: Callable[[str], bool],
    warn: Callable[..., None],
) -> tuple[int, str]:
    """Promote title-only single-file evidence into L2 when constraints are strong enough."""
    try:
        if evidence_level != 1 or (not vc_reliable) or int(video_count or 0) != 1:
            return evidence_level, evidence_level_desc

        fname = str(filename or "").strip().lower()
        is_video = bool(fname and re.search(r"\.(mp4|mkv|avi|mov|wmv|flv|webm|m4v|ts|m2ts|rmvb)$", fname))
        year_eff = q_year or clean_year
        if year_eff is None and fname:
            m = re.search(r"\b(19\d{2}|20\d{2})\b", fname)
            if m:
                try:
                    year_eff = int(m.group(1))
                except Exception:
                    warn(
                        "⚠️ 年份解析失败：已忽略该年份线索并继续。建议：如需识别年份请确保文件名包含 1999/2024 等 4 位年份数字。",
                        site="share_resolver.hints_support._maybe_promote_single_video_evidence.parse_year",
                        reason="single_video_year_parse_failed",
                        exc_info=True,
                    )
                    year_eff = None

        has_season_in_fname = False
        try:
            has_season_in_fname = bool(has_explicit_season_marker([fname])) or bool(re.search(r"(?i)\bS\d{1,2}E\d{1,3}\b", fname))
        except Exception:
            warn(
                "⚠️ 季号标记检测失败：已按无季号处理并继续。建议：如频繁出现请检查 _has_explicit_season_marker 实现或输入字符串。",
                site="share_resolver.hints_support._maybe_promote_single_video_evidence.check_season_marker",
                reason="season_marker_check_failed",
                exc_info=True,
            )

        movieish = (
            str(force_mt or "").strip().lower() == "movie"
            or str(clean_media_hint or "").strip().lower() == "movie"
            or ((not tvish) and (not explicit_season) and int(episode_count or 0) < 2 and (not has_season_in_fname))
        )
        if is_video and str(clean_title or "").strip() and float(clean_conf or 0.0) >= 0.9 and isinstance(year_eff, int) and bool(movieish):
            return 2, "L2:single_video"
    except Exception:
        warn(
            "⚠️ 非关键异常已忽略：单文件证据等级提升失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._maybe_promote_single_video_evidence",
            reason="single_video_evidence_promote_failed",
            exc_info=True,
        )

    return evidence_level, evidence_level_desc
