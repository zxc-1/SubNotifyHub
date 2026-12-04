"""Telegram progress message helper.

Goal
----
For heavy operations (20s/60s), users must see continuous progress instead of a
stuck spinner.

Rules
-----
- No silent swallow: any edit/send failure should be logged.
- Keep traffic reasonable: throttle edits to avoid 429.
- Final receipt (done_ok / done_fail / finish_with_kb) is written once: an unclear
  edit result is resent as a new message (see tg_bot/common/receipt.py), and later
  progress updates (heartbeat, budget notices) no longer touch the message.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Optional

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_edit_message_clear_kb, tg_edit_message_kb, tg_send_message_ret
from tg_bot.common.receipt import deliver_receipt

biz = get_biz_logger(__name__)


def _now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class TgProgressMessage:
    chat_id: int
    message_id: int
    job_id: str
    title: str

    _created_ms: int
    _last_edit_ms: int
    _last_text: str
    _lock: asyncio.Lock
    _last_reply_markup_key: str = ""
    # 最终回执写过（或尝试写过）以后为 True：进度更新不再改这条消息。
    _finished: bool = False

    @classmethod
    async def ensure(
        cls,
        *,
        chat_id: int,
        message_id: Optional[int],
        job_id: str,
        title: str,
        initial: str,
    ) -> "TgProgressMessage":
        """Ensure a placeholder message exists.

        If message_id is provided, try to edit it. Otherwise, send a new one.
        """

        text0 = cls._fmt(title=title, job_id=job_id, body=initial)
        mid = int(message_id or 0)
        if mid:
            try:
                edit_ok = await tg_edit_message_clear_kb(int(chat_id), int(mid), text0)
                last_text = text0 if edit_ok is True else ""
                last_edit_ms = _now_ms() if edit_ok is True else 0
                last_reply_markup_key = cls._reply_markup_key({"inline_keyboard": []}) if edit_ok is True else ""
                return cls(int(chat_id), int(mid), str(job_id), str(title), _now_ms(), last_edit_ms, last_text, asyncio.Lock(), last_reply_markup_key)
            except Exception:
                biz.warn(
                    "⚠️ 复用会话消息失败：将改为发送新消息（不影响主流程）。建议：检查消息是否已删除/权限是否不足/是否触发 429。",
                    chat_id=int(chat_id),
                    message_id=int(mid),
                    exc_info=True,
                )

        try:
            mid2 = await tg_send_message_ret(int(chat_id), text0)
        except Exception:
            biz.fail(
                "❌ 发送进度消息失败：无法向 Telegram 发送占位消息。影响：用户看不到进度提示。建议：检查 "
                "TG_BOT_TOKEN 是否配置、出网网络/代理是否可用、以及机器人是否有发言权限。",
                chat_id=int(chat_id),
                exc_info=True,
            )
            # No message id; return a dummy object to keep callers running.
            return cls(int(chat_id), 0, str(job_id), str(title), _now_ms(), 0, "", asyncio.Lock())

        if mid2 is None:
            biz.fail(
                "❌ 发送进度消息失败：Telegram 未返回有效 message_id。影响：用户看不到进度提示。建议：检查发送响应、机器人权限和网络状态。",
                chat_id=int(chat_id),
                reason="missing_message_id",
            )
            return cls(int(chat_id), 0, str(job_id), str(title), _now_ms(), 0, "", asyncio.Lock())

        return cls(int(chat_id), int(mid2 or 0), str(job_id), str(title), _now_ms(), _now_ms(), text0, asyncio.Lock())

    @staticmethod
    def _fmt(*, title: str, job_id: str, body: str) -> str:
        ttl = str(title or "处理中").strip() or "处理中"
        body2 = str(body or "").strip()
        # User-facing progress messages should stay clean. Job IDs live in logs.
        if body2:
            return f"{ttl}\n\n{body2}".strip()
        return ttl

    @staticmethod
    def _reply_markup_key(reply_markup: dict | None) -> str:
        if reply_markup is None:
            return ""
        try:
            return json.dumps(reply_markup, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            return repr(reply_markup)

    def _elapsed_s(self) -> int:
        return max(0, int((_now_ms() - int(self._created_ms)) / 1000))

    async def set(self, body: str, *, throttle_ms: int = 900) -> None:
        """Edit progress message (throttled)."""

        if not self.message_id:
            # Can't edit; already logged during ensure.
            return

        text0 = self._fmt(title=self.title, job_id=self.job_id, body=body)
        clear_markup_key = self._reply_markup_key({"inline_keyboard": []})
        if text0 == (self._last_text or "") and (not self._last_reply_markup_key or self._last_reply_markup_key == clear_markup_key):
            return

        async with self._lock:
            if self._finished:
                return
            now = _now_ms()
            if throttle_ms and self._last_edit_ms and (now - int(self._last_edit_ms)) < int(throttle_ms):
                return
            try:
                edit_ok = await tg_edit_message_clear_kb(int(self.chat_id), int(self.message_id), text0)
            except Exception:
                biz.warn(
                    "⚠️ 更新进度消息失败：已忽略并继续执行。影响：用户可能暂时看不到最新进度。建议："
                    "检查消息是否已删除、机器人权限是否足够、以及是否触发 429 限流。",
                    chat_id=int(self.chat_id),
                    message_id=int(self.message_id),
                    exc_info=True,
                )
                return
            if edit_ok is not True:
                return
            self._last_edit_ms = now
            self._last_text = text0
            self._last_reply_markup_key = clear_markup_key

    async def set_with_kb(self, body: str, reply_markup: dict | None, *, throttle_ms: int = 900) -> None:
        """Edit progress message with keyboard (throttled)."""

        if not self.message_id:
            return

        text0 = self._fmt(title=self.title, job_id=self.job_id, body=body)
        reply_markup_key = self._reply_markup_key(reply_markup)
        if text0 == (self._last_text or "") and reply_markup_key == (self._last_reply_markup_key or ""):
            return
        async with self._lock:
            if self._finished:
                return
            now = _now_ms()
            if throttle_ms and self._last_edit_ms and (now - int(self._last_edit_ms)) < int(throttle_ms):
                return
            try:
                edit_ok = await tg_edit_message_kb(int(self.chat_id), int(self.message_id), text0, reply_markup=reply_markup)
            except Exception:
                biz.warn(
                    "⚠️ 更新进度消息键盘失败：已忽略并继续执行。影响：用户可能看不到按钮/最新进度。建议："
                    "检查消息是否已删除、机器人权限是否足够、以及是否触发 429 限流。",
                    chat_id=int(self.chat_id),
                    message_id=int(self.message_id),
                    exc_info=True,
                )
                return
            if edit_ok is not True:
                return
            self._last_edit_ms = now
            self._last_text = text0
            self._last_reply_markup_key = reply_markup_key

    async def step(self, idx: int, total: int, desc: str, *, ok: bool | None = None, throttle_ms: int = 900) -> None:
        mark = "✅" if ok is True else ("❌" if ok is False else "⏳")
        body = f"第{int(idx)}/{int(total)}步：{str(desc).strip()} {mark}\n已耗时：{self._elapsed_s()}s"
        await self.set(body, throttle_ms=throttle_ms)

    async def info(self, desc: str) -> None:
        body = f"{str(desc).strip()}\n已耗时：{self._elapsed_s()}s"
        await self.set(body)

    # done_ok / done_fail 的回执不挂进度标题：标题都是「⏳ …中」这种进行时，挂在「✅ / ❌」结果上面像是还没完。
    async def done_ok(self, desc: str) -> Optional[int]:
        body = f"✅ {str(desc).strip()}\n总耗时：{self._elapsed_s()}s"
        return await self._finish(body, None, with_keyboard=False, keep_title=False)

    async def done_fail(self, desc: str, *, reply_markup: dict | None = None) -> Optional[int]:
        """失败回执。给了 reply_markup 就保留这些按钮（比如「返回列表」好重试），不给就清掉键盘。"""
        body = f"❌ {str(desc).strip()}\n总耗时：{self._elapsed_s()}s"
        return await self._finish(body, reply_markup, with_keyboard=reply_markup is not None, keep_title=False)

    async def finish_with_kb(self, body: str, reply_markup: dict | None, *, keep_title: bool = True) -> Optional[int]:
        """把 body 和键盘作为最终回执写进进度消息（结果里带链接或按钮时用它，别用 set_with_kb 再 done_ok）。

        keep_title=False：body 本身就是一页完整结果，不再在上面挂「⏳ …中」标题；body 为空时仍写标题。
        """
        return await self._finish(body, reply_markup, with_keyboard=True, keep_title=keep_title)

    async def _finish(self, body: str, reply_markup: dict | None, *, with_keyboard: bool, keep_title: bool = True) -> Optional[int]:
        """写最终回执，返回承载回执的消息 ID（None 表示聊天里没有可靠的回执，原因已由 deliver_receipt 记告警）。

        只写一次：第二次调用直接返回 None。标记在拿锁之前打上，正在排队的进度更新拿到锁后看到标记就放弃。
        """
        if self._finished:
            biz.detail(
                "ℹ️ 进度消息已经写过最终回执，这次的回执不再写入。影响：无，聊天里保留第一次写的结果。",
                chat_id=int(self.chat_id),
                message_id=int(self.message_id or 0),
            )
            return None
        self._finished = True
        bare = "" if keep_title else str(body or "").strip()
        text0 = bare or self._fmt(title=self.title, job_id=self.job_id, body=body)
        chat_id, message_id = int(self.chat_id), int(self.message_id or 0)

        async def _edit() -> Optional[bool]:
            if with_keyboard:
                return await tg_edit_message_kb(chat_id, message_id, text0, reply_markup=reply_markup)
            return await tg_edit_message_clear_kb(chat_id, message_id, text0)

        async with self._lock:
            delivered = await deliver_receipt(
                chat_id=chat_id,
                message_id=message_id,
                text=text0,
                edit=_edit,
                scope="tg_progress",
                reply_markup=reply_markup,
                send=tg_send_message_ret,
            )
            if delivered:
                self.message_id = int(delivered)
            return delivered

    def start_heartbeat(self, *, interval_sec: float = 4.0, hint: str = "仍在处理中…") -> tuple[asyncio.Task, asyncio.Event]:
        """Start a heartbeat task that periodically refreshes the message."""

        stop = asyncio.Event()

        async def _beat() -> None:
            try:
                while not stop.is_set():
                    await asyncio.sleep(float(interval_sec))
                    if stop.is_set() or self._finished:
                        break
                    await self.info(hint)
            except asyncio.CancelledError:
                return
            except Exception:
                biz.warn_once(
                    "⚠️ 进度心跳异常：已忽略（不影响主流程）。建议：检查进度更新逻辑与 Telegram API 调用。",
                    key=f"tg_progress:heartbeat:{self.chat_id}:{self.message_id}",
                    exc_info=True,
                )

        t = asyncio.create_task(_beat(), name=f"tg_progress_heartbeat:{self.chat_id}:{self.message_id}")
        return t, stop
