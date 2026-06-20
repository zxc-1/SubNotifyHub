from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Dict, List, Optional

from core.logging import get_biz_logger
from core.task_registry import TaskRegistry, create_task_logged
from domain.events import NotificationJob
from domain.models import NotificationContent
from settings.runtime import get_settings

from ..episode_agg import format_episode_keys
from ..metrics import metrics
from .base import Notifier

biz = get_biz_logger(__name__)


def _pick_best_images(items: List[NotificationContent]) -> dict:
    """Pick best available image fields from aggregated items.

    Telegram prefers fanart (landscape). For merged notifications we try to keep the
    best fanart/poster sources instead of falling back to cover_url (often a poster).
    """

    def _first(attr: str):
        for c in items:
            v = getattr(c, attr, None)
            if v:
                return v
        return None

    best = {
        "fanart_path": _first("fanart_path"),
        "fanart_url": _first("fanart_url"),
        "poster_path": _first("poster_path"),
        "poster_url": _first("poster_url"),
        # cover_url is a legacy field; keep it as last resort (usually equals poster_url).
        "cover_url": _first("cover_url"),
    }
    # If cover_url is missing but we do have poster_url, use it for legacy field.
    if not best["cover_url"] and best["poster_url"]:
        best["cover_url"] = best["poster_url"]
    return best


def _safe_int(x: object, default: int = 0) -> int:
    """Best-effort int parsing for season/episode numbers."""
    if x is None:
        return default
    if isinstance(x, int):
        return x
    s = str(x).strip()
    if not s:
        return default
    try:
        return int(s)
    except (ValueError, TypeError):
        m = re.search(r"(\d+)", s)
        if m:
            try:
                return int(m.group(1))
            except (ValueError, TypeError):
                return default
    return default


def _sort_episode_items(items: List[NotificationContent]) -> List[NotificationContent]:
    try:
        return sorted(
            items,
            key=lambda c: (
                _safe_int(getattr(c, "season_number", None), 0),
                _safe_int(getattr(c, "episode_number", None), 0),
            ),
        )
    except (ValueError, TypeError, AttributeError) as exc:
        biz.detail("剧集排序失败，使用原始顺序", 原因=type(exc).__name__)
        return items


def _extract_episode_keys(items: List[NotificationContent]) -> List[tuple[int, int]]:
    episode_keys: List[tuple[int, int]] = []
    for item in items:
        if item.season_number is None or item.episode_number is None:
            continue
        try:
            episode_keys.append((_safe_int(item.season_number), _safe_int(item.episode_number)))
        except (ValueError, TypeError):
            biz.detail("解析剧集编号失败", season=item.season_number, episode=item.episode_number)
    return episode_keys


def _extract_common_lines(
    content: NotificationContent,
) -> tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[str], Optional[str], Optional[str]]:
    broadcast_line: Optional[str] = None
    category_line: Optional[str] = None
    language_line: Optional[str] = None
    genre_line: Optional[str] = None
    actors_line: Optional[str] = None
    added_line: Optional[str] = None
    link_line: Optional[str] = None

    for raw in (content.text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("📅 播出") and broadcast_line is None:
            broadcast_line = line
        elif line.startswith("📂 类别：") and category_line is None:
            category_line = line
        elif line.startswith("🌍 语言：") and language_line is None:
            language_line = line
        elif line.startswith("🎭 类型：") and genre_line is None:
            genre_line = line
        elif line.startswith("👥 演员：") and actors_line is None:
            actors_line = line
        elif line.startswith("📥 入库时间：") and added_line is None:
            added_line = line
        elif line.startswith("📎 外链：") and link_line is None:
            link_line = line

    return (
        broadcast_line,
        category_line,
        language_line,
        genre_line,
        actors_line,
        added_line,
        link_line,
    )


def _build_aggregated_text(first: NotificationContent, *, total: int, details_str: Optional[str]) -> str:
    (
        broadcast_line,
        category_line,
        language_line,
        genre_line,
        actors_line,
        added_line,
        link_line,
    ) = _extract_common_lines(first)

    lines: List[str] = [
        "🛰 Emby · 新资源已抵达 · 正在为您呈现",
        "-" * 40,
        "#剧集",
        "",
        f"批量入库：共 {total} 集",
    ]
    if details_str:
        lines.append(f"明细：{details_str}")
    lines.extend(["", f"📺 剧集：{first.series_name or first.episode_name or '未知剧集'}"])

    for line in (broadcast_line, category_line, language_line, genre_line, actors_line, added_line):
        if line:
            lines.append(line)

    if link_line:
        lines.extend(["", link_line])

    lines.extend(["", "（本条消息由合并推送生成）"])
    return "\n".join(lines)


def _build_display_title(series_name: str, details_str: Optional[str]) -> str:
    if details_str:
        return f"{series_name} {details_str}"
    return series_name


def _build_merged_media_key(
    first: NotificationContent,
    items_sorted: List[NotificationContent],
    ep_keys: List[tuple[int, int]],
    *,
    series_name: str,
) -> Optional[str]:
    try:
        sid_raw = getattr(first, "series_id", None) or getattr(first, "series_name", None) or series_name
        sid = str(sid_raw).strip()
        lib = str(getattr(first, "library_id", "") or "").strip()

        signature = ""
        if ep_keys:
            canon = ";".join([f"{season:02d}-{episode:03d}" for season, episode in sorted(set(ep_keys))])
            signature = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:10] if len(canon) > 180 else canon

        if not signature:
            ids = [str(getattr(item, "item_id", "") or "").strip() for item in items_sorted]
            ids = sorted({item_id for item_id in ids if item_id})
            if ids:
                signature = hashlib.sha1(",".join(ids).encode("utf-8")).hexdigest()[:10]

        if sid and signature:
            sid_safe = sid.replace("|", "_").replace(":", "_")
            return f"agg:{lib}:{sid_safe}:{signature}" if lib else f"agg::{sid_safe}:{signature}"
    except (ValueError, TypeError, AttributeError) as exc:
        biz.detail("构建聚合去重键失败", 原因=type(exc).__name__)
    return None


