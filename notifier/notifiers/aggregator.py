from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any, Coroutine, Dict, List, Optional

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger, get_trace_id
from core.task_registry import TaskRegistry, create_task_logged
from domain.events import NotificationJob
from domain.models import NotificationContent
from settings.runtime import get_settings

from ..episode_agg import format_episode_keys
from ..errors import cancelled_mid_send_error, should_retry, unsent_remainder
from ..metrics import metrics
from ..worker_deadletter import write_deadletter_async
from ..worker_retry import compute_backoff_seconds, get_retry_after_seconds
from ..worker_types import TaskEnvelope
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


# 给的是预览命令：同一个文件补发两次就会发两次，先看清要补哪几条再加 --apply。
_REPLAY_HINT = "python -m tools.replay_deadletter --kind aggregate --file <死信文件> 预览，确认后加 --apply（--since <ts> --limit 1 只补一条）"
_DEADLETTER_MESSAGES = {
    "aggregate_flush_failed": f"❌ 合并通知未送达：已写入死信文件，不会再自动重试。建议：检查通知渠道配置与网络后补发：{_REPLAY_HINT}。",
    "aggregate_delivery_unknown": (
        "❌ 合并通知可能没送达（发送超时或 Telegram 返回 5xx，消息也可能已经发出去了）：为避免重复，没有自动重发，已写入死信文件。"
        f"建议：先到 TG 群里核对，确实没收到再补发：{_REPLAY_HINT}。"
    ),
    "aggregate_flush_cancelled": (
        "❌ 合并通知可能没送达（服务退出时还在等窗口或正在发送）：已写入死信文件。"
        f"建议：attempts=0 表示还没发，可以直接补发；否则先到 TG 群里核对再补发：{_REPLAY_HINT}。"
    ),
}
# 前面的部分已经发出去了：死信 payload 只剩没确认送达的部分（成品在 original_payload），replay_deadletter 不补这种
_PARTLY_SENT_MESSAGE = (
    "❌ 合并通知只发出去了一部分（前面的分段已经发出去了，后面的没确认送达）：为避免重复，没有自动重发，"
    "已写入死信文件（只留没发出去的部分）。建议：先到 TG 群里核对，到配置页「通知器」→「没发出去的通知」补发剩下的部分。"
)


