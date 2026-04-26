# -*- coding: utf-8 -*-
"""Canonical helper owner for hint pack construction."""

from __future__ import annotations

import datetime
import re
from dataclasses import asdict
from importlib import import_module
from typing import Any, Dict, List, Optional

from core.exceptions import build_degraded_context
from core.logging import get_biz_logger_adapter

from ..batch_group import EpisodeFile, dedup_by_episode, standard_se_rate
from ..ports_access import tmdb
from .hints_clean_title import extract_clean_title_year_from_message
from .hints_extraction import _extract_share_fragment_hint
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
    hints_main: List[str] = []
    hints_msg: List[str] = []
    hints_extra: List[str] = []

    clean_title = ""
    clean_year: Optional[int] = None
    clean_conf = 0.0
    clean_media_hint: Optional[str] = None
    clean_source_line = ""
    clean_dropped_lines = 0

    share_url = (share_url or "").strip()
    if isinstance(hint_text, str) and hint_text.strip():
        hints_msg.append(hint_text.strip())

    clean_src = None
    if isinstance(hint_text_raw, str) and hint_text_raw.strip():
        clean_src = hint_text_raw
    elif isinstance(hint_text, str) and hint_text.strip():
        clean_src = hint_text

    if isinstance(clean_src, str) and clean_src.strip():
        try:
            ct = extract_clean_title_year_from_message(clean_src)
        except Exception as e:
            biz.warn(
                "清洗标题/年份提取异常：已降级为普通提示（不影响主流程）。",
                error_type=type(e).__name__,
                source=("hint_text_raw" if (hint_text_raw and hint_text_raw.strip()) else "hint_text"),
                sample=str(clean_src or "")[:120],
                exc_info=True,
            )
            ct = None
        if ct is not None and ct.title:
            clean_title = str(ct.title)
            clean_year = int(ct.year) if ct.year is not None else None
            clean_conf = float(ct.conf)
            clean_media_hint = ct.media_hint
            clean_source_line = str(ct.source_line or "")
            clean_dropped_lines = int(ct.dropped_lines or 0)
            yy = f" ({clean_year})" if clean_year is not None else ""
            clean_hint = f"{clean_title}{yy}".strip()
            _append_valid_hint(hints_main, clean_hint)
            if hints_main:
                hints_main.insert(0, hints_main.pop())

    frag_hint = _extract_share_fragment_hint(share_url)
    if frag_hint:
        hints_msg.append(frag_hint)

    return {
        "hints_main": hints_main,
        "hints_msg": hints_msg,
        "hints_extra": hints_extra,
        "clean_title": clean_title,
        "clean_year": clean_year,
        "clean_conf": float(clean_conf),
        "clean_media_hint": clean_media_hint,
        "clean_source_line": clean_source_line,
        "clean_dropped_lines": int(clean_dropped_lines),
    }


def _collect_best_evidence(
    *,
    best: Optional[Dict[str, Any]],
    hints_main: List[str],
    hints_extra: List[str],
) -> Dict[str, Any]:
    """Extract and normalize share evidence returned by 115 best-video probing."""
    state = {
        "filename": "",
        "hint_name": "",
        "share_title": "",
        "dir_path": [],
        "video_samples": [],
        "video_files": [],
        "video_file_names": [],
        "video_count": 0,
        "video_count_scope": "unknown",
        "best_fallback": False,
        "vc_reliable": False,
    }

    b = best if isinstance(best, dict) else {}
    if not (b and bool(b.get("ok"))):
        return state

    state["filename"] = str(b.get("filename") or "").strip()
    state["hint_name"] = str(b.get("hint_name") or "").strip()
    state["share_title"] = str(b.get("share_title") or "").strip()
    state["best_fallback"] = bool(b.get("fallback"))
    state["video_count_scope"] = str(b.get("video_count_scope") or "unknown")
    state["video_count"] = _parse_best_video_count(b)
    state["vc_reliable"] = (not state["best_fallback"]) and (state["video_count_scope"] in {"root", "folder"}) and (state["video_count"] > 0)
    state["dir_path"] = _extract_dir_path(b)

    has_cjk_share_title = _share_title_has_cjk(state["share_title"])
    _append_best_primary_hints(
        hints_main=hints_main,
        share_title=state["share_title"],
        filename=state["filename"],
        hint_name=state["hint_name"],
        has_cjk_share_title=has_cjk_share_title,
    )
    state["video_samples"] = _collect_best_video_samples(
        b=b,
        filename=state["filename"],
        hint_name=state["hint_name"],
        hints_extra=hints_extra,
    )
    state["video_files"], state["video_file_names"] = _collect_best_video_files(b)
    _append_best_dir_hint(
        hints_main=hints_main,
        share_title=state["share_title"],
        dir_path=state["dir_path"],
        has_cjk_share_title=has_cjk_share_title,
    )
    return state


