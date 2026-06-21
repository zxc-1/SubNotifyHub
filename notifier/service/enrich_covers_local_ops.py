from __future__ import annotations

from pathlib import Path
from typing import Optional

from core.media_paths import resolve_media_dir
from domain.models import LocalMeta, NfoMeta
from notifier.errors import categorize_exc
from notifier.service.local_files import _find_series_fanart

from .enrich_covers_shared import trace_info, trace_ok, trace_warn


def find_local_poster_in_dir(directory: Path) -> Optional[str]:
    try:
        wanted = {f"{base}{ext}" for base in ("poster", "folder", "cover", "thumb") for ext in (".jpg", ".jpeg", ".png", ".webp")}
        for candidate in directory.iterdir():
            if candidate.name.lower() in wanted and candidate.is_file():
                return str(candidate)
        for base in ("poster", "folder", "cover", "thumb"):
            for ext in (".jpg", ".jpeg", ".png", ".webp"):
                for candidate in (directory / f"{base}{ext}", directory / f"{base.upper()}{ext.upper()}"):
                    if candidate.is_file():
                        return str(candidate)
    except OSError:
        return None
    return None


def find_poster_near_path(path: str, *, climb: int = 0) -> Optional[str]:
    media_dir = resolve_media_dir(path)
    if media_dir is None:
        return None
    current = media_dir
    hit = find_local_poster_in_dir(current)
    if hit:
        return hit
    for _ in range(int(climb or 0)):
        if current.parent == current:
            break
        current = current.parent
        hit = find_local_poster_in_dir(current)
        if hit:
            return hit
    return None


def resolve_local_poster_path(local: LocalMeta, *, media_type: str, emit_trace: bool) -> Optional[str]:
    trace_info(
        emit_trace,
        "ℹ️ 获取本地 poster：尝试在媒体目录查找 poster/folder/cover/thumb.*。未命中将继续尝试远程来源。",
        媒体目录=str(resolve_media_dir(str(local.path)) or "") if getattr(local, "path", None) else "",
    )
    try:
        poster_path = (
            find_poster_near_path(
                str(local.path),
                climb=(3 if media_type in ("episode", "season", "series") else 0),
            )
            if local.path
            else None
        )
    except (OSError, RuntimeError, ValueError) as exc:
        trace_warn(
            emit_trace,
            "⚠️ 获取本地 poster 失败：目录扫描异常，将继续尝试远程来源。建议检查媒体目录是否可访问/权限是否正确。",
            错误类型=categorize_exc(exc),
            错误=type(exc).__name__,
            路径=str(getattr(local, "path", "") or "")[:260],
            exc=exc,
        )
        poster_path = None
    except Exception as exc:
        trace_warn(
            emit_trace,
            "⚠️ 获取本地 poster 失败：发生未预期异常，将继续尝试远程来源。建议查看异常栈定位潜在 bug。",
            错误=type(exc).__name__,
            exc=exc,
        )
        poster_path = None

    if poster_path:
        trace_ok(emit_trace, "✅ 获取本地 poster 成功：已找到本地海报文件。无需操作。", 路径=str(poster_path)[:400])
    else:
        trace_info(emit_trace, "ℹ️ 获取本地 poster 未命中：媒体目录未找到海报文件。将继续尝试远程 poster URL。")
    return poster_path


def resolve_local_fanart_path(
    local: LocalMeta,
    nfo: Optional[NfoMeta],
    *,
    is_adult: bool,
    media_type: str,
    emit_trace: bool,
) -> Optional[str]:
    if is_adult:
        trace_info(
            emit_trace,
            "ℹ️ 获取本地 fanart（成人）：优先按 NFO fanart_file，其次查找 fanart.jpg。未命中将继续尝试远程来源。",
            fanart_file=str(getattr(nfo, "fanart_file", "") or "")[:120] if nfo else "",
        )
    else:
        trace_info(emit_trace, "ℹ️ 获取本地 fanart（非成人）：尝试查找 fanart.jpg（剧集类会向上查找最多 3 层）。未命中将继续尝试远程来源。")

    try:
        if not local.path:
            fanart_path = None
        else:
            media_dir = resolve_media_dir(str(local.path))
            if media_dir is None:
                fanart_path = None
            elif is_adult:
                fanart_path = resolve_adult_local_fanart(media_dir, nfo)
            elif media_type in ("episode", "season", "series"):
                fanart_path = _find_series_fanart(str(local.path))
            else:
                candidate = media_dir / "fanart.jpg"
                fanart_path = str(candidate) if candidate.is_file() else None
    except (OSError, RuntimeError, ValueError) as exc:
        trace_warn(
            emit_trace,
            "⚠️ 获取本地 fanart 失败：目录扫描异常，将继续尝试远程来源。建议检查媒体目录/挂载/权限。",
            错误=type(exc).__name__,
            路径=str(getattr(local, "path", "") or "")[:260],
            exc=exc,
        )
        fanart_path = None
    except Exception as exc:
        trace_warn(
            emit_trace,
            "⚠️ 获取本地 fanart 失败：发生未预期异常，将继续尝试远程来源。建议查看异常栈定位潜在 bug。",
            错误=type(exc).__name__,
            exc=exc,
        )
        fanart_path = None

    if fanart_path:
        trace_ok(emit_trace, "✅ 获取本地 fanart 成功：已找到本地背景图文件。无需操作。", 路径=str(fanart_path)[:400])
    else:
        trace_info(emit_trace, "ℹ️ 获取本地 fanart 未命中：未找到可用背景图文件。将继续尝试远程 fanart URL。")
    return fanart_path


def resolve_adult_local_fanart(media_dir: Path, nfo: Optional[NfoMeta]) -> Optional[str]:
    if nfo and nfo.fanart_file:
        filename = str(nfo.fanart_file or "").strip()
        if filename and "://" not in filename:
            candidate = media_dir / filename
            if candidate.is_file():
                return str(candidate)
    candidate = media_dir / "fanart.jpg"
    if candidate.is_file():
        return str(candidate)
    return None