class AggregatingNotifier(Notifier):
    """
    简单的合并通知 Notifier：
    - 只对剧集 Episode 生效（media_type == "Episode" 且有 series_name）
    - 在 NOTIFIER_AGGREGATE_WINDOW 秒内，同一剧集的多条通知会合并为一条
    - 超过 NOTIFIER_AGGREGATE_MAX_ITEMS 时立即合并发送
    - 其他情况直接透传到底层 Notifier

    合并后的那一条在后台任务里发，worker 的重试和死信管不到它，所以这里自己按
    NOTIFIER_MAX_RETRY / NOTIFIER_RETRY_* 重试，重试用完或被取消就写死信，不再静默丢掉。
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
        # flush_pending() 之后为 True：不再攒批，也不再后台重试。
        self._closing = False

    def retarget(self, base: Notifier) -> None:
        """换下游渠道，缓冲和等窗口的定时都不动：之后发出的每一组（含重试）都走新渠道。

        正在发的那一次还走旧渠道，发完就不再用。
        """
        self._base = base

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
        if self._window <= 0 or self._closing:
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

        full_group: Optional[List[NotificationContent]] = None
        async with self._lock:
            group = self._groups.get(key)

            # First item: start a new group and schedule a flush.
            if group is None:
                self._groups[key] = [content]
                metrics.inc("notify_aggregate_started")
                biz.detail("开始聚合剧集通知", series=content.series_name, window=f"{self._window:.1f}s")
                if await self._spawn(self._flush_later(key), name=f"agg_flush:{key}"):
                    return
                # 排不了定时任务：退化为立即发送，失败照常交给 worker 重试。
                self._groups.pop(key, None)
            else:
                # Existing group: append and possibly flush immediately.
                group.append(content)
                metrics.inc("notify_aggregate_appended")
                biz.detail("聚合剧集追加一集", series=content.series_name, count=len(group))
                if len(group) < self._max_items:
                    return
                full_group = self._groups.pop(key, None)

        if full_group is None:
            await self._base.send(content)
            return
        # 攒满的一组整体发送、整体重试：worker 只会重试触发的这一集，前面攒的几集会丢。
        if not await self._spawn(self._deliver(key, full_group), name=f"agg_send:{key}"):
            await self._deliver(key, full_group, retry=False)

    async def _spawn(self, coro: Coroutine[Any, Any, None], *, name: str) -> bool:
        try:
            if self._task_registry is not None:
                # TaskRegistry will track/cancel tasks on shutdown.
                await self._task_registry.create_task(coro, name=name)
            else:
                # Best-effort local tracking when registry is not available.
                t = create_task_logged(coro, name=name, log=biz)
                self._local_tasks.add(t)
                t.add_done_callback(lambda _t: self._local_tasks.discard(_t))
        except (RuntimeError, ValueError, ConfigurationError) as e:
            coro.close()
            biz.detail("创建聚合后台任务失败，已退化为立即发送", task=name, 原因=type(e).__name__)
            return False
        return True

    async def _flush_later(self, key: str) -> None:
        try:
            await asyncio.sleep(self._window)
        except asyncio.CancelledError:
            # 退出时还在等窗口：flush_pending 正常会先发掉；走到这里说明没来得及，记死信再退出。
            items = self._groups.pop(key, None)
            if items:
                await self._write_deadletter(key, self._merge(items), attempts=0, reason="aggregate_flush_cancelled", exc=None)
            raise
        async with self._lock:
            items = self._groups.pop(key, None)
        if items:
            await self._deliver(key, items)

    async def _deliver(self, key: str, items: List[NotificationContent], *, retry: bool = True) -> None:
        payload = self._merge(items)
        if len(items) > 1:
            metrics.inc("notify_aggregated_groups")
            metrics.inc("notify_aggregated_items", len(items))
            biz.detail("发送聚合通知", series=payload.series_name or "未知剧集", total=len(items))
        attempts = 0
        try:
            while True:
                attempts += 1
                exc = await self._try_send(payload)
                if exc is None:
                    return
                max_retry, base, cap, jitter = self._retry_policy()
                reason = self._deadletter_reason(exc, retry=retry, attempts=attempts, max_retry=max_retry)
                if reason is not None:
                    await self._write_deadletter(key, payload, attempts=attempts, reason=reason, exc=exc)
                    return
                delay = self._retry_delay(exc, attempts=attempts, base=base, cap=cap, jitter=jitter)
                biz.warn(
                    f"⚠️ 合并通知发送失败：{round(delay, 2)} 秒后重试（第 {attempts}/{max_retry} 次）。无需操作。",
                    key=key,
                    错误=type(exc).__name__,
                    reason="aggregate_flush_retry",
                )
                await asyncio.sleep(delay)
        except asyncio.CancelledError as cancelled:
            # 退出时正在发或在等重试：可能已经发出去了，也可能没有，记死信方便核对。
            # 前面的分段已经发出去了：只记剩下的部分；正在发的那段说不准到没到，按送达不明记
            note = cancelled_mid_send_error(cancelled)
            if note is not None:
                await self._write_deadletter(key, payload, attempts=attempts, reason="aggregate_delivery_unknown", exc=note)
            else:
                await self._write_deadletter(key, payload, attempts=attempts, reason="aggregate_flush_cancelled", exc=None)
            raise

    def _deadletter_reason(self, exc: Exception, *, retry: bool, attempts: int, max_retry: int) -> str | None:
        """要写死信时返回原因，还能重试返回 None。

        只有确定没送达（429、建连失败）才重发；5xx、读超时、渠道超时可能已经发出去了，
        重发会在群里出现两条，所以直接记死信，交给人核对后补发。
        """
        if should_retry(exc) and not getattr(exc, "not_delivered", False):
            return "aggregate_delivery_unknown"
        if not retry or self._closing or attempts > max_retry or not should_retry(exc):
            return "aggregate_flush_failed"
        return None

    @staticmethod
    def _retry_policy() -> tuple[int, float, float | None, float]:
        """和 worker 用同一组重试配置；每次现读，配置页改了立即生效。"""
        try:
            s = get_settings()
            max_retry = int(getattr(s, "NOTIFIER_MAX_RETRY", 3) or 0)
            base = float(getattr(s, "NOTIFIER_RETRY_BACKOFF_BASE", 2.0) or 0.0)
            cap = float(getattr(s, "NOTIFIER_RETRY_BACKOFF_MAX_SEC", 60.0) or 0.0)
            jitter = float(getattr(s, "NOTIFIER_RETRY_JITTER_RATIO", 0.1) or 0.0)
        except (ValueError, TypeError, AttributeError) as e:
            biz.detail("读取聚合重试配置失败，使用默认值", 原因=type(e).__name__)
            max_retry, base, cap, jitter = 3, 2.0, 60.0, 0.1
        return max_retry, base, (cap if cap > 0 else None), jitter

    @staticmethod
    def _retry_delay(exc: Exception, *, attempts: int, base: float, cap: float | None, jitter: float) -> float:
        retry_after = get_retry_after_seconds(exc)
        if cap is not None and retry_after is not None:
            retry_after = min(float(retry_after), cap)
        return compute_backoff_seconds(attempts=attempts, base_backoff=base, cap=cap, jitter_ratio=jitter, retry_after=retry_after)

    async def _try_send(self, payload: NotificationContent) -> Exception | None:
        """发一次；失败把异常交回给 _deliver 决定重试还是写死信。"""
        try:
            await self._base.send(payload)
        except Exception as exc:
            return exc
        return None

    async def _write_deadletter(self, key: str, payload: NotificationContent, *, attempts: int, reason: str, exc: Exception | None) -> None:
        env = TaskEnvelope(payload=payload, trace_id=str(get_trace_id() or ""), kind="aggregate", attempts=attempts, dedup_key=key)
        await write_deadletter_async(reason=reason, env=env, exc=exc)
        metrics.inc("notify_aggregate_deadletter")
        message = _DEADLETTER_MESSAGES.get(reason, _DEADLETTER_MESSAGES["aggregate_flush_failed"])
        biz.fail(
            _PARTLY_SENT_MESSAGE if unsent_remainder(exc) is not None else message,
            key=key,
            reason=reason,
            attempts=attempts,
            错误=(type(exc).__name__ if exc is not None else None),
        )

    async def flush_pending(self) -> None:
        """退出前把还在等窗口的组立即发出去。

        TaskRegistry 关闭时会取消还在等窗口的 flush 任务；不先发掉，这些通知就丢了。
        之后的通知不再攒批；发送失败直接写死信，不再后台重试（马上就要退出）。
        """
        self._closing = True
        while True:
            # 一次取一组：被超时取消时，没轮到的组还留在缓冲里，由各自等窗口的任务在被取消时写死信。
            async with self._lock:
                if not self._groups:
                    return
                key = next(iter(self._groups))
                items = self._groups.pop(key)
            try:
                await self._deliver(key, items, retry=False)
            except Exception:
                # 一组出错不影响后面的组
                biz.warn("⚠️ 退出前发送合并通知失败：这一组通知可能未送达。建议：查看 traceback。", key=key, exc_info=True)

    @staticmethod
    def _merge(items: List[NotificationContent]) -> NotificationContent:
        if len(items) == 1:
            return items[0]

        items_sorted = _sort_episode_items(items)
        first = items_sorted[0]
        total = len(items_sorted)
        series_name = first.series_name or "未知剧集"
        ep_keys = _extract_episode_keys(items_sorted)
        details_str: Optional[str] = format_episode_keys(ep_keys) if ep_keys else None
        text = _build_aggregated_text(first, total=total, details_str=details_str)
        display_title = _build_display_title(series_name, details_str)
        merged_media_key = _build_merged_media_key(first, items_sorted, ep_keys, series_name=series_name)
        return _build_merged_notification(
            first,
            items_sorted,
            text=text,
            display_title=display_title,
            merged_media_key=merged_media_key,
        )
