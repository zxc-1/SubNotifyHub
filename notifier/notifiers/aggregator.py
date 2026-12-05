from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from core.dedup_key import emby_server_scope
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.task_registry import TaskRegistry, create_task_logged
from domain.events import NotificationJob
from domain.models import NotificationContent
from notifier.aggregation_delivery import AggregationDelivery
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
            return f"{emby_server_scope(first)}agg:{lib}:{sid_safe}:{signature}"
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


@dataclass(eq=False)
class _PendingGroup:
    key: str
    items: List[NotificationContent]
    deadline: float
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    delivery: AggregationDelivery | None = None
    task: asyncio.Task | None = None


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
        self._groups: Dict[str, _PendingGroup] = {}
        self._pending: set[_PendingGroup] = set()
        self._closed = False
        self._close_lock = asyncio.Lock()

    def retarget(self, base: Notifier) -> None:
        """换下游渠道，缓冲和等窗口的定时都不动：之后发出的每一组（含重试）都走新渠道。

        正在发的那一次还走旧渠道，发完就不再用。
        """
        self._base = base
        for group in self._pending:
            if group.delivery is not None and not group.delivery.resolved:
                group.delivery.base = base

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
        media_type = (content.media_type or "").lower()
        if media_type != "episode":
            return None

        event = str(content.event or "").strip().lower()
        if event and event != "library.new":
            return None
        series_key = (content.series_id or "").strip()
        if not event and not series_key:
            series_key = (content.series_name or "").strip()
        if not series_key:
            return None
        lib = (getattr(content, "library_id", None) or "").strip()
        return f"{emby_server_scope(content)}episode:{lib}:{series_key}"

    async def send(self, content: NotificationContent) -> None:
        if self._closed:
            # A handler may have captured this instance just before a reload.
            # Keep that content deliverable without creating another timer.
            await self._base.send(content)
            return
        self._refresh_config()
        window = getattr(content, "emby_aggregate_seconds", self._window)
        key = self._compute_group_key(content) if window > 0 else None
        if not key:
            await self._base.send(content)
            return

        flush_now = False
        inline = False
        async with self._lock:
            group = self._groups.get(key)
            if group is None:
                group = _PendingGroup(key, [content], asyncio.get_running_loop().time() + window)
                self._groups[key] = group
                self._pending.add(group)
                metrics.inc("notify_aggregate_started")
                biz.detail("开始聚合剧集通知", series=content.series_name, window=f"{self._window:.1f}s")
                inline = await self._schedule_group(group)
            else:
                group.items.append(content)
                group.deadline = asyncio.get_running_loop().time() + window
                metrics.inc("notify_aggregate_appended")
                biz.detail("聚合剧集追加一集", series=content.series_name, count=len(group.items))
                if len(group.items) >= self._max_items:
                    self._groups.pop(key, None)
                    group.wake.set()
                    flush_now = True
        if inline:
            assert group.task is not None
            # Close owns this short-lived send, never its potentially long-lived
            # caller. A close cancellation is handled by the delivery owner.
            results = await asyncio.shield(asyncio.gather(group.task, return_exceptions=True))
            result = results[0]
            if isinstance(result, asyncio.CancelledError):
                if group.delivery is None or not group.delivery.resolved:
                    raise RuntimeError("aggregate immediate delivery cancelled before recovery")
            elif isinstance(result, BaseException):
                raise result
        elif flush_now and group.task is not None:
            await asyncio.shield(group.task)
        else:
            # Start ownership/cancellation handling before acknowledging the item.
            await asyncio.sleep(0)

    async def _schedule_group(self, group: _PendingGroup) -> bool:
        """Register a timer, returning whether its caller must await fallback."""
        flush_coro = self._flush_later(group)
        try:
            if self._task_registry is not None:
                task = await self._task_registry.create_task(flush_coro, name=f"agg_flush:{group.key}")
            else:
                task = create_task_logged(flush_coro, name=f"agg_flush:{group.key}", log=biz)
            group.task = task
            self._local_tasks.add(task)
            task.add_done_callback(self._local_tasks.discard)
            return False
        except asyncio.CancelledError:
            flush_coro.close()
            self._groups.pop(group.key, None)
            group.delivery = AggregationDelivery(self._base, _merge_group_items(group.items), group_key=group.key)
            try:
                await group.delivery.preserve(reason="aggregate_cancelled")
            finally:
                if group.delivery.resolved:
                    self._pending.discard(group)
            raise
        except (ConfigurationError, RuntimeError, ValueError) as exc:
            flush_coro.close()
            self._groups.pop(group.key, None)
            group.wake.set()
            immediate_coro = self._flush_later(group)
            try:
                group.task = asyncio.create_task(immediate_coro, name=f"agg_immediate:{group.key}")
            except BaseException:
                immediate_coro.close()
                raise
            self._local_tasks.add(group.task)
            group.task.add_done_callback(self._local_tasks.discard)
            biz.detail("创建聚合定时任务失败，已退化为立即发送", key=group.key, 原因=type(exc).__name__)
            return True

    async def _detach_group(self, group: _PendingGroup) -> None:
        async with self._lock:
            if self._groups.get(group.key) is group:
                self._groups.pop(group.key)
        if group.delivery is None:
            group.delivery = AggregationDelivery(self._base, _merge_group_items(group.items), group_key=group.key)

    async def _flush_later(self, group: _PendingGroup) -> None:
        try:
            loop = asyncio.get_running_loop()
            while not group.wake.is_set() and (remaining := group.deadline - loop.time()) > 0:
                try:
                    await asyncio.wait_for(group.wake.wait(), timeout=remaining)
                except TimeoutError:
                    continue
            await self._detach_group(group)
            assert group.delivery is not None
            await group.delivery.send()
        except asyncio.CancelledError:
            await self._detach_group(group)
            assert group.delivery is not None
            await group.delivery.preserve(reason="aggregate_cancelled")
            raise
        finally:
            if group.delivery is not None and group.delivery.resolved:
                self._pending.discard(group)

    async def aclose(self, *, timeout: float = 20.0) -> None:
        async with self._close_lock:
            self._closed = True
            async with self._lock:
                pending = tuple(self._pending)
                for group in pending:
                    group.wake.set()
                self._groups.clear()
            tasks = {group.task for group in pending if group.task is not None and not group.task.done()}
            if tasks:
                try:
                    _, unfinished = await asyncio.wait(tasks, timeout=max(0, timeout))
                except asyncio.CancelledError:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    raise
                for task in unfinished:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            # A strict deadletter I/O failure or a task cancelled before startup
            # keeps the group owned here, so close can retry persistence visibly.
            for group in tuple(self._pending):
                await self._detach_group(group)
                assert group.delivery is not None
                await group.delivery.preserve(reason="aggregate_shutdown")
                self._pending.discard(group)


def _merge_group_items(items: List[NotificationContent]) -> NotificationContent:
    if len(items) == 1:
        return items[0]
    items_sorted = _sort_episode_items(items)
    first = items_sorted[0]
    series_name = first.series_name or "未知剧集"
    ep_keys = _extract_episode_keys(items_sorted)
    details_str = format_episode_keys(ep_keys) if ep_keys else None
    metrics.inc("notify_aggregated_groups")
    metrics.inc("notify_aggregated_items", len(items_sorted))
    biz.detail("发送聚合通知", series=series_name, total=len(items_sorted))
    return _build_merged_notification(
        first,
        items_sorted,
        text=_build_aggregated_text(first, total=len(items_sorted), details_str=details_str),
        display_title=_build_display_title(series_name, details_str),
        merged_media_key=_build_merged_media_key(first, items_sorted, ep_keys, series_name=series_name),
    )