def _parse_best_video_count(best_payload: Dict[str, Any]) -> int:
    """Parse video_count from best payload with safe fallback."""
    try:
        return int(best_payload.get("video_count") or 0)
    except (ValueError, TypeError) as e:
        _warn_hints_support(
            "⚠️ video_count 解析失败：字段不是整数，已按 0 处理，不影响后续流程。无需操作。",
            site="share_resolver.hints_support._parse_best_video_count",
            reason="video_count_parse_failed",
            原始值=best_payload.get("video_count"),
            类型=type(best_payload.get("video_count")).__name__,
            原因=type(e).__name__,
        )
        return 0


def _extract_dir_path(best_payload: Dict[str, Any]) -> List[str]:
    """Extract normalized dir_path list from best payload."""
    dp = best_payload.get("dir_path")
    if isinstance(dp, list):
        return [x for x in dp if isinstance(x, str) and x.strip()]
    return []


def _share_title_has_cjk(share_title: str) -> bool:
    """Detect whether share_title contains CJK characters."""
    try:
        return bool(share_title and re.search(r"[一-鿿]", share_title))
    except (ValueError, TypeError, AttributeError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：CJK 检测失败（已忽略） - share_title={share_title}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._share_title_has_cjk",
            reason="share_title_cjk_detect_failed",
        )
        return False


def _append_best_primary_hints(
    *,
    hints_main: List[str],
    share_title: str,
    filename: str,
    hint_name: str,
    has_cjk_share_title: bool,
) -> None:
    """Append high-priority title hints from best evidence."""
    if has_cjk_share_title:
        _append_valid_hint(hints_main, share_title)
    _append_valid_hint(hints_main, filename)
    _append_valid_hint(hints_main, hint_name)


def _collect_best_video_samples(
    *,
    b: Dict[str, Any],
    filename: str,
    hint_name: str,
    hints_extra: List[str],
) -> List[str]:
    """Collect sample filenames from best payload."""
    video_samples: List[str] = []
    try:
        vs = b.get("video_samples")
        if isinstance(vs, list) and vs:
            for nm in vs[:5]:
                if not isinstance(nm, str):
                    continue
                nm2 = nm.strip()
                if not nm2 or nm2 in {filename, hint_name} or _is_garbage_hint(nm2):
                    continue
                _append_valid_hint(hints_extra, nm2)
                video_samples.append(nm2)
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：video_samples 收集失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
            site="share_resolver.hints_support._collect_best_video_samples",
            reason="video_samples_collect_failed",
        )
    return video_samples


def _collect_best_video_files(
    best_payload: Dict[str, Any],
) -> tuple[List[dict], List[str]]:
    """Collect detailed video file list plus plain filename list."""
    video_files: List[dict] = []
    video_file_names: List[str] = []
    try:
        vfi = best_payload.get("video_files")
        if isinstance(vfi, list) and vfi:
            for it in vfi[:4000]:
                if isinstance(it, dict):
                    nm = str(it.get("name") or "").strip()
                    if not nm:
                        continue
                    try:
                        sz = int(it.get("size") or 0)
                    except Exception:
                        _warn_hints_support(
                            "⚠️ 视频文件大小解析失败：已按 0 处理。建议：可忽略；如需精确大小请检查 video_files.size 字段是否为整数/可转换字符串。",
                            site="share_resolver.hints_support._collect_best_video_files.video_size_parse",
                            reason="video_size_parse_failed",
                            exc_info=True,
                        )
                        sz = 0
                    video_files.append({"name": nm, "size": sz})
                    video_file_names.append(nm)
                elif isinstance(it, str):
                    nm = it.strip()
                    if nm:
                        video_file_names.append(nm)
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：video_files 收集失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
            site="share_resolver.hints_support._collect_best_video_files",
            reason="video_files_collect_failed",
        )
    return video_files, video_file_names