def _build_merged_notification(
    first: NotificationContent,
    items_sorted: List[NotificationContent],
    *,
    text: str,
    display_title: str,
    merged_media_key: Optional[str],
) -> NotificationJob:
    imgs = _pick_best_images(items_sorted)
    return NotificationJob(
        source_event=getattr(first, "source_event", None),
        text=text,
        cover_url=imgs["cover_url"],
        fanart_path=imgs["fanart_path"],
        fanart_url=imgs["fanart_url"],
        poster_path=imgs["poster_path"],
        poster_url=imgs["poster_url"],
        is_adult=any(item.is_adult for item in items_sorted),
        event=getattr(first, "event", None),
        library_id=getattr(first, "library_id", None),
        item_id=getattr(first, "item_id", None),
        item_path=getattr(first, "item_path", None),
        media_key=merged_media_key,
        media_type=first.media_type,
        series_name=first.series_name,
        series_id=getattr(first, "series_id", None),
        episode_name=None,
        season_number=first.season_number,
        episode_number=None,
        library_name=first.library_name,
        display_title=display_title,
        display_meta_line=getattr(first, "display_meta_line", None),
        detail_url=getattr(first, "detail_url", None),
    )


class AggregatingNotifier(Notifier):
    """
    简单的合并通知 Notifier：
    - 只对剧集 Episode 生效（media_type == "Episode" 且有 series_name）
    - 在 NOTIFIER_AGGREGATE_WINDOW 秒内，同一剧集的多条通知会合并为一条
    - 超过 NOTIFIER_AGGREGATE_MAX_ITEMS 时立即合并发送
    - 其他情况直接透传到底层 Notifier
    """

    def __init__(self, base: Notifier, task_registry: TaskRegistry | None = None) -> None:
        self._base = base
        self._task_registry = task_registry
        self._local_tasks: set[asyncio.Task] = set()
        # Cache current config; will be refreshed on every send() so hot-reload works.
        s = get_settings()
        self._window = float(getattr(s, "NOTIFIER_AGGREGATE_WINDOW", 0.0) or 0.0)
        self._max_items = int(getattr(s, "NOTIFIER_AGGREGATE_MAX_ITEMS", 20) or 20)
        self._lock = asyncio.Lock()
        self._groups: Dict[str, List[NotificationContent]] = {}

    def _refresh_config(self) -> None:
        """Refresh window/max_items from the (reloadable) Settings singleton.

        This keeps aggregation behavior in sync with admin UI hot-reload without
        having to rebuild the whole notifier chain.
        """
        try:
            s = get_settings()
            w = float(getattr(s, "NOTIFIER_AGGREGATE_WINDOW", 0.0) or 0.0)
            m = int(getattr(s, "NOTIFIER_AGGREGATE_MAX_ITEMS", 20) or 20)
            # Be defensive: max_items must be at least 2.
            if m < 2:
                m = 2
            if w != self._window or m != self._max_items:
                self._window = w
                self._max_items = m
        except (ValueError, TypeError, AttributeError) as e:
            # Never break notification pipeline due to config parsing.
            biz.detail("刷新聚合配置失败", 原因=type(e).__name__)

    def _compute_group_key(self, content: NotificationContent) -> Optional[str]:
        if self._window <= 0:
            return None
        media_type = (content.media_type or "").lower()
        if media_type != "episode":
            return None

        # Use series_id when available; fall back to series_name.
        # Also include library_name to avoid cross-library aggregation collisions.
        series_key = (content.series_id or "").strip() or (content.series_name or "").strip()
        if not series_key:
            return None
        lib = (getattr(content, "library_id", None) or "").strip()
        return f"episode:{lib}:{series_key}" if lib else f"episode::{series_key}"

    async def send(self, content: NotificationContent) -> None:
        self._refresh_config()
        key = self._compute_group_key(content)
        if not key:
            await self._base.send(content)
            return

        items_to_flush: Optional[List[NotificationContent]] = None

        async with self._lock:
            group = self._groups.get(key)

            # First item: start a new group and schedule a flush.
            if group is None:
                group = [content]
                self._groups[key] = group
                metrics.inc("notify_aggregate_started")
                biz.detail("开始聚合剧集通知", series=content.series_name, window=f"{self._window:.1f}s")
                flush_coro = self._flush_later(key)
                try:
                    if self._task_registry is not None:
                        # TaskRegistry will track/cancel tasks on shutdown.
                        await self._task_registry.create_task(flush_coro, name=f"agg_flush:{key}")
                    else:
                        # Best-effort local tracking when registry is not available.
                        t = create_task_logged(flush_coro, name=f"agg_flush:{key}", log=biz)
                        self._local_tasks.add(t)
                        t.add_done_callback(lambda _t: self._local_tasks.discard(_t))
                except (RuntimeError, ValueError) as e:
                    try:
                        flush_coro.close()
                    except (RuntimeError, AttributeError):
                        pass
                    items_to_flush = self._groups.pop(key, None)
                    biz.detail("创建聚合定时任务失败，已退化为立即发送", key=key, 原因=type(e).__name__)
                else:
                    return
            else:
                # Existing group: append and possibly flush immediately.
                group.append(content)
                metrics.inc("notify_aggregate_appended")
                biz.detail("聚合剧集追加一集", series=content.series_name, count=len(group))
                if len(group) >= self._max_items:
                    items_to_flush = self._groups.pop(key, None)

        if items_to_flush:
            await self._flush_group(key, items_to_flush)

    async def _flush_later(self, key: str) -> None:
        try:
            await asyncio.sleep(self._window)
            async with self._lock:
                items = self._groups.pop(key, None)
            if items:
                await self._flush_group(key, items)
        except Exception as e:
            # NOTE: flush runs in a background task; if it fails we must log loudly
            # otherwise users only see 'notify: sent' but no actual delivery.
            biz.warn(
                "⚠️ 聚合通知定时发送失败（可能导致通知未送达）：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                key=key,
                原因=type(e).__name__,
                exc_info=True,
            )

    async def _flush_group(self, key: str, items: List[NotificationContent]) -> None:
        if not items:
            return

        if len(items) == 1:
            await self._base.send(items[0])
            return

        items_sorted = _sort_episode_items(items)
        first = items_sorted[0]
        total = len(items_sorted)
        series_name = first.series_name or "未知剧集"
        ep_keys = _extract_episode_keys(items_sorted)
        details_str: Optional[str] = format_episode_keys(ep_keys) if ep_keys else None
        text = _build_aggregated_text(first, total=total, details_str=details_str)
        display_title = _build_display_title(series_name, details_str)
        merged_media_key = _build_merged_media_key(first, items_sorted, ep_keys, series_name=series_name)
        merged = _build_merged_notification(
            first,
            items_sorted,
            text=text,
            display_title=display_title,
            merged_media_key=merged_media_key,
        )

        metrics.inc("notify_aggregated_groups")
        metrics.inc("notify_aggregated_items", len(items_sorted))

        biz.detail("发送聚合通知", series=series_name, total=total)
        await self._base.send(merged)
