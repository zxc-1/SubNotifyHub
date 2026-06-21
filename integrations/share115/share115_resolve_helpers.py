"""115 share BFS/resolve logic.

This module contains the async scanning routine that tries to find a representative
video from a share by traversing a limited number of folders.

It is intentionally separated from URL parsing (`share115_url`) and HTTP transport
(`share115_client`) to keep responsibilities clear and make testing easier.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

from core.cache import TTLCache
from core.logging import get_biz_logger
from core.suppress import safe_hash8
from ports.settings_provider import get_settings

from .share115_client import Share115Client
from .share115_extract import extract_share_files
from .share115_models import ShareFile
from .share115_select import count_video_files, is_bad_video_name, is_video_filename, pick_best_video_file

biz = get_biz_logger(__name__)

ResolvePayload = Dict[str, Any]
VideoFileDetail = Dict[str, Any]

__all__ = [
    "RESOLVE_CACHE",
    "biz",
    "cache_resolve_result",
    "compute_root_sig",
    "fallback_hint_result",
    "folder_result",
    "load_persistent_cache_hit",
    "log_root_snapshot",
    "maybe_heal_single_root_dir",
    "prioritize_root_dirs",
    "resolve_best_video_for_share",
    "resolve_best_video_for_share_impl",
    "resolve_cache_keys",
    "root_video_result",
    "run_bfs_scan",
    "snap_paged_files",
]


def _brief_raw_item(raw: Any) -> Any:
    """Keep only a small subset of keys for logging to avoid huge payloads."""
    if not isinstance(raw, dict):
        return raw
    keep = ("cid", "fid", "n", "name", "type", "size", "sha1", "pc", "pt", "u", "t", "m")
    return {k: raw.get(k) for k in keep if k in raw}


def _extract_claimed_count(payload: Dict[str, Any]) -> Optional[int]:
    """Best-effort extract total count from 115 payload."""

    def _non_negative_int(value: Any) -> Optional[int]:
        if value in (None, ""):
            return None
        try:
            iv = int(value)
        except (TypeError, ValueError):
            return None
        return iv if iv >= 0 else None

    try:
        root: Dict[str, Any] = payload or {}
        data = root.get("data")
        if not isinstance(data, dict):
            data = root
        for k in ("count", "total", "total_count", "file_count", "item_count"):
            iv = _non_negative_int(data.get(k))
            if iv is not None:
                return iv
        pg = data.get("page")
        if isinstance(pg, dict):
            for k in ("count", "total", "total_count"):
                iv = _non_negative_int(pg.get(k))
                if iv is not None:
                    return iv
    except (TypeError, AttributeError, KeyError) as e:
        biz.detail("提取声明数量失败", 错误=type(e).__name__)
    return None


def _bounded_snap_setting(
    *,
    setting_name: str,
    default: int,
    lower: int,
    upper: int,
    detail_message: str,
) -> int:
    """Read a bounded snap-related setting."""
    try:
        s = get_settings()
        value = int(getattr(s, setting_name, default) or default)
    except (TypeError, ValueError, AttributeError) as e:
        biz.detail(detail_message, 错误=type(e).__name__)
        value = default
    return max(lower, min(upper, int(value)))


def _snap_limits() -> tuple[int, int, int]:
    """Load all pagination guardrail settings for share snap."""
    return (
        _bounded_snap_setting(
            setting_name="SHARE115_SNAP_PAGE_LIMIT",
            default=200,
            lower=50,
            upper=1000,
            detail_message="获取分页限制失败",
        ),
        _bounded_snap_setting(
            setting_name="SHARE115_SNAP_MAX_PAGES",
            default=10,
            lower=1,
            upper=50,
            detail_message="获取最大页数失败",
        ),
        _bounded_snap_setting(
            setting_name="SHARE115_SNAP_MAX_ITEMS",
            default=4000,
            lower=200,
            upper=20000,
            detail_message="获取最大项数失败",
        ),
    )


def _merge_unique_share_files(
    files_all: list[ShareFile],
    seen_ids: set[str],
    files: list[ShareFile],
) -> None:
    """Append newly seen share files into the snap result list."""
    for share_file in files or []:
        try:
            fid = str(getattr(share_file, "file_id", "") or "")
        except Exception:
            fid = ""
        if not fid or fid in seen_ids:
            continue
        seen_ids.add(fid)
        files_all.append(share_file)


def _build_snap_paging(
    *,
    cid: int,
    limit: int,
    pages: int,
    claimed: Optional[int],
    files_all: list[ShareFile],
) -> Dict[str, Any]:
    """Build paging stats for snap results."""
    paging: Dict[str, Any] = {
        "cid": int(cid),
        "limit": int(limit),
        "pages": int(pages),
        "claimed_count": int(claimed) if claimed is not None else None,
        "items": int(len(files_all)),
    }
    try:
        paging["count_mismatch"] = bool(claimed is not None and int(claimed) > 0 and int(claimed) != int(len(files_all)))
    except Exception:
        paging["count_mismatch"] = False
    return paging


async def snap_paged_files(
    client: "Share115Client",
    *,
    share_code: str,
    receive_code: str | None,
    cid: int,
) -> tuple[Dict[str, Any], list[ShareFile], Dict[str, Any]]:
    """Snap a directory with pagination and basic consistency stats."""
    limit, max_pages, max_items = _snap_limits()

    payload0 = await client.snap(share_code=share_code, receive_code=receive_code, cid=cid, offset=0, limit=limit)
    claimed = _extract_claimed_count(payload0)

    files_all: list[ShareFile] = []
    seen_ids: set[str] = set()

    fs = extract_share_files(payload0)
    _merge_unique_share_files(files_all, seen_ids, fs)

    pages = 1
    offset = limit
    while pages < max_pages and len(fs) >= limit and len(files_all) < max_items:
        if claimed is not None and claimed >= 0 and offset >= claimed:
            break
        payload = await client.snap(share_code=share_code, receive_code=receive_code, cid=cid, offset=offset, limit=limit)
        fs = extract_share_files(payload)
        if not fs:
            break
        _merge_unique_share_files(files_all, seen_ids, fs)
        pages += 1
        if len(fs) < limit:
            break
        offset += limit

    return payload0, files_all, _build_snap_paging(cid=cid, limit=limit, pages=pages, claimed=claimed, files_all=files_all)


def _safe_text_for_log(text: str, *, max_len: int = 120) -> str:
    """Avoid leaking share titles/paths in INFO logs.

    - If SHARE115_LOG_SAMPLES is enabled, allow limited plaintext (truncated).
    - Otherwise, log only a stable short hash.
    """
    t = str(text or "").strip()
    if not t:
        return ""
    if _log_samples_enabled():
        return (t[: max_len - 1] + "…") if len(t) > max_len else t
    return f"sha1:{safe_hash8(t, default='00000000')}"


def _log_samples_enabled() -> bool:
    """Whether to allow limited plaintext samples in INFO logs."""
    try:
        s = get_settings()
        raw = getattr(s, "SHARE115_LOG_SAMPLES", False)
        if isinstance(raw, bool):
            return raw
        text = str(raw or "").strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off", ""}:
            return False
        return bool(raw)
    except (TypeError, AttributeError) as e:
        biz.detail("获取日志采样配置失败", 错误=type(e).__name__)
        return False


RESOLVE_CACHE: TTLCache[tuple[str, str, int, int], ResolvePayload] = TTLCache(maxsize=256, default_ttl=15 * 60)
_RESOLVE_CACHE = RESOLVE_CACHE


# BFS scan batch size: concurrent share/snap calls per scan round.
# Exposed as a setting to let power users trade speed vs. rate-limit risk.
_share115_bfs_batch_size: int | None = None
_share115_bfs_batch_size_n: int = 0


def _get_share115_bfs_batch_size() -> int:
    global _share115_bfs_batch_size, _share115_bfs_batch_size_n
    try:
        s = get_settings()
        n = int(getattr(s, "SHARE115_BFS_BATCH_SIZE", 4) or 4)
    except (TypeError, ValueError, AttributeError) as e:
        biz.detail("获取BFS批量大小失败", 错误=type(e).__name__)
        n = 4
    n = max(1, min(10, int(n)))
    if _share115_bfs_batch_size is None or _share115_bfs_batch_size_n != n:
        _share115_bfs_batch_size = n
        _share115_bfs_batch_size_n = n
    return int(_share115_bfs_batch_size or 4)


def resolve_cache_keys(
    *,
    share_code: str,
    receive_code: str | None,
    max_depth: int,
    max_dir_scans: int,
) -> tuple[tuple[str, str, int, int], str]:
    """Build in-memory and persistent cache keys for resolve flow."""
    return (
        (str(share_code), str(receive_code or ""), int(max_depth), int(max_dir_scans)),
        f"share115_resolve:{str(share_code)}:{str(receive_code or '')}:{int(max_depth)}:{int(max_dir_scans)}",
    )


def _looks_rate_limited(reason: str) -> bool:
    """Best-effort detect 115 rate-limit / risk-control failures."""
    text = str(reason or "").lower()
    if not text:
        return False
    needles = [
        "429",
        "too many requests",
        "rate limit",
        "ratelimit",
        "too fast",
        "频繁",
        "过于频繁",
        "访问过快",
        "限制",
        "risk",
        "风控",
    ]
    return any(needle in text for needle in needles)


def _resolve_persist_ttl() -> int:
    """Read bounded persistent cache TTL for resolve results."""
    try:
        s = get_settings()
        ttl_p = int(getattr(s, "SHARE115_RESOLVE_PERSIST_TTL_SEC", 24 * 3600) or (24 * 3600))
    except (TypeError, ValueError, AttributeError) as e:
        biz.detail("获取持久化TTL失败", 错误=type(e).__name__)
        ttl_p = 24 * 3600
    if int(ttl_p) <= 0:
        return 0
    return max(60, min(7 * 24 * 3600, int(ttl_p)))


async def cache_resolve_result(
    out: Dict[str, Any],
    *,
    mem_key: tuple[str, str, int, int],
    persistent_key: str,
    root_sig: str,
    ttl: int | None = None,
) -> Dict[str, Any]:
    """Cache resolve results in memory and, for success, persist cross-process."""
    try:
        ok = bool(out.get("ok"))
    except (TypeError, AttributeError) as e:
        biz.detail("解析结果状态失败", 错误=type(e).__name__)
        ok = False

    if not ok:
        try:
            if _looks_rate_limited(str(out.get("reason") or "")):
                _RESOLVE_CACHE.set(mem_key, dict(out), ttl=int(ttl or 15))
        except (TypeError, ValueError) as e:
            biz.detail("缓存速率限制失败", 错误=type(e).__name__)
        return out

    try:
        _RESOLVE_CACHE.set(mem_key, dict(out), ttl=ttl)
    except (TypeError, ValueError) as e:
        biz.detail("缓存解析结果失败", 错误=type(e).__name__)

    ttl_p = _resolve_persist_ttl()
    if ttl_p <= 0:
        return out

    try:
        outp = dict(out)
        rs = str(root_sig or "")
        if rs and (not str(outp.get("root_sig") or "").strip()):
            outp["root_sig"] = rs
        from . import share115_resolve

        await share115_resolve.get_kv_store_async().set_json(str(persistent_key), outp, ttl_sec=ttl_p)
    except Exception as e:
        biz.detail("持久化缓存失败", 错误=type(e).__name__)

    return out


def _dir_rank(name: str) -> tuple[int, int, int]:
    """Rank candidate directories for BFS scanning order."""
    n0 = (name or "").strip()
    n = n0.lower().strip()
    if not n:
        return (0, 0, 0)
    if n == "stream":
        return (6, len(n), 0)

    bad = 0
    if re.search(r"\b(sample|trailer|teaser|extras?|extra|featurette|behind|making|interview|promo|preview)\b", n):
        bad = 2
    if re.search(r"(花絮|预告|片花|特辑|制作|采访|番外|彩蛋|PV|CM|NCOP|NCED)", n0):
        bad = max(bad, 2)
    if n in {"bdmv", "playlist", "menus", "menu", "clpi", "mpls"}:
        bad = max(bad, 1)

    seasonish = 2 if ("season" in n or re.search(r"\bs\d{1,2}\b", n) or ("第" in n0 and "季" in n0)) else 0
    completeish = 1 if re.search(r"\b(complete|全集|全\d+集|完结|完結)\b", n, flags=re.IGNORECASE) else 0
    titleish = 1 if len(n) >= 6 else 0
    score = seasonish + completeish + titleish - bad
    return (score, len(n), -bad)


async def maybe_heal_single_root_dir(
    client: "Share115Client",
    *,
    share_code: str,
    receive_code: str | None,
    root_files: list[ShareFile],
) -> list[ShareFile]:
    """Probe single suspicious root item and coerce it into a directory when needed."""
    if len(root_files) != 1:
        return root_files

    f0 = root_files[0]
    try:
        nm0 = str(getattr(f0, "name", "") or "")
        low = nm0.lower().strip()
        has_ext = ("." in low) and (len(low.rsplit(".", 1)[-1]) <= 6)
        fileish = bool(has_ext)
        looks_like_single_dir = (not bool(getattr(f0, "is_dir", False))) and (not is_video_filename(nm0)) and (not fileish)
    except (TypeError, AttributeError) as e:
        biz.detail("检查单目录失败", 错误=type(e).__name__)
        return root_files

    if not looks_like_single_dir:
        return root_files

    try:
        cid_probe = int(str(getattr(f0, "file_id", "") or "0"))
    except (TypeError, ValueError, AttributeError) as e:
        biz.detail("解析探测CID失败", 错误=type(e).__name__)
        return root_files
    if cid_probe <= 0:
        return root_files

    try:
        _payload_probe, probe_files, _probe_paging = await snap_paged_files(
            client,
            share_code=share_code,
            receive_code=receive_code,
            cid=cid_probe,
        )
        if probe_files:
            biz.detail(
                "115 分享根目录修复：单项被视为文件夹",
                cid=cid_probe,
                name=_safe_text_for_log(getattr(f0, "name", "")),
            )
            return [ShareFile(file_id=str(cid_probe), name=str(getattr(f0, "name", "")), size=0, is_dir=True)]
    except (TypeError, ValueError, AttributeError) as e:
        biz.detail("探测单目录失败", cid=cid_probe, 错误=type(e).__name__)

    return root_files


def compute_root_sig(files: List[ShareFile]) -> str:
    """Build lightweight root signature for persistent cache validation."""
    try:
        items = [(str(f.file_id), str(f.name or ""), 1 if f.is_dir else 0, int(f.size or 0)) for f in (files or [])]
        items.sort()
        if len(items) > 200:
            items = items[:200]
        raw = json.dumps(items, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]
    except (TypeError, AttributeError, ValueError) as e:
        biz.detail("计算根签名失败", 错误=type(e).__name__)
        return ""


async def load_persistent_cache_hit(
    *,
    persistent_key: str,
    root_sig: str,
) -> Optional[Dict[str, Any]]:
    """Load a persistent resolve cache hit when root signature is compatible."""
    try:
        from . import share115_resolve

        pst = await share115_resolve.get_kv_store_async().get_json(str(persistent_key))
    except Exception as e:
        biz.detail("读取持久化缓存失败", 错误=type(e).__name__)
        return None

    if not (isinstance(pst, dict) and pst.get("ok") is True):
        return None

    try:
        sig0 = str(pst.get("root_sig") or "")
        if (not sig0) or (sig0 == root_sig):
            out0 = dict(pst)
            out0["root_sig"] = root_sig or sig0
            return out0
    except (TypeError, ValueError, KeyError) as e:
        biz.detail("验证持久化缓存失败", 错误=type(e).__name__)
    return None


def log_root_snapshot(
    *,
    payload: Dict[str, Any],
    root_files: list[ShareFile],
    share_title: str,
) -> None:
    """Emit root snapshot diagnostics."""
    biz.step("拉取根目录", i=2, total=5)
    biz.detail(
        "115 分享快照根目录",
        title=_safe_text_for_log(share_title),
        items=len(root_files),
        dirs=sum(1 for x in root_files if x.is_dir),
    )
    if root_files and _log_samples_enabled():
        biz.detail(
            "115 分享根目录样本",
            sample=" | ".join(f"{x.name}#{x.file_id}#{'D' if x.is_dir else 'F'}#{x.size or 0}" for x in root_files[:12]),
        )

    try:
        data = payload.get("data")
        if not isinstance(data, dict):
            data = payload
        cand = data.get("list") or data.get("filelist") or data.get("files") or data.get("items") or []
        if isinstance(cand, list) and cand and isinstance(cand[0], dict) and _log_samples_enabled():
            biz.detail("115 分享原始根目录项", raw=json.dumps(_brief_raw_item(cand[0]), ensure_ascii=False))
    except (TypeError, AttributeError, KeyError, IndexError) as e:
        biz.detail("调试载荷结构失败", 错误=type(e).__name__)


def root_video_result(
    *,
    root_files: list[ShareFile],
    root_paging: Dict[str, Any],
    share_title: str,
) -> Optional[Dict[str, Any]]:
    """Return immediate success payload when root directory already has a video."""
    best = pick_best_video_file(root_files)
    if not (best and is_video_filename(str(best.name or ""))):
        return None

    biz.ok(
        "根目录发现视频",
        filename=best.name,
        size=best.size or 0,
        video_count=count_video_files(root_files),
        scope="root",
    )
    return {
        "ok": True,
        "filename": best.name,
        "best_file_id": best.file_id,
        "best_size": best.size or 0,
        "dir_path": [],
        "video_count": count_video_files(root_files),
        "video_count_scope": "root",
        "hint_name": best.name,
        "share_title": share_title,
        "video_samples": [best.name] if best.name else [],
        "video_files": ([{"name": best.name, "file_id": best.file_id, "size": int(best.size or 0)}] if best.name else []),
        "paging": dict(root_paging or {}),
    }


def prioritize_root_dirs(root_files: list[ShareFile]) -> list[ShareFile]:
    """Prepare BFS seed directories with disc-structure priority."""
    dirs = sorted([f for f in root_files if f.is_dir], key=lambda d: _dir_rank(d.name), reverse=True)
    try:
        specials: list[ShareFile] = []
        rest: list[ShareFile] = []
        for item in dirs:
            low = (item.name or "").strip().lower()
            if low in {"stream", "bdmv"}:
                specials.append(item)
            else:
                rest.append(item)
        specials.sort(key=lambda item: 0 if ((item.name or "").strip().lower() == "stream") else 1)
        return specials + rest
    except (TypeError, AttributeError) as e:
        biz.detail("排序特殊目录失败", 错误=type(e).__name__)
        return dirs


def _seed_bfs_queue(
    dirs: list[ShareFile],
    *,
    max_dir_scans: int,
) -> deque[Tuple[int, int, List[str]]]:
    """Seed BFS queue from ranked root directories."""
    queue: deque[Tuple[int, int, List[str]]] = deque()
    for directory in dirs[: int(max_dir_scans)] if int(max_dir_scans) > 0 else []:
        try:
            cid = int(directory.file_id)
        except (TypeError, ValueError, AttributeError) as e:
            biz.detail("解析目录ID失败", name=directory.name, 错误=type(e).__name__)
            continue
        biz.detail("115 分享种子目录", name=_safe_text_for_log(directory.name), file_id=directory.file_id)
        queue.append((1, cid, [directory.name]))
    return queue


def _share_file_size_key(share_file: ShareFile) -> int:
    return int(share_file.size or 0)


def _hint_length_key(hint: str) -> int:
    return len(hint)


def _collect_subdir_video_details(
    *,
    sub_files: list[ShareFile],
    sub_paging: Dict[str, Any],
) -> tuple[int, List[str], List[VideoFileDetail], Dict[str, Any]]:
    """Collect downstream matching hints from a sub-directory hit."""
    vc = count_video_files(sub_files)
    try:
        vids0 = [x for x in sub_files if (not x.is_dir) and is_video_filename(x.name)]
        vids0 = sorted(vids0, key=_share_file_size_key, reverse=True)
        samples = [x.name for x in vids0[:5] if x.name]
        video_files_detail = [{"name": x.name, "file_id": x.file_id, "size": int(x.size or 0)} for x in vids0 if x.name]
        paging = dict(sub_paging)
    except (TypeError, AttributeError, ValueError) as e:
        biz.detail("收集视频样本失败", 错误=type(e).__name__)
        samples = []
        video_files_detail = []
        paging = {}
    return vc, samples, video_files_detail, paging


def _episode_early_stop_threshold() -> int:
    """Read and bound the season-pack early stop threshold."""
    try:
        s = get_settings()
        ep_min = int(getattr(s, "SHARE115_EPISODE_EARLY_STOP_MIN_VIDEOS", 8) or 8)
    except (TypeError, ValueError, AttributeError) as e:
        biz.detail("获取剧集早停阈值失败", 错误=type(e).__name__)
        ep_min = 8
    if int(ep_min) <= 0:
        return 10**9
    return max(4, min(30, int(ep_min)))


def _should_stop_for_episode_pack(
    *,
    path_names: List[str],
    samples: List[str],
    video_count: int,
    ep_min: int,
) -> bool:
    """Detect a likely clean season pack and stop BFS early."""
    if video_count < ep_min:
        return False

    try:
        path_last = path_names[-1] if path_names else ""
        path_all = "/".join([str(x or "") for x in (path_names or [])]).lower()
        if ("bdmv" in path_all) or ("stream" in path_all) or is_bad_video_name(path_last or ""):
            return False
        episodish = 0
        for name in samples or []:
            if re.search(r"(?i)\bS\d{1,2}E\d{1,3}\b|\bE\d{1,3}\b|第\s*\d+\s*集", str(name or "")):
                episodish += 1
        return episodish >= 2 or video_count >= (ep_min + 4)
    except (TypeError, AttributeError, IndexError) as e:
        biz.detail("检查剧集早停失败", 错误=type(e).__name__)
        return False


def _should_stop_for_large_video(
    *,
    sub_best: ShareFile,
    video_count: int,
) -> bool:
    """Stop BFS early for obvious main-feature hits."""
    try:
        return (sub_best.size or 0) >= (4 * 1024 * 1024 * 1024) or (video_count <= 1 and (sub_best.size or 0) >= (2 * 1024 * 1024 * 1024))
    except (TypeError, AttributeError) as e:
        biz.detail("检查大文件早停失败", 错误=type(e).__name__)
        return False


def _enqueue_subdirs(
    *,
    queue: deque[Tuple[int, int, List[str]]],
    sub_files: list[ShareFile],
    depth: int,
    max_depth: int,
    path_names: List[str],
) -> None:
    """Expand BFS only when current folder has no direct video hit."""
    if depth >= max_depth:
        return

    sub_dirs = sorted([x for x in sub_files if x.is_dir], key=lambda d: _dir_rank(d.name), reverse=True)
    for sub_dir in sub_dirs[:3]:
        try:
            cid2 = int(sub_dir.file_id)
        except (TypeError, ValueError, AttributeError) as e:
            biz.detail("解析子目录ID失败", name=sub_dir.name, 错误=type(e).__name__)
            continue
        queue.append((depth + 1, cid2, path_names + [sub_dir.name]))


def _process_bfs_scan_item(
    *,
    result: Any,
    depth: int,
    cid: int,
    path_names: List[str],
    scanned: int,
    max_dir_scans: int,
    max_depth: int,
    ep_min: int,
    queue: deque[Tuple[int, int, List[str]]],
    best_found: Optional[tuple[ShareFile, List[str], int, List[str], List[VideoFileDetail], Dict[str, Any]]],
) -> tuple[Optional[tuple[ShareFile, List[str], int, List[str], List[VideoFileDetail], Dict[str, Any]]], bool]:
    """Handle one BFS snap result and decide whether scan can stop early."""
    path_s = "/".join([_safe_text_for_log(p, max_len=64) for p in (path_names or [])])
    if isinstance(result, Exception):
        biz.warn_item("扫描目录失败", i=scanned, total=max_dir_scans, depth=depth, cid=cid, path=path_s, err=repr(result))
        return best_found, False

    try:
        _payload, sub_files, sub_paging = result
    except Exception as e:
        biz.warn_item("扫描目录解析失败", i=scanned, total=max_dir_scans, depth=depth, cid=cid, path=path_s, err=repr(e))
        return best_found, False

    dirs_cnt = sum(1 for item in sub_files if item.is_dir)
    vids_cnt = count_video_files(sub_files)
    biz.ok_item("扫描目录", i=scanned, total=max_dir_scans, depth=depth, cid=cid, path=path_s, items=len(sub_files), dirs=dirs_cnt, vids=vids_cnt)

    if sub_files and _log_samples_enabled():
        try:
            biz.detail("115 分享子目录样本", sample=" | ".join([f"{x.name}#{x.file_id}#{1 if x.is_dir else 0}#{x.size or 0}" for x in sub_files[:12]]))
        except (TypeError, AttributeError) as e:
            biz.detail("记录子目录样本失败", 错误=type(e).__name__)

    sub_best = pick_best_video_file(sub_files)
    if not sub_best:
        _enqueue_subdirs(queue=queue, sub_files=sub_files, depth=depth, max_depth=max_depth, path_names=path_names)
        return best_found, False

    vc, samples, video_files_detail, paging = _collect_subdir_video_details(sub_files=sub_files, sub_paging=sub_paging)
    if best_found is None or (sub_best.size or 0) > (best_found[0].size or 0):
        best_found = (sub_best, path_names, vc, samples, video_files_detail, paging)

    should_stop = _should_stop_for_episode_pack(path_names=path_names, samples=samples, video_count=vc, ep_min=ep_min) or _should_stop_for_large_video(
        sub_best=sub_best,
        video_count=vc,
    )
    return best_found, should_stop


async def run_bfs_scan(
    client: "Share115Client",
    *,
    share_code: str,
    receive_code: str | None,
    max_depth: int,
    max_dir_scans: int,
    dirs: list[ShareFile],
) -> Optional[tuple[ShareFile, List[str], int, List[str], List[VideoFileDetail], Dict[str, Any]]]:
    """Scan ranked directories breadth-first and return the best video hit."""
    biz.step("BFS 扫描子目录", i=3, total=5, seed_dirs=len(dirs))
    scanned = 0
    best_found: Optional[tuple[ShareFile, List[str], int, List[str], List[VideoFileDetail], Dict[str, Any]]] = None
    queue = _seed_bfs_queue(dirs, max_dir_scans=max_dir_scans)
    batch_size = _get_share115_bfs_batch_size()
    ep_min = _episode_early_stop_threshold()

    while queue and scanned < max_dir_scans:
        batch: List[Tuple[int, int, List[str]]] = []
        while queue and (scanned + len(batch)) < max_dir_scans and len(batch) < batch_size:
            batch.append(queue.popleft())

        results = await asyncio.gather(
            *[snap_paged_files(client, share_code=share_code, receive_code=receive_code, cid=cid) for _depth, cid, _path in batch],
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, Exception):
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(result).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    错误=str(result),
                )

        for (depth, cid, path_names), result in zip(batch, results, strict=False):
            scanned += 1
            best_found, should_stop = _process_bfs_scan_item(
                result=result,
                depth=depth,
                cid=cid,
                path_names=path_names,
                scanned=scanned,
                max_dir_scans=max_dir_scans,
                max_depth=max_depth,
                ep_min=ep_min,
                queue=queue,
                best_found=best_found,
            )
            if should_stop:
                queue.clear()
                break

    return best_found


def folder_result(
    *,
    best_found: tuple[ShareFile, List[str], int, List[str], List[VideoFileDetail], Dict[str, Any]],
    share_title: str,
) -> Dict[str, Any]:
    """Build success payload from BFS folder scan result."""
    file_obj, path, video_count, samples, video_files_detail, paging = best_found
    hint = " ".join([x for x in path if x] + [file_obj.name])
    return {
        "ok": True,
        "filename": file_obj.name,
        "best_file_id": file_obj.file_id,
        "best_size": file_obj.size or 0,
        "dir_path": path,
        "video_count": video_count,
        "video_count_scope": "folder",
        "hint_name": hint,
        "share_title": share_title,
        "video_samples": samples,
        "video_files": video_files_detail,
        "paging": paging,
    }


def fallback_hint_result(
    *,
    share_title: str,
    dirs: list[ShareFile],
) -> Optional[Dict[str, Any]]:
    """Fallback to a title-ish hint when no video file was found."""
    hint_candidates = []
    if share_title:
        hint_candidates.append(share_title)
    for directory in dirs[:10]:
        name = (directory.name or "").strip()
        if not name or name.lower() in {"bdmv", "stream", "playlist", "menu", "menus"}:
            continue
        hint_candidates.append(name)

    hint_candidates = [hint for hint in hint_candidates if hint and len(hint) >= 2]
    if not hint_candidates:
        return None

    hint_candidates.sort(key=_hint_length_key, reverse=True)
    hint = hint_candidates[0]
    return {
        "ok": True,
        "filename": hint,
        "dir_path": [],
        "video_count": 0,
        "video_count_scope": "unknown",
        "hint_name": hint,
        "share_title": share_title,
        "fallback": True,
    }


async def _resolve_best_video_for_share_impl(
    client: "Share115Client",
    *,
    share_code: str,
    receive_code: str | None = None,
    max_depth: int = 3,
    max_dir_scans: int = 10,
) -> Dict[str, Any]:
    """兼容旧私有入口，实际逻辑委托给 exact-name flow。"""
    from . import share115_select_flow

    return await share115_select_flow.resolve_best_video_for_share(
        client,
        share_code=share_code,
        receive_code=receive_code,
        max_depth=max_depth,
        max_dir_scans=max_dir_scans,
    )


async def resolve_best_video_for_share_impl(
    client: "Share115Client",
    *,
    share_code: str,
    receive_code: str | None = None,
    max_depth: int = 3,
    max_dir_scans: int = 10,
) -> Dict[str, Any]:
    return await _resolve_best_video_for_share_impl(
        client,
        share_code=share_code,
        receive_code=receive_code,
        max_depth=max_depth,
        max_dir_scans=max_dir_scans,
    )


async def resolve_best_video_for_share(
    client: "Share115Client",
    *,
    share_code: str,
    receive_code: str | None = None,
    max_depth: int = 3,
    max_dir_scans: int = 10,
) -> Dict[str, Any]:
    from . import share115_select_flow

    return await share115_select_flow.resolve_best_video_for_share(
        client,
        share_code=share_code,
        receive_code=receive_code,
        max_depth=max_depth,
        max_dir_scans=max_dir_scans,
    )


_snap_paged_files = snap_paged_files
_resolve_cache_keys = resolve_cache_keys
_cache_resolve_result = cache_resolve_result
_maybe_heal_single_root_dir = maybe_heal_single_root_dir
_compute_root_sig = compute_root_sig
_load_persistent_cache_hit = load_persistent_cache_hit
_log_root_snapshot = log_root_snapshot
_root_video_result = root_video_result
_prioritize_root_dirs = prioritize_root_dirs
_run_bfs_scan = run_bfs_scan
_folder_result = folder_result
_fallback_hint_result = fallback_hint_result
