"""Unified in-memory sessions for TG inline-keyboard flows.

This project historically had several per-flow dicts like:
- token -> {ts, chat_id, user_id, ...}
with hand-rolled TTL cleanup, owner checks, and expired handling.

SessionManager centralizes:
- TTL (sliding or fixed)
- cleanup policy
- owner (chat_id/user_id) validation
- expired => clear keyboard (best-effort)

Implementation is intentionally tiny and dependency-light.
"""

from __future__ import annotations

import itertools
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

from ..storage.tables import sessions as sessions_tbl

biz = get_biz_logger(__name__)


AnswerFn = Callable[[str, str, bool], Awaitable[None]]
ClearKbFn = Callable[[int, int], Awaitable[None]]
_MISSING = object()


class _PersistentSessionData(dict):
    def __init__(self, manager: "SessionManager", scope: str, token: str, data: Dict[str, Any]) -> None:
        super().__init__(data or {})
        self._manager = manager
        self._scope = scope
        self._token = token

    def _commit(self) -> None:
        self._manager.set_data(self._scope, self._token, dict(self))

    def __setitem__(self, key: Any, value: Any) -> None:
        super().__setitem__(key, value)
        self._commit()

    def __delitem__(self, key: Any) -> None:
        super().__delitem__(key)
        self._commit()

    def clear(self) -> None:
        super().clear()
        self._commit()

    def pop(self, key: Any, default: Any = _MISSING) -> Any:
        if default is _MISSING:
            value = super().pop(key)
        else:
            value = super().pop(key, default)
        self._commit()
        return value

    def popitem(self) -> tuple[Any, Any]:
        value = super().popitem()
        self._commit()
        return value

    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key in self:
            return super().get(key)
        value = super().setdefault(key, default)
        self._commit()
        return value

    def update(self, *args: Any, **kwargs: Any) -> None:
        super().update(*args, **kwargs)
        self._commit()


@dataclass
class SessionItem:
    scope: str
    token: str
    chat_id: int
    user_id: int
    message_id: int
    data: Dict[str, Any]
    ttl_sec: int
    sliding: bool
    created_ts: float
    touched_ts: float
    exp_ts: float