def _append_best_dir_hint(
    *,
    hints_main: List[str],
    share_title: str,
    dir_path: List[str],
    has_cjk_share_title: bool,
) -> None:
    """Append fallback share title and best directory hint."""
    if not has_cjk_share_title:
        _append_valid_hint(hints_main, share_title)

    dir_candidates: List[str] = []
    for dn in dir_path[:8]:
        low = dn.lower()
        if low in {"bdmv", "stream", "playlist", "menu", "menus", "extras", "extra"} or _is_garbage_hint(dn):
            continue
        dir_candidates.append(dn)
    if dir_candidates:
        dir_candidates.sort(key=lambda x: len(x), reverse=True)
        _append_valid_hint(hints_main, dir_candidates[0])


def _pick_best_title_year(
    *,
    sources: List[str],
    share_title: str,
    clean_title: str,
    tmdb_matcher: Any,
) -> tuple[str, Optional[int]]:
    """Choose the best title/year pair from available evidence sources."""
    from ..scoring import _title_quality_score

    best_t = ""
    best_y: Optional[int] = None
    best_sc = -1e9
    for s0 in sources:
        try:
            t0, y0, _s = tmdb_matcher.parse_title_year_from_filename(str(s0 or ""))
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            _warn_hints_support(
                f"⚠️ 非关键异常已忽略：标题年份解析失败（已忽略） - s0={s0}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.hints_support._pick_best_title_year.parse_title_year",
                reason="title_year_parse_failed",
            )
            continue
        if not t0:
            continue
        t0s = str(t0).strip()
        sc = _title_quality_score(t0s)
        try:
            if share_title and str(s0 or "").strip() == share_title:
                sc += 14.0
            if clean_title and str(s0 or "").strip().startswith(clean_title):
                sc += 18.0
        except (ValueError, TypeError, AttributeError) as e:
            _warn_hints_support(
                f"⚠️ 非关键异常已忽略：share_title 比较失败（已忽略） - s0={s0}, share_title={share_title}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.hints_support._pick_best_title_year.compare_share_title",
                reason="share_title_compare_failed",
            )
        if sc > best_sc:
            best_sc = sc
            best_t = t0s
            best_y = int(y0) if y0 is not None else None
    return best_t, best_y


def _derive_batch_title(
    video_file_names: List[str],
    tmdb_matcher: Any,
) -> str:
    """Derive a stable common title from a batch of filenames."""
    batch_title = ""
    try:
        if isinstance(video_file_names, list) and len(video_file_names) >= 2:
            t_cands = []
            for nm in video_file_names[:50]:
                try:
                    t0, _y0, _ = tmdb_matcher.parse_title_year_from_filename(str(nm or ""))
                except Exception:
                    _warn_hints_support(
                        "⚠️ 已忽略异常并继续执行：_pick_best_title_year 内部发生异常，已降级继续（不影响主流程）。"
                        "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
                        site="share_resolver.hints_support._derive_batch_title.parse_title_year",
                        reason="batch_title_parse_failed",
                        adapter=biz,
                        exc_info=True,
                    )
                    continue
                t0 = str(t0 or "").strip()
                if t0:
                    t_cands.append(t0)
            if t_cands:
                from collections import Counter

                batch_title = Counter(t_cands).most_common(1)[0][0]
    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：批量标题提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
            site="share_resolver.hints_support._derive_batch_title",
            reason="batch_title_derive_failed",
        )
    return batch_title


def _rescue_year_from_texts(texts: List[str]) -> Optional[int]:
    """Pick a plausible year from raw evidence texts when parser missed it."""
    try:
        yr_re = re.compile(r"(?:19\d{2}|20\d{2})")
        cands: List[int] = []
        for text in texts:
            if not text:
                continue
            for match in yr_re.findall(str(text)):
                try:
                    cands.append(int(match))
                except (ValueError, TypeError) as e:
                    _warn_hints_support(
                        f"⚠️ 非关键异常已忽略：年份候选提取失败（已忽略） - _m={match}, 原因={type(e).__name__}。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        site="share_resolver.hints_support._rescue_year_from_texts.year_candidate",
                        reason="year_candidate_parse_failed",
                    )
        if not cands:
            return None
        now = datetime.datetime.now().year
        from collections import Counter

        cnt = Counter(cands)
        return int(sorted(cnt.items(), key=lambda kv: (-kv[1], abs(kv[0] - now)))[0][0])
    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：年份选择失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
            site="share_resolver.hints_support._rescue_year_from_texts",
            reason="year_select_failed",
        )
        return None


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
    batch_title = _derive_batch_title(video_file_names, tmdb_matcher)
    sources = [
        *([f"{clean_title} ({clean_year})"] if (clean_title and clean_year is not None) else []),
        share_title,
        batch_title,
        filename,
        hint_name,
        *(dir_path or []),
        *(hints2 or []),
    ]
    q_title, q_year = _pick_best_title_year(
        sources=sources,
        share_title=share_title,
        clean_title=clean_title,
        tmdb_matcher=tmdb_matcher,
    )
    if q_year is None:
        q_year = _rescue_year_from_texts([filename, hint_name, share_title, hint_text, share_url, *(dir_path or []), *(hints2 or [])])
    return batch_title, q_title, q_year


