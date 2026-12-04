"""Forward-bridge shared runtime state.

v1.6.2 refactor goals:
- Centralize in-memory state (pending subscribe/unsubscribe + bg tasks).
- Replace per-task heartbeat loops with a single tick loop that:
  - extends TTL while the task is still running
  - drops stale entries
- Provide a single place to cancel conflicting tasks and perform shutdown cleanup.

This module intentionally contains *no* FastAPI imports so it can be reused by
tests and non-HTTP entrypoints.
"""

from __future__ import annotations

import asyncio
import time
import weakref
from dataclasses import asdict, dataclass
from typing import Dict, Optional, Tuple

from core.exceptions import build_degraded_context
from core.log_helper import log_helper
from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from ports.stores import get_kv_store_async

from .config import (
    get_forward_pending_heartbeat_sec,
    get_forward_pending_max_age_sec,
    get_forward_pending_ttl_sec,
)

biz = get_biz_logger(__name__)


Key = Tuple[int, Optional[int]] | Tuple[int, Optional[int], str]  # (tmdb_id, season)


@dataclass
class PendingItem:
    kind: str  # 'sub' | 'unsub'
    start_ts: float
    exp_ts: float
    generation: int = 0


@dataclass(frozen=True)
class PendingClaim:
    key: Key
    kind: str
    generation: int


@log_helper
def _warn_state_once(message: str, *, key: str, site: str, reason: str, exc_info: bool = True, **kwargs: object) -> None:
    biz.warn_once(
        message,
        key=key,
        site=site,
        reason=reason,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="forward_bridge.state.warn_once",
                impact_scope="forward_bridge_state",
            )
        ),
        exc_info=exc_info,
        **kwargs,
    )


