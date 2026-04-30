# -*- coding: utf-8 -*-
"""Share evidence extraction helpers for hint packs."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional


def collect_best_evidence(
    *,
    best: Optional[Dict[str, Any]],
    hints_main: List[str],
    hints_extra: List[str],
    append_valid_hint: Callable[[List[str], str], None],
    is_garbage_hint: Callable[[str], bool],
    warn: Callable[..., None],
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
    state["video_count"] = parse_best_video_count(b, warn=warn)
    state["vc_reliable"] = (not state["best_fallback"]) and (state["video_count_scope"] in {"root", "folder"}) and (state["video_count"] > 0)
    state["dir_path"] = extract_dir_path(b)

    has_cjk_share_title = share_title_has_cjk(state["share_title"], warn=warn)
    append_best_primary_hints(
        hints_main=hints_main,
        share_title=state["share_title"],
        filename=state["filename"],
        hint_name=state["hint_name"],
        has_cjk_share_title=has_cjk_share_title,
        append_valid_hint=append_valid_hint,
    )
    state["video_samples"] = collect_best_video_samples(
        b=b,
        filename=state["filename"],
        hint_name=state["hint_name"],
        hints_extra=hints_extra,
        append_valid_hint=append_valid_hint,
        is_garbage_hint=is_garbage_hint,
        warn=warn,
    )
    state["video_files"], state["video_file_names"] = collect_best_video_files(b, warn=warn)
    append_best_dir_hint(
        hints_main=hints_main,
        share_title=state["share_title"],
        dir_path=state["dir_path"],
        has_cjk_share_title=has_cjk_share_title,
        append_valid_hint=append_valid_hint,
        is_garbage_hint=is_garbage_hint,
    )
    return state


def parse_best_video_count(best_payload: Dict[str, Any], *, warn: Callable[..., None]) -> int:
    """Parse video_count from best payload with safe fallback."""
    try:
        return int(best_payload.get("video_count") or 0)
    except (ValueError, TypeError) as e:
        warn(
            "⚠️ video_count 解析失败：字段不是整数，已按 0 处理，不影响后续流程。无需操作。",
            site="share_resolver.hints_support._parse_best_video_count",
            reason="video_count_parse_failed",
            原始值=best_payload.get("video_count"),
            类型=type(best_payload.get("video_count")).__name__,
            原因=type(e).__name__,
        )
        return 0


def extract_dir_path(best_payload: Dict[str, Any]) -> List[str]:
    """Extract normalized dir_path list from best payload."""
    dp = best_payload.get("dir_path")
    if isinstance(dp, list):
        return [x for x in dp if isinstance(x, str) and x.strip()]
    return []


def share_title_has_cjk(share_title: str, *, warn: Callable[..., None]) -> bool:
    """Detect whether share_title contains CJK characters."""
    try:
        return bool(share_title and re.search(r"[一-鿿]", share_title))
    except (ValueError, TypeError, AttributeError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：CJK 检测失败（已忽略） - share_title={share_title}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._share_title_has_cjk",
            reason="share_title_cjk_detect_failed",
        )
        return False


def append_best_primary_hints(
    *,
    hints_main: List[str],
    share_title: str,
    filename: str,
    hint_name: str,
    has_cjk_share_title: bool,
    append_valid_hint: Callable[[List[str], str], None],
) -> None:
    """Append high-priority title hints from best evidence."""
    if has_cjk_share_title:
        append_valid_hint(hints_main, share_title)
    append_valid_hint(hints_main, filename)
    append_valid_hint(hints_main, hint_name)


def collect_best_video_samples(
    *,
    b: Dict[str, Any],
    filename: str,
    hint_name: str,
    hints_extra: List[str],
    append_valid_hint: Callable[[List[str], str], None],
    is_garbage_hint: Callable[[str], bool],
    warn: Callable[..., None],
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
                if not nm2 or nm2 in {filename, hint_name} or is_garbage_hint(nm2):
                    continue
                append_valid_hint(hints_extra, nm2)
                video_samples.append(nm2)
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：video_samples 收集失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._collect_best_video_samples",
            reason="video_samples_collect_failed",
        )
    return video_samples


def collect_best_video_files(
    best_payload: Dict[str, Any],
    *,
    warn: Callable[..., None],
) -> tuple[List[dict[str, Any]], List[str]]:
    """Collect detailed video file list plus plain filename list."""
    video_files: List[dict[str, Any]] = []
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
                        warn(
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
        warn(
            f"⚠️ 非关键异常已忽略：video_files 收集失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._collect_best_video_files",
            reason="video_files_collect_failed",
        )
    return video_files, video_file_names


def append_best_dir_hint(
    *,
    hints_main: List[str],
    share_title: str,
    dir_path: List[str],
    has_cjk_share_title: bool,
    append_valid_hint: Callable[[List[str], str], None],
    is_garbage_hint: Callable[[str], bool],
) -> None:
    """Append fallback share title and best directory hint."""
    if not has_cjk_share_title:
        append_valid_hint(hints_main, share_title)

    dir_candidates: List[str] = []
    for dn in dir_path[:8]:
        low = dn.lower()
        if low in {"bdmv", "stream", "playlist", "menu", "menus", "extras", "extra"} or is_garbage_hint(dn):
            continue
        dir_candidates.append(dn)
    if dir_candidates:
        dir_candidates.sort(key=lambda x: len(x), reverse=True)
        append_valid_hint(hints_main, dir_candidates[0])