def _collect_evidence_texts(items: List[Any]) -> List[str]:
    """Collect unique, non-empty evidence strings in order."""
    evidence_texts: List[str] = []
    for item in items:
        try:
            text = str(item or "").strip()
        except (ValueError, TypeError, AttributeError) as e:
            _warn_hints_support(
                f"⚠️ 非关键异常已忽略：证据文本转换失败（已忽略） - _x={item}, 类型={type(item).__name__}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.hints_support._collect_evidence_texts.cast_text",
                reason="evidence_text_cast_failed",
            )
            text = ""
        if text and (text not in evidence_texts):
            evidence_texts.append(text)
    return evidence_texts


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

    season_guess = _infer_season_guess_from_texts(evidence_texts)
    season_infer = season_guess.season
    try:
        tvish = any(tmdb_matcher.detect_tv_hint(x) for x in evidence_texts[:12])
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：TV 提示检测失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
            site="share_resolver.hints_support._derive_episode_metrics.detect_tv_hint",
            reason="tv_hint_detect_failed",
        )
        tvish = False

    season_hint_eff: Optional[int] = season_hint if season_hint is not None else season_infer
    explicit_season = bool(season_hint is not None) or _has_explicit_season_marker(evidence_texts)

    ep_season_from_name, episode_set = _extract_episode_set(list(video_file_names or []) + list(video_samples or []) + list(evidence_texts or []))
    episode_count = len(episode_set or [])
    if season_hint_eff is None and isinstance(ep_season_from_name, int) and ep_season_from_name > 0:
        season_hint_eff = int(ep_season_from_name)

    try:
        standard_rate = float(standard_se_rate(video_file_names or video_samples))
    except (ValueError, TypeError, AttributeError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：标准化率计算失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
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
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：质量去重失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
            site="share_resolver.hints_support._derive_episode_metrics.episode_quality_dedup",
            reason="episode_quality_dedup_failed",
        )
        episode_best_files = []
        episode_dup_count = 0

    try:
        paging = dict((best or {}).get("paging") or {}) if isinstance(best, dict) else {}
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：paging 字典提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
            site="share_resolver.hints_support._derive_episode_metrics.extract_paging",
            reason="paging_extract_failed",
        )
        paging = {}
    try:
        count_mismatch = bool(paging.get("count_mismatch"))
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        _warn_hints_support(
            f"⚠️ 非关键异常已忽略：count_mismatch 提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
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
    force_mt: Optional[str] = "tv" if (tvish or explicit_season or episode_count >= 2) else ("tv" if (vc_reliable and video_count >= 6) else None)
    if clean_media_hint == "movie" and (not explicit_season) and episode_count < 2:
        force_mt = "movie"
    return force_mt


def _compute_evidence_level(
    *,
    evidence_temp_unavailable: bool,
    video_samples: List[str],
    vc_reliable: bool,
    video_count: int,
) -> tuple[int, str]:
    """Compute initial evidence level from available video evidence."""
    try:
        vsn = len(video_samples or [])
    except (ValueError, TypeError, AttributeError) as e:
        _warn_hints_support(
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
                    _warn_hints_support(
                        "⚠️ 年份解析失败：已忽略该年份线索并继续。建议：如需识别年份请确保文件名包含 1999/2024 等 4 位年份数字。",
                        site="share_resolver.hints_support._maybe_promote_single_video_evidence.parse_year",
                        reason="single_video_year_parse_failed",
                        exc_info=True,
                    )
                    year_eff = None

        has_season_in_fname = False
        try:
            has_season_in_fname = bool(_has_explicit_season_marker(fname))
        except Exception:
            _warn_hints_support(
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
        _warn_hints_support(
            "⚠️ 非关键异常已忽略：单文件证据等级提升失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._maybe_promote_single_video_evidence",
            reason="single_video_evidence_promote_failed",
            exc_info=True,
        )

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
            f"⚠️ 非关键异常已忽略：字幕组检测失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            ,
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
    if episode_state["count_mismatch"] and evidence_level >= 2:
        evidence_level = max(1, evidence_level - 1)
        evidence_level_desc = f"{evidence_level_desc}:count_mismatch"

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