class ForwardState:
    def __init__(self) -> None:
        self._locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()
        self._pending: Dict[Key, PendingItem] = {}
        self._tasks: Dict[Key, asyncio.Task] = {}
        self._task_kind: Dict[Key, str] = {}
        self._tick_task: Optional[asyncio.Task] = None
        self._persist_key = "forward:pending:v1"
        self._last_persist_ts: float = 0.0
        self._generation: int = 0

    def _next_generation_locked(self) -> int:
        self._generation += 1
        return self._generation

    @property
    def _lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lk = self._locks.get(loop)
        if lk is None:
            lk = asyncio.Lock()
            self._locks[loop] = lk
        return lk

    def _build_persist_payload_locked(self) -> tuple[dict, int]:
        """Build payload for persistence.

        Must be called with self._lock held.
        """
        max_age = float(self._max_age())
        ttl = int(max(30.0, max_age + 60.0))
        items = []
        now = self._now()
        for pending_key, it in list(self._pending.items()):
            tmdb_id, season = pending_key[:2]
            media_type = pending_key[2] if len(pending_key) == 3 else ""
            if float(it.exp_ts) <= now:
                continue
            items.append(
                {
                    "tmdb_id": int(tmdb_id),
                    "media_type": media_type,
                    "season": int(season) if season is not None else None,
                    "kind": str(it.kind or ""),
                    "start_ts": float(it.start_ts),
                    "exp_ts": float(it.exp_ts),
                }
            )
        return {"items": items}, ttl

    async def _persist_pending_best_effort(
        self,
        payload: dict,
        ttl_sec: int,
        *,
        key: str = "forward_state:persist_failed",
        site: str = "forward_state._persist_pending_best_effort",
        reason: str = "persist_failed",
    ) -> None:
        """Persist pending map into sqlite kv_cache (best-effort, non-blocking).

        Use async KV store to avoid blocking the event loop.
        """
        try:
            await get_kv_store_async().set_json(self._persist_key, payload, ttl_sec=int(ttl_sec))
        except (OSError, IOError, ValueError, RuntimeError, TypeError) as e:
            # best-effort: never crash request paths, but do NOT swallow silently
            _warn_state_once(
                "⚠️ pending 状态持久化失败：无法写入 KV 缓存，重启后可能丢失进行中的订阅/取消订阅标记。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议检查 KV 存储/SQLite 状态与磁盘权限。",
                阶段="持久化pending",
                错误=type(e).__name__,
                key=key,
                site=site,
                reason=reason,
            )

    async def _load_pending_best_effort_async(self) -> None:
        """Restore persisted pending markers (best-effort, async).

        Use async KV store to avoid blocking the event loop during startup.
        """
        try:
            data = await get_kv_store_async().get_json(self._persist_key)
            if not isinstance(data, dict):
                return
            items = data.get("items")
            if not isinstance(items, list):
                return
            now = self._now()
            max_age = float(self._max_age())
            for it in items:
                if not isinstance(it, dict):
                    continue
                try:
                    tmdb_id = int(it.get("tmdb_id") or 0)
                    season = it.get("season")
                    season_v = int(season) if season is not None else None
                    kind = str(it.get("kind") or "sub")
                    start_ts = float(it.get("start_ts") or now)
                    exp_ts = float(it.get("exp_ts") or 0)
                    if tmdb_id <= 0:
                        continue
                    if exp_ts <= now:
                        continue
                    if (now - start_ts) > max_age:
                        continue
                    generation = self._next_generation_locked()
                    restored_key = self.key(tmdb_id, season_v, str(it.get("media_type") or ""))
                    self._pending[restored_key] = PendingItem(
                        kind=kind,
                        start_ts=start_ts,
                        exp_ts=exp_ts,
                        generation=generation,
                    )
                    self._task_kind[restored_key] = kind
                except (ValueError, TypeError, KeyError) as e:
                    _warn_state_once(
                        "⚠️ pending 条目恢复失败：该条记录已跳过（可能已损坏/字段缺失）。建议检查 KV 缓存内容与版本兼容性。",
                        阶段="恢复pending",
                        错误=type(e).__name__,
                        key="forward_state:restore_item_failed",
                        site="forward_state._load_pending_best_effort_async.restore_item",
                        reason="restore_item_failed",
                    )
                    continue
        except Exception as e:
            _warn_state_once(
                "⚠️ pending 状态恢复失败：无法从 KV 缓存加载 pending 状态。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "重启后可能丢失进行中的订阅/取消订阅标记（不影响当前运行）。"
                "建议检查 KV 存储/SQLite 状态与磁盘权限。",
                阶段="恢复pending",
                错误=type(e).__name__,
                key="forward_state:restore_failed",
                site="forward_state._load_pending_best_effort_async",
                reason="restore_failed",
            )
            return

    @staticmethod
    def key(tmdb_id: int, season: Optional[int], media_type: str = "") -> Key:
        base = (int(tmdb_id), (int(season) if season is not None else None))
        return (*base, media_type) if media_type in {"movie", "tv"} else base

    def _now(self) -> float:
        return time.time()

    def _ttl(self) -> float:
        try:
            return float(get_forward_pending_ttl_sec())
        except (ValueError, TypeError) as e:
            _warn_state_once(
                "⚠️ 非关键异常已忽略：解析 pending TTL 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e).__name__,
                key="forward_state:pending_ttl_parse_failed",
                site="forward_state._ttl",
                reason="pending_ttl_parse_failed",
            )
            return 10.0

    def _hb(self) -> float:
        try:
            return float(get_forward_pending_heartbeat_sec())
        except (ValueError, TypeError) as e:
            _warn_state_once(
                "⚠️ 非关键异常已忽略：解析 pending 心跳间隔失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e).__name__,
                key="forward_state:pending_heartbeat_parse_failed",
                site="forward_state._hb",
                reason="pending_heartbeat_parse_failed",
            )
            return 2.0

    def _max_age(self) -> float:
        try:
            return float(get_forward_pending_max_age_sec())
        except (ValueError, TypeError) as e:
            _warn_state_once(
                "⚠️ 非关键异常已忽略：解析 pending 最大存活时间失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e).__name__,
                key="forward_state:pending_max_age_parse_failed",
                site="forward_state._max_age",
                reason="pending_max_age_parse_failed",
            )
            return 120.0

    async def start(self) -> None:
        async with self._lock:
            if self._tick_task and not self._tick_task.done():
                return
            # Restore persisted pending markers
            await self._load_pending_best_effort_async()
            hb = self._hb()
            if hb <= 0:
                return
            self._tick_task = create_task_logged(self._tick_loop(), name="forward_state_tick", log=biz)

    async def shutdown(self) -> None:
        payload: dict = {"items": []}
        ttl_sec: int = int(max(30.0, float(self._max_age()) + 60.0))

        async with self._lock:
            t = self._tick_task
            self._tick_task = None
            tasks = list(self._tasks.values())
            self._tasks.clear()
            self._task_kind.clear()
            self._pending.clear()

            # Build persisted cleared state while holding the lock.
            try:
                payload, ttl_sec = self._build_persist_payload_locked()
            except (ValueError, TypeError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：构建持久化 payload 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    原因=type(e).__name__,
                    key="forward_state:shutdown_persist_payload_build_failed",
                    site="forward_state.shutdown.build_persist_payload",
                    reason="shutdown_persist_payload_build_failed",
                )
                payload = {"items": []}
                ttl_sec = int(max(30.0, float(self._max_age()) + 60.0))

        # Cancel and join outside the lock so task finalizers can use shared state.
        current_task = asyncio.current_task()
        loop = asyncio.get_running_loop()
        try:
            if t and t is not current_task and not t.done():
                t.cancel()
        except (RuntimeError, ValueError) as e:
            _warn_state_once(
                "⚠️ 非关键异常已忽略：取消 tick 任务失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e).__name__,
                key="forward_state:shutdown_tick_cancel_failed",
                site="forward_state.shutdown.cancel_tick_task",
                reason="shutdown_tick_cancel_failed",
            )
            pass
        for tt in tasks:
            try:
                if tt and tt is not current_task and not tt.done():
                    tt.cancel()
            except (RuntimeError, ValueError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：取消后台任务失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    原因=type(e).__name__,
                    key="forward_state:shutdown_background_task_cancel_failed",
                    site="forward_state.shutdown.cancel_background_task",
                    reason="shutdown_background_task_cancel_failed",
                )
                pass

        join_tasks = {task for task in [t, *tasks] if isinstance(task, asyncio.Task) and task is not current_task and task.get_loop() is loop}
        if join_tasks:
            await asyncio.gather(*join_tasks, return_exceptions=True)

        # Best-effort persist cleared state (non-blocking)
        await self._persist_pending_best_effort(
            payload,
            ttl_sec,
            key="forward_state:shutdown_persist_cleanup_failed",
            site="forward_state.shutdown.persist_cleared_state",
            reason="shutdown_persist_cleanup_failed",
        )

    async def register_task(self, key: Key, kind: str, task: asyncio.Task, *, claim: PendingClaim | None = None) -> bool:
        """Register a background task and mark pending.

        If an older task exists for the same key:
        - if it's the *same kind*: we keep the older task running and ignore the new registration
          (caller should check pending_active before scheduling).
        - if it's different kind: cancel the older task (last write wins).
        When a claim is supplied, registration is compare-and-set guarded so a
        stale handler cannot overwrite a newer reverse claim.
        """
        k = self.key(key[0], key[1], key[2] if len(key) == 3 else "")
        normalized_kind = str(kind or "").strip() or "sub"
        now = self._now()
        ttl = self._ttl()

        payload: dict | None = None
        ttl_sec: int = int(max(30.0, float(self._max_age()) + 60.0))
        stale_task: asyncio.Task | None = None

        async with self._lock:
            if claim is not None:
                current = self._pending.get(k)
                if (
                    claim.key != k
                    or claim.kind != normalized_kind
                    or current is None
                    or str(current.kind) != normalized_kind
                    or int(getattr(current, "generation", 0)) != int(claim.generation)
                ):
                    stale_task = task
                    task = None  # type: ignore[assignment]
                else:
                    stale_task = None

            if stale_task is not None:
                pass
            else:
                generation = int(claim.generation) if claim is not None else self._next_generation_locked()
                old = self._tasks.get(k)
                old_kind = self._task_kind.get(k)
                if old and (not old.done()) and old_kind and (old_kind != normalized_kind):
                    try:
                        old.cancel()
                    except (RuntimeError, ValueError) as e:
                        _warn_state_once(
                            "⚠️ 非关键异常已忽略：取消旧任务失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                            key="forward_state:register_task_cancel_old_failed",
                            site="forward_state.register_task.cancel_old_task",
                            reason="register_task_cancel_old_failed",
                            pending_key=str(k),
                            原因=type(e).__name__,
                        )
                        pass

                self._tasks[k] = task
                self._task_kind[k] = normalized_kind
                self._pending[k] = PendingItem(kind=normalized_kind, start_ts=now, exp_ts=(now + ttl), generation=generation)

                # Persist pending markers (best-effort) - build payload under lock
                try:
                    payload, ttl_sec = self._build_persist_payload_locked()
                except (ValueError, TypeError) as e:
                    _warn_state_once(
                        "⚠️ 非关键异常已忽略：构建持久化 payload 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        key="forward_state:register_task_persist_payload_build_failed",
                        site="forward_state.register_task.build_persist_payload",
                        reason="register_task_persist_payload_build_failed",
                        原因=type(e).__name__,
                    )
                    payload = None

        if stale_task is not None:
            try:
                if not stale_task.done():
                    stale_task.cancel()
            except (RuntimeError, ValueError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：取消过期任务失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="forward_state:register_task_cancel_stale_failed",
                    site="forward_state.register_task.cancel_stale_task",
                    reason="register_task_cancel_stale_failed",
                    pending_key=str(k),
                    原因=type(e).__name__,
                )
            return False

        if payload is not None:
            await self._persist_pending_best_effort(payload, ttl_sec)
        return True

    async def clear_pending(self, key: Key) -> None:
        payload: dict | None = None
        ttl_sec: int = int(max(30.0, float(self._max_age()) + 60.0))
        async with self._lock:
            self._pending.pop(key, None)
            self._task_kind.pop(key, None)
            # do not pop task: let it be GC; caller may still hold handle
            try:
                payload, ttl_sec = self._build_persist_payload_locked()
            except (ValueError, TypeError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：构建持久化 payload 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="forward_state:clear_pending_persist_payload_build_failed",
                    site="forward_state.clear_pending.build_persist_payload",
                    reason="clear_pending_persist_payload_build_failed",
                    原因=type(e).__name__,
                )
                payload = None

        if payload is not None:
            await self._persist_pending_best_effort(payload, ttl_sec)

    async def mark_pending(self, key: Key, kind: str) -> None:
        now = self._now()
        ttl = self._ttl()
        payload: dict | None = None
        ttl_sec: int = int(max(30.0, float(self._max_age()) + 60.0))
        async with self._lock:
            k = self.key(key[0], key[1], key[2] if len(key) == 3 else "")
            normalized_kind = str(kind or "sub").strip() or "sub"
            current = self._pending.get(k)
            generation = int(current.generation) if current and str(current.kind) == normalized_kind else self._next_generation_locked()
            self._pending[k] = PendingItem(kind=normalized_kind, start_ts=now, exp_ts=(now + ttl), generation=generation)
            self._task_kind[k] = normalized_kind
            try:
                payload, ttl_sec = self._build_persist_payload_locked()
            except (ValueError, TypeError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：构建持久化 payload 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="forward_state:mark_pending_persist_payload_build_failed",
                    site="forward_state.mark_pending.build_persist_payload",
                    reason="mark_pending_persist_payload_build_failed",
                    原因=type(e).__name__,
                )
                payload = None

        if payload is not None:
            await self._persist_pending_best_effort(payload, ttl_sec)

    async def claim_pending(self, key: Key, kind: str) -> PendingClaim | bool:
        """Atomically claim a pending slot for ``key`` and ``kind``.

        Returns a truthy ``PendingClaim`` when the caller owns a new claim and
        may schedule a background task. Returns ``False`` when an active
        same-kind pending item already exists; in that case the TTL is
        refreshed and callers should merge the request without scheduling a
        duplicate task.
        """
        k = self.key(key[0], key[1], key[2] if len(key) == 3 else "")
        normalized_kind = str(kind or "sub").strip() or "sub"
        now = self._now()
        ttl = self._ttl()
        max_age = self._max_age()
        payload: dict | None = None
        ttl_sec: int = int(max(30.0, float(max_age) + 60.0))
        claimed: PendingClaim | bool = True

        async with self._lock:
            current = self._pending.get(k)
            if current and str(current.kind) == normalized_kind and (now - float(current.start_ts)) <= max_age and float(current.exp_ts) > now:
                self._pending[k] = PendingItem(
                    kind=normalized_kind,
                    start_ts=current.start_ts,
                    exp_ts=(now + ttl),
                    generation=int(current.generation),
                )
                self._task_kind[k] = normalized_kind
                claimed = False
            else:
                generation = self._next_generation_locked()
                self._pending[k] = PendingItem(kind=normalized_kind, start_ts=now, exp_ts=(now + ttl), generation=generation)
                self._task_kind[k] = normalized_kind
                claimed = PendingClaim(key=k, kind=normalized_kind, generation=generation)

            try:
                payload, ttl_sec = self._build_persist_payload_locked()
            except (ValueError, TypeError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：构建持久化 payload 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="forward_state:claim_pending_persist_payload_build_failed",
                    site="forward_state.claim_pending.build_persist_payload",
                    reason="claim_pending_persist_payload_build_failed",
                    原因=type(e).__name__,
                )
                payload = None

        if payload is not None:
            await self._persist_pending_best_effort(payload, ttl_sec)
        return claimed

    async def cancel_task(self, key: Key) -> None:
        payload: dict | None = None
        ttl_sec: int = int(max(30.0, float(self._max_age()) + 60.0))
        async with self._lock:
            t = self._tasks.pop(key, None)
            self._task_kind.pop(key, None)
            self._pending.pop(key, None)
            try:
                payload, ttl_sec = self._build_persist_payload_locked()
            except (ValueError, TypeError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：构建持久化 payload 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="forward_state:cancel_task_persist_payload_build_failed",
                    site="forward_state.cancel_task.build_persist_payload",
                    reason="cancel_task_persist_payload_build_failed",
                    原因=type(e).__name__,
                )
                payload = None

        if payload is not None:
            await self._persist_pending_best_effort(payload, ttl_sec)
        try:
            if t and not t.done():
                t.cancel()
        except (RuntimeError, ValueError) as e:
            _warn_state_once(
                "⚠️ 非关键异常已忽略：取消任务失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                key="forward_state:cancel_task_cancel_failed",
                site="forward_state.cancel_task.cancel_background_task",
                reason="cancel_task_cancel_failed",
                pending_key=str(key),
                原因=type(e).__name__,
            )
            pass

    def pending_active(self, key: Key, *, kind: Optional[str] = None) -> bool:
        """Check pending (sync, best-effort).

        This is intentionally lock-free: it is used in FastAPI handlers and we
        prefer a slightly stale read over awaiting a lock.
        """
        key = self._unique_pending_key(key)
        it = self._pending.get(key)
        if not it:
            return False
        now = self._now()
        if (now - float(it.start_ts)) > self._max_age():
            # stale, best-effort delete
            try:
                self._pending.pop(key, None)
                self._task_kind.pop(key, None)
            except (KeyError, ValueError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：清理过期 pending 条目失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="forward_state:pending_active_stale_cleanup_failed",
                    site="forward_state.pending_active.cleanup_stale_pending",
                    reason="pending_active_stale_cleanup_failed",
                    pending_key=str(key),
                    原因=type(e).__name__,
                )
                pass
            return False
        if float(it.exp_ts) <= now:
            try:
                self._pending.pop(key, None)
                self._task_kind.pop(key, None)
            except (KeyError, ValueError) as e:
                _warn_state_once(
                    "⚠️ 非关键异常已忽略：清理过期 pending 条目失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="forward_state:pending_active_expired_cleanup_failed",
                    site="forward_state.pending_active.cleanup_expired_pending",
                    reason="pending_active_expired_cleanup_failed",
                    pending_key=str(key),
                    原因=type(e).__name__,
                )
                pass
            return False
        if kind and (str(kind) != str(it.kind)):
            return False
        return True

    def _unique_pending_key(self, key: Key) -> Key | None:
        if len(key) == 3:
            return key
        candidates = [item for item in self._pending if item[:2] == key]
        return candidates[0] if len(candidates) == 1 else None

    def task_kind(self, key: Key) -> str:
        return str(self._task_kind.get(self._unique_pending_key(key)) or "")

    async def _tick_loop(self) -> None:
        hb = max(0.5, self._hb())
        ttl = self._ttl()
        max_age = self._max_age()

        while True:
            await asyncio.sleep(hb)
            now = self._now()

            payload: dict | None = None
            ttl_sec: int = int(max(30.0, float(self._max_age()) + 60.0))

            async with self._lock:
                # Drop finished tasks
                dead = [k for k, t in self._tasks.items() if not t or t.done()]
                for k in dead:
                    self._tasks.pop(k, None)
                    self._task_kind.pop(k, None)

                # Refresh exp_ts for active tasks and clean stale pendings
                for k, it in list(self._pending.items()):
                    if (now - float(it.start_ts)) > float(max_age):
                        self._pending.pop(k, None)
                        continue
                    t = self._tasks.get(k)
                    if t and (not t.done()):
                        # Extend while task is still running
                        it.exp_ts = now + float(ttl)
                        continue
                    # No active task: respect exp_ts
                    if float(it.exp_ts) <= now:
                        self._pending.pop(k, None)

                # Persist occasionally (avoid blocking the loop + reduce sqlite churn).
                if (now - float(self._last_persist_ts)) >= max(5.0, float(hb) * 3.0):
                    try:
                        payload, ttl_sec = self._build_persist_payload_locked()
                        self._last_persist_ts = float(now)
                    except (ValueError, TypeError) as e:
                        _warn_state_once(
                            "⚠️ 非关键异常已忽略：构建持久化 payload 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                            key="forward_state:tick_loop_persist_payload_build_failed",
                            site="forward_state._tick_loop.build_persist_payload",
                            reason="tick_loop_persist_payload_build_failed",
                            原因=type(e).__name__,
                        )
                        payload = None

            if payload is not None:
                try:
                    await self._persist_pending_best_effort(payload, ttl_sec)
                except (OSError, IOError, ValueError) as e:
                    _warn_state_once(
                        "⚠️ 非关键异常已忽略：持久化 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        key="forward_state:tick_loop_persist_failed",
                        site="forward_state._tick_loop.persist_pending",
                        reason="tick_loop_persist_failed",
                        原因=type(e).__name__,
                    )
                    pass


def get_token_expiry() -> float | None:
    """Best-effort token expiry/age hint for UI.

    The MediaHelp token format does not expose an explicit expiry in this repo.
    We return the token issue timestamp when available, otherwise None.
    """
    try:
        from .auth_state import get_mediahelp_state

        st = get_mediahelp_state()
        if getattr(st, "token", None):
            t = float(getattr(st, "token_time", 0.0) or 0.0)
            return t if t > 0 else None
        return None
    except Exception:
        _warn_state_once(
            "⚠️ 已忽略异常并继续执行：get_token_expiry 内部发生异常，已降级继续（不影响主流程）。"
            "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="forward_state:get_token_expiry_failed",
            site="get_token_expiry",
            reason="get_token_expiry_failed",
        )
        return None