class SessionManager:
    def __init__(
        self,
        *,
        cleanup_interval_sec: float = 30.0,
        scan_cap_per_cleanup: int = 800,
    ) -> None:
        self._items: Dict[str, SessionItem] = {}
        self._lock = threading.Lock()
        self._cleanup_interval_sec = float(cleanup_interval_sec)
        self._scan_cap_per_cleanup = int(scan_cap_per_cleanup)
        self._last_cleanup_ts = 0.0

    @staticmethod
    def _key(scope: str, token: str) -> str:
        # token must NOT contain '|'
        return f"{scope}|{token}"

    def _now(self) -> float:
        return time.time()

    def _use_sqlite(self) -> bool:
        try:
            v = str(get_settings().TG_SESSION_STORE or "").strip().lower()
            return v == "sqlite"
        except Exception:
            biz.detail(
                "ℹ️ 获取会话存储配置失败：无法读取 TG_SESSION_STORE 设置。可能原因：配置未初始化或环境变量缺失。影响：将使用内存存储，重启后会话丢失",
                exc_info=True,
            )
            return False

    def cleanup(self) -> int:
        """Remove expired sessions (best-effort bounded scan)."""
        now = self._now()
        if self._use_sqlite():
            try:
                sessions_tbl.cleanup_expired(limit=int(self._scan_cap_per_cleanup))
            except Exception:
                biz.detail(
                    "ℹ️ 清理过期会话失败：无法从 SQLite 删除过期会话记录。可能原因：数据库连接失败或表结构异常。影响：过期会话可能占用额外存储空间",
                    exc_info=True,
                )
                pass
        with self._lock:
            if (now - self._last_cleanup_ts) < self._cleanup_interval_sec:
                return 0
            self._last_cleanup_ts = now

            dead_keys = []
            # bounded scan to avoid O(n) copy of the whole dict
            # IMPORTANT: rotate scanned live keys to the end so we don't keep scanning only the oldest/hottest prefix.
            keys = [k for k in itertools.islice(self._items.keys(), max(0, int(self._scan_cap_per_cleanup)))]
            for k in keys:
                it = self._items.get(k)
                if not it:
                    continue
                if it.exp_ts <= now:
                    dead_keys.append(k)
                    continue
                # Move scanned live key to the end so over multiple cleanups we cover the whole dict.
                try:
                    self._items[k] = self._items.pop(k)
                except Exception:
                    biz.detail(
                        "ℹ️ 会话键移动失败：无法将会话移动到字典末尾。可能原因：并发修改或键已被删除。影响：清理扫描可能不均匀",
                        exc_info=True,
                    )
                    pass

            for k in dead_keys:
                self._items.pop(k, None)

            return len(dead_keys)

    def create(
        self,
        scope: str,
        *,
        chat_id: int,
        user_id: int,
        message_id: int = 0,
        data: Optional[Dict[str, Any]] = None,
        ttl_sec: int = 10 * 60,
        token: Optional[str] = None,
        sliding: bool = True,
    ) -> str:
        """Create a session and return its token."""
        self.cleanup()
        tok = (token or "").strip() or uuid.uuid4().hex[:8]
        # Avoid separator conflicts
        tok = tok.replace("|", "_")
        now = self._now()
        ttl = int(ttl_sec) if int(ttl_sec) > 0 else 60

        it = SessionItem(
            scope=str(scope or "").strip() or "default",
            token=tok,
            chat_id=int(chat_id or 0),
            user_id=int(user_id or 0),
            message_id=int(message_id or 0),
            data=dict(data or {}),
            ttl_sec=ttl,
            sliding=bool(sliding),
            created_ts=now,
            touched_ts=now,
            exp_ts=(now + ttl),
        )
        with self._lock:
            self._items[self._key(it.scope, it.token)] = it

        if self._use_sqlite():
            try:
                sessions_tbl.upsert_session(
                    scope=it.scope,
                    token=it.token,
                    chat_id=it.chat_id,
                    user_id=it.user_id,
                    message_id=it.message_id,
                    data=it.data,
                    ttl_sec=it.ttl_sec,
                    sliding=it.sliding,
                    created_ts=it.created_ts,
                    touched_ts=it.touched_ts,
                    exp_ts=it.exp_ts,
                )
            except Exception:
                biz.detail(
                    "ℹ️ 会话持久化失败：无法将会话保存到 SQLite。可能原因：数据库连接失败或磁盘空间不足。影响：会话仅存在于内存，重启后丢失",
                    exc_info=True,
                )
                pass

        return tok

    def get_item(self, scope: str, token: str, touch: bool = True) -> Optional[SessionItem]:
        self.cleanup()
        k = self._key(str(scope or "").strip() or "default", str(token or "").strip())
        now = self._now()
        with self._lock:
            it = self._items.get(k)
            if not it and self._use_sqlite():
                try:
                    row = sessions_tbl.get_session(str(scope or "").strip() or "default", str(token or "").strip())
                    if row:
                        it = SessionItem(
                            scope=str(row.get("scope") or "default"),
                            token=str(row.get("token") or ""),
                            chat_id=int(row.get("chat_id") or 0),
                            user_id=int(row.get("user_id") or 0),
                            message_id=int(row.get("message_id") or 0),
                            data=dict(row.get("data") or {}),
                            ttl_sec=int(row.get("ttl_sec") or 60),
                            sliding=bool(row.get("sliding")),
                            created_ts=float(row.get("created_ts") or 0),
                            touched_ts=float(row.get("touched_ts") or 0),
                            exp_ts=float(row.get("exp_ts") or 0),
                        )
                        self._items[self._key(it.scope, it.token)] = it
                except Exception:
                    biz.detail(
                        "ℹ️ 从 SQLite 获取会话失败：无法读取持久化的会话数据。可能原因：数据库连接失败或数据格式损坏。影响：该会话将被视为不存在",
                        exc_info=True,
                    )
                    it = None
            if not it:
                return None
            if it.exp_ts <= now:
                self._items.pop(k, None)
                return None
            if touch:
                it.touched_ts = now
                if it.sliding:
                    it.exp_ts = now + int(it.ttl_sec or 60)

            if touch and self._use_sqlite():
                try:
                    sessions_tbl.upsert_session(
                        scope=it.scope,
                        token=it.token,
                        chat_id=it.chat_id,
                        user_id=it.user_id,
                        message_id=it.message_id,
                        data=it.data,
                        ttl_sec=it.ttl_sec,
                        sliding=it.sliding,
                        created_ts=it.created_ts,
                        touched_ts=it.touched_ts,
                        exp_ts=it.exp_ts,
                    )
                except Exception:
                    biz.detail(
                        "ℹ️ 更新会话触摸时间失败：无法将会话活跃时间同步到 SQLite。可能原因：数据库连接失败或并发冲突。影响：会话过期时间可能不准确",
                        exc_info=True,
                    )
                    pass

            return it

    def find_active_by_owner(self, scope: str, *, chat_id: int, user_id: int) -> Optional[SessionItem]:
        """Find the latest non-expired session for (scope, chat_id, user_id).

        This is used by flows that want to *resume/merge* an existing inline
        keyboard session instead of creating multiple concurrent sessions.
        """
        self.cleanup()
        sc = str(scope or "").strip() or "default"
        now = self._now()
        best: Optional[SessionItem] = None

        with self._lock:
            for it in self._items.values():
                if it.exp_ts <= now:
                    continue
                if it.scope != sc:
                    continue
                if int(it.chat_id or 0) != int(chat_id or 0) or int(it.user_id or 0) != int(user_id or 0):
                    continue
                if best is None or float(it.touched_ts or 0) > float(best.touched_ts or 0):
                    best = it

        if best:
            return best

        if self._use_sqlite():
            try:
                row = sessions_tbl.find_latest_session(sc, int(chat_id), int(user_id))
            except Exception:
                biz.detail(
                    "ℹ️ 从 SQLite 查找会话失败：无法按用户查找会话记录。可能原因：数据库连接失败或查询语句不兼容。影响：将无法复用已有会话,可能出现重复弹窗",
                    scope=sc,
                    chat_id=int(chat_id),
                    user_id=int(user_id),
                    exc_info=True,
                )
                row = None
            if row:
                it = SessionItem(
                    scope=str(row.get("scope") or sc),
                    token=str(row.get("token") or ""),
                    chat_id=int(row.get("chat_id") or 0),
                    user_id=int(row.get("user_id") or 0),
                    message_id=int(row.get("message_id") or 0),
                    data=dict(row.get("data") or {}),
                    ttl_sec=int(row.get("ttl_sec") or 60),
                    sliding=bool(row.get("sliding")),
                    created_ts=float(row.get("created_ts") or 0),
                    touched_ts=float(row.get("touched_ts") or 0),
                    exp_ts=float(row.get("exp_ts") or 0),
                )
                with self._lock:
                    self._items[self._key(it.scope, it.token)] = it
                return it
        return None

    def pop(self, scope: str, token: str) -> Optional[SessionItem]:
        k = self._key(str(scope or "").strip() or "default", str(token or "").strip())
        with self._lock:
            it = self._items.pop(k, None)
        if self._use_sqlite():
            try:
                sessions_tbl.delete_session(str(scope or "").strip() or "default", str(token or "").strip())
            except Exception:
                biz.detail(
                    "ℹ️ 删除会话失败：无法从 SQLite 删除会话记录。可能原因：数据库连接失败或记录不存在。影响：会话可能在数据库中残留",
                    exc_info=True,
                )
                pass
        return it

    def set_data(self, scope: str, token: str, data: Dict[str, Any]) -> bool:
        it = self.get_item(scope, token, touch=True)
        if not it:
            return False
        with self._lock:
            # re-fetch to avoid replacing removed items
            k = self._key(it.scope, it.token)
            it2 = self._items.get(k)
            if not it2:
                return False
            it2.data = dict(data or {})
            it2.touched_ts = self._now()
            if it2.sliding:
                it2.exp_ts = it2.touched_ts + int(it2.ttl_sec or 60)

            if self._use_sqlite():
                try:
                    sessions_tbl.upsert_session(
                        scope=it2.scope,
                        token=it2.token,
                        chat_id=it2.chat_id,
                        user_id=it2.user_id,
                        message_id=it2.message_id,
                        data=it2.data,
                        ttl_sec=it2.ttl_sec,
                        sliding=it2.sliding,
                        created_ts=it2.created_ts,
                        touched_ts=it2.touched_ts,
                        exp_ts=it2.exp_ts,
                    )
                except Exception:
                    biz.detail(
                        "ℹ️ 更新会话数据失败：无法将会话数据同步到 SQLite。可能原因：数据库连接失败或数据格式错误。影响：会话数据可能不一致",
                        exc_info=True,
                    )
                    pass
            return True

    async def require_callback(
        self,
        scope: str,
        token: str,
        *,
        chat_id: int,
        user_id: int,
        message_id: int,
        qid: str,
        answer_cb: AnswerFn,
        clear_keyboard: ClearKbFn,
        expire_text: str = "已过期",
        forbid_text: str = "无权限",
        clear_on_expire: bool = True,
        touch: bool = True,
        show_alert: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Validate session for a callback query.

        - missing/expired: answer + (optional) clear keyboard
        - owner mismatch: answer forbid
        """
        tok = str(token or "").strip()
        if not tok:
            try:
                await answer_cb(str(qid or ""), "无效", bool(show_alert))
            except Exception:
                biz.detail(
                    "ℹ️ 回调应答失败：无法向用户发送无效会话提示。可能原因：网络连接问题或 Telegram API 限流。影响：用户可能看不到提示信息",
                    exc_info=True,
                )
                pass
            return None

        it = self.get_item(scope, tok, touch=False)
        if not it:
            try:
                await answer_cb(str(qid or ""), str(expire_text or "已过期"), bool(show_alert))
            except Exception:
                biz.detail(
                    "ℹ️ 过期回调应答失败：无法向用户发送会话过期提示。可能原因：网络连接问题或 Telegram API 限流。影响：用户可能看不到过期提示",
                    exc_info=True,
                )
                pass
            if clear_on_expire:
                try:
                    await clear_keyboard(int(chat_id or 0), int(message_id or 0))
                except Exception:
                    biz.detail(
                        "ℹ️ 清除过期会话键盘失败：无法移除消息的内联键盘。可能原因：消息已被删除或不是机器人发送的消息。影响：过期的按钮可能仍然可点击",
                        exc_info=True,
                    )
                    pass
            return None

        if int(it.chat_id or 0) != int(chat_id or 0) or int(it.user_id or 0) != int(user_id or 0):
            try:
                await answer_cb(str(qid or ""), str(forbid_text or "无权限"), True)
            except Exception:
                biz.detail(
                    "ℹ️ 权限拒绝回调应答失败：无法向用户发送无权限提示。可能原因：网络连接问题或 Telegram API 限流。影响：用户可能看不到权限拒绝提示",
                    exc_info=True,
                )
                pass
            return None

        if touch:
            touched = self.get_item(scope, tok, touch=True)
            if not touched:
                try:
                    await answer_cb(str(qid or ""), str(expire_text or "已过期"), bool(show_alert))
                except Exception:
                    biz.detail(
                        "ℹ️ 过期回调应答失败：无法向用户发送会话过期提示。可能原因：网络连接问题或 Telegram API 限流。影响：用户可能看不到过期提示",
                        exc_info=True,
                    )
                    pass
                return None
            it = touched

        # Make sure we remember the actual message_id (some flows create sessions
        # before message_id is known).
        if int(message_id or 0) > 0 and int(it.message_id or 0) <= 0:
            it.message_id = int(message_id)

        return _PersistentSessionData(self, it.scope, it.token, it.data)


# One global manager for all scopes.
SESSION_MANAGER = SessionManager()
