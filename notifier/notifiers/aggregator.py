from __future__ import annotations
from core.task_registry import create_task_logged

import asyncio
import hashlib
import re
from typing import Dict, List, Optional

from core.logging import get_biz_logger
from core.task_registry import TaskRegistry
from settings.runtime import get_settings
from ..metrics import metrics
from ..models import NotificationContent
from ..episode_agg import format_episode_keys
from domain.events import NotificationJob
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
        'fanart_path': _first('fanart_path'),
        'fanart_url': _first('fanart_url'),
        'poster_path': _first('poster_path'),
        'poster_url': _first('poster_url'),
        # cover_url is a legacy field; keep it as last resort (usually equals poster_url).
        'cover_url': _first('cover_url'),
    }
    # If cover_url is missing but we do have poster_url, use it for legacy field.
    if not best['cover_url'] and best['poster_url']:
        best['cover_url'] = best['poster_url']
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
            biz.detail("刷新聚合配置失败", reason=type(e).__name__)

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
        lib = (getattr(content, 'library_id', None) or '').strip()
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
                if self._task_registry is not None:
                    # TaskRegistry will track/cancel tasks on shutdown.
                    await self._task_registry.create_task(self._flush_later(key), name=f"agg_flush:{key}")
                else:
                    # Best-effort local tracking when registry is not available.
                    try:
                        t = create_task_logged(self._flush_later(key), name=f"agg_flush:{key}", log=biz)
                        self._local_tasks.add(t)
                        t.add_done_callback(lambda _t: self._local_tasks.discard(_t))
                    except (RuntimeError, ValueError) as e:
                        biz.detail("创建聚合定时任务失败", key=key, reason=type(e).__name__)
                return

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
        except (RuntimeError, ValueError, OSError) as e:
            biz.warning("聚合通知定时发送失败", key=key, reason=type(e).__name__)

    async def _flush_group(self, key: str, items: List[NotificationContent]) -> None:
        if not items:
            return

        # 只有一集就不聚合，直接发
        if len(items) == 1:
            await self._base.send(items[0])
            return

        # 统一按季/集排序一下（方便后面生成明细）
        # Be defensive: season_number/episode_number may arrive as strings like "S01".
        # If we crash here, the whole aggregated batch will be dropped.
        try:
            items_sorted = sorted(
                items,
                key=lambda c: (
                    _safe_int(getattr(c, "season_number", None), 0),
                    _safe_int(getattr(c, "episode_number", None), 0),
                ),
            )
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail("剧集排序失败，使用原始顺序", reason=type(e).__name__)
            items_sorted = items

        first = items_sorted[0]
        total = len(items_sorted)
        series_name = first.series_name or "未知剧集"

        # ===== 计算“明细”显示，连续时用 SxxEyy-SxxEzz，否则列出所有 =====
        ep_keys: List[tuple[int, int]] = []
        for c in items_sorted:
            if c.season_number is None or c.episode_number is None:
                continue
            try:
                s = _safe_int(c.season_number)
                e = _safe_int(c.episode_number)
            except (ValueError, TypeError):
                biz.detail("解析剧集编号失败", season=c.season_number, episode=c.episode_number)
                continue
            ep_keys.append((s, e))

        # “明细”显示：连续时用 S01E10-S01E15；不连续时用 S01E11/S01E15/S01E16
        details_str: Optional[str] = format_episode_keys(ep_keys) if ep_keys else None

        # ===== 从第一条单集通知的文本里抽公共参数 =====
        broadcast_line: Optional[str] = None  # 📅 播出：...
        category_line: Optional[str] = None   # 📂 类别：...
        language_line: Optional[str] = None   # 🌍 语言：...
        genre_line: Optional[str] = None      # 🎭 类型：...
        actors_line: Optional[str] = None     # 👥 演员：...
        added_line: Optional[str] = None      # 📥 入库时间：...
        link_line: Optional[str] = None       # 📎 外链：...

        for raw in (first.text or "").splitlines():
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

        # ===== 拼文案：头部与单集剧集模板保持一致 =====
        lines: List[str] = []

        # 顶部固定两行 + #剧集
        lines.append("🛰 Emby · 新资源已抵达 · 正在为您呈现")
        lines.append("-" * 40)
        lines.append("#剧集")
        lines.append("")

        # 批量入库 + 明细（你要求的紧贴在一起）
        lines.append(f"批量入库：共 {total} 集")
        if details_str:
            lines.append(f"明细：{details_str}")
        lines.append("")

        # 剧集公共参数
        title_for_header = series_name or (first.episode_name or "")
        lines.append(f"📺 剧集：{title_for_header}")
        if broadcast_line:
            lines.append(broadcast_line)
        if category_line:
            lines.append(category_line)
        if language_line:
            lines.append(language_line)
        if genre_line:
            lines.append(genre_line)
        if actors_line:
            lines.append(actors_line)
        if added_line:
            lines.append(added_line)

        # 外链
        if link_line:
            lines.append("")
            lines.append(link_line)

        lines.append("")
        lines.append("（本条消息由合并推送生成）")

        text = "\n".join(lines)

        # ===== 合并后的 NotificationContent：封面用第一集 =====
        # 管理后台展示：让“最近入库”与 TG 推送一致
        display_title = series_name
        if details_str:
            display_title = f"{series_name} {details_str}"

        # IMPORTANT (v68.1): ensure "最近入库" can display multiple merged batches
        # for the same series. Merged items often share the same series-level
        # detail_url, causing recent_entries to treat different batches as the
        # same item and overwrite/skip the middle ones. We set a deterministic
        # media_key based on (series_id/series_name, season, episode-set) so each
        # merged batch is uniquely represented while remaining dedup-friendly on retries.
        merged_media_key = None
        try:
            # Stable series-level identifier
            sid_raw = getattr(first, "series_id", None) or getattr(first, "series_name", None) or series_name
            sid = str(sid_raw).strip()

            # Stable library identifier
            lib = str(getattr(first, "library_id", "") or "").strip()

            # Canonical episode signature (order-independent)
            sig = ""
            if ep_keys:
                # Deduplicate and sort
                keys = sorted(set(ep_keys))
                canon = ";".join([f"{s:02d}-{e:03d}" for s, e in keys])
                # Avoid extremely long keys
                if len(canon) > 180:
                    sig = hashlib.sha1(canon.encode("utf-8")).hexdigest()[:10]
                else:
                    sig = canon

            if not sig:
                # Fallback: hash stable item ids
                ids = [str(getattr(c, "item_id", "") or "").strip() for c in items_sorted]
                ids = sorted(set([x for x in ids if x]))
                if ids:
                    sig = hashlib.sha1(",".join(ids).encode("utf-8")).hexdigest()[:10]

            if sid and sig:
                # sanitize separators to keep the key parseable
                sid2 = sid.replace("|", "_").replace(":", "_")
                merged_media_key = f"agg:{lib}:{sid2}:{sig}" if lib else f"agg::{sid2}:{sig}"
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail("构建聚合去重键失败", reason=type(e).__name__)
            merged_media_key = None

        imgs = _pick_best_images(items_sorted)
        merged = NotificationJob(
            source_event=getattr(first, "source_event", None),
            text=text,
            cover_url=imgs["cover_url"],
            fanart_path=imgs["fanart_path"],
            fanart_url=imgs["fanart_url"],
            poster_path=imgs["poster_path"],
            poster_url=imgs["poster_url"],
            is_adult=any(c.is_adult for c in items_sorted),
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

        # 打点（如果你之前已经有这两行，就保留；没有也可以删掉）
        metrics.inc("notify_aggregated_groups")
        metrics.inc("notify_aggregated_items", len(items_sorted))

        biz.detail("发送聚合通知", series=series_name, total=total)
        await self._base.send(merged)
