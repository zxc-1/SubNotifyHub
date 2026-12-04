"""Cloud115: confirm-submit flow for offline links extracted from a Telegram document.

Design goals (per user request):
- File ingestion (download + parse) is handled in dispatcher.
- This module only handles the inline-keyboard confirmation callbacks.
- User-facing messages are *edited in place* (no additional chat spam for the confirm step).
- Offline submission logic reuses the existing Cloud115 offline flow (dir picker + receipts).
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, SupportsIndex

import httpx

from core.logging import get_biz_logger
from core.metrics import metrics
from ports.settings_provider import get_settings
from ports.tg_bot_api import (
    tg_answer_callback,
    tg_clear_keyboard,
    tg_delete_message,
    tg_edit_message,
    tg_edit_message_clear_kb,
    tg_edit_message_kb,
    tg_send_message_ret,
)
from tg_bot.common.outmsg import TgOutMessage
from tg_bot.common.session_manager import SESSION_MANAGER

biz = get_biz_logger(__name__)


FILE_SCOPE = "115file"


def get_lixian_dir_pick_mode(user_id: int) -> str:
    from tg_bot.storage.tables.user_settings import get_lixian_dir_pick_mode as _get_lixian_dir_pick_mode

    return str(_get_lixian_dir_pick_mode(int(user_id or 0)) or "default")


def _file_cb_prefix() -> str:
    from tg_bot.callbacks.prefixes import CBPrefix

    return str(CBPrefix.C115_FILE)


class _LiveFilePrefix(str):
    def __new__(cls) -> "_LiveFilePrefix":
        return str.__new__(cls, _file_cb_prefix())

    def _value(self) -> str:
        return _file_cb_prefix()

    def __getattribute__(self, name: str):
        if name.startswith("_"):
            return super().__getattribute__(name)
        value = super().__getattribute__("_value")()
        attr = getattr(value, name, None)
        if attr is not None:
            return attr
        return super().__getattribute__(name)

    def __str__(self) -> str:
        return self._value()

    def __repr__(self) -> str:
        return repr(self._value())

    def __format__(self, spec: str) -> str:
        return format(self._value(), spec)

    def __eq__(self, other: object) -> bool:
        return self._value() == str(other)

    def __hash__(self) -> int:
        return hash(self._value())

    def __len__(self) -> int:
        return len(self._value())

    def __iter__(self):
        return iter(self._value())

    def __getitem__(self, key):
        return self._value()[key]

    def __contains__(self, item: object) -> bool:
        return str(item) in self._value()

    def __bool__(self) -> bool:
        return bool(self._value())

    def __add__(self, other: object) -> str:
        return self._value() + str(other)

    def __radd__(self, other: object) -> str:
        return str(other) + self._value()

    def __mul__(self, count: SupportsIndex) -> str:
        return self._value() * count

    def __rmul__(self, count: SupportsIndex) -> str:
        return self._value() * count

    def __lt__(self, other: object) -> bool:
        return self._value() < str(other)

    def __le__(self, other: object) -> bool:
        return self._value() <= str(other)

    def __gt__(self, other: object) -> bool:
        return self._value() > str(other)

    def __ge__(self, other: object) -> bool:
        return self._value() >= str(other)


FILE_CB_PREFIX = _LiveFilePrefix()


def _parse_cb(data: str) -> tuple[str, str] | tuple[None, None]:
    d = str(data or "")
    prefix = _file_cb_prefix()
    if not d.startswith(prefix):
        return None, None
    rest = d[len(prefix) :]
    if ":" not in rest:
        return None, None
    action, token = rest.split(":", 1)
    return (str(action or "").strip().lower(), str(token or "").strip())


def _kb_disabled() -> dict:
    # After a click is handled, we remove the keyboard to prevent double-submit.
    return {"inline_keyboard": []}


async def _should_ask_each_dir(user_id: int) -> bool | None:
    try:
        return await asyncio.to_thread(get_lixian_dir_pick_mode, int(user_id)) == "ask"
    except Exception:
        biz.warn_once(
            "⚠️ 获取离线目录选择模式失败：本次未提交到 115。建议：检查数据库状态后重试。",
            exc_info=True,
        )
        return None


def _load_offline_flow_timeout() -> float:
    try:
        s = get_settings()
        return float(getattr(s, "CLOUD115_OFFLINE_FLOW_TIMEOUT", 30.0) or 30.0)
    except (ValueError, TypeError, AttributeError):
        biz.detail(
            "ℹ️ 获取离线提交超时配置失败：将使用默认超时 30 秒。可能原因：配置格式错误。影响：超时保护仍然生效",
            exc_info=True,
        )
        return 30.0


async def _run_offline_submit_flow(*, chat_id: int, user_id: int, urls: List[str]) -> List[TgOutMessage]:
    from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline

    flow_timeout = _load_offline_flow_timeout()
    if flow_timeout and flow_timeout > 0:
        return list(
            await asyncio.wait_for(
                handle_cloud115_offline(
                    chat_id=chat_id,
                    urls=urls,
                    wp_path_id_override=None,
                    user_id=user_id,
                ),
                timeout=flow_timeout,
            )
            or []
        )
    msgs = await handle_cloud115_offline(
        chat_id=chat_id,
        urls=urls,
        wp_path_id_override=None,
        user_id=user_id,
    )
    return list(msgs or [])


async def _submit_offline_with_placeholder(*, chat_id: int, user_id: int, urls: List[str], message_id: int) -> None:
    """Reuse dispatcher offline submission behavior while keeping the confirm step edit-only."""
    urls = [str(u or "").strip() for u in (urls or []) if str(u or "").strip()]
    if not urls:
        return

    # Mode: ask directory every time
    ask_each = await _should_ask_each_dir(user_id)
    if ask_each is None:
        await _render_submit_receipt(
            chat_id=chat_id,
            message_id=message_id,
            first=TgOutMessage.plain("❌ 无法读取离线目录设置，本次未提交到 115。请稍后重新发送文件；如持续失败，请联系管理员检查数据库。"),
        )
        return

    if ask_each:
        from tg_bot.features.cloud115.offdir_picker import start_offdir_picker

        try:
            await tg_edit_message(chat_id, message_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在加载目录…")
        except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
            biz.warn_once(
                "ℹ️ 编辑目录加载提示失败：将继续执行目录选择流程。影响：用户可能看不到进度提示。建议："
                "如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc=e,
            )
        await start_offdir_picker(
            chat_id=chat_id,
            user_id=user_id,
            urls=urls,
            edit_message_id=(message_id or None),
        )
        return

    # Default: submit to current configured directory
    try:
        await tg_edit_message(chat_id, message_id, f"📥 ⏳ 已收到 {len(urls)} 条离线任务，正在提交到 115…")
    except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
        biz.warn_once(
            "ℹ️ 编辑离线提交提示失败：将继续提交。影响：用户可能看不到进度提示。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )

    try:
        msgs = await _run_offline_submit_flow(chat_id=chat_id, user_id=user_id, urls=urls)
    except asyncio.TimeoutError:
        msgs = [TgOutMessage.plain("❌ 提交离线任务超时（30s+）。可能是 DB 锁/网络问题；请稍后重试或查看日志。")]
    except Exception:
        # Never leak raw Python exception text; keep user-facing msg stable.
        biz.fail(
            "❌ 提交离线任务失败：发生未预期异常（任务可能已部分提交到 115）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
            exc_info=True,
        )
        metrics.inc("cloud115_offline_error")
        msgs = [
            TgOutMessage.plain(
                "❌ 离线任务处理失败：内部错误（已记录日志）。\n"
                "可能影响：部分任务可能已提交到 115。\n"
                "建议：请先用 /queue 查看离线队列；如需排查请联系管理员并提供发生时间与截图。"
            )
        ]

    if not msgs:
        msgs = [TgOutMessage.plain("ℹ️ 已处理（无回执输出）")]

    # Edit placeholder with the first message, then send the rest (preserve legacy behavior)
    first, rest = msgs[0], msgs[1:]
    await _render_submit_receipt(chat_id=chat_id, message_id=message_id, first=first)
    for m in rest or []:
        await tg_send_message_ret(chat_id, m.text, reply_markup=m.reply_markup)


# 和 offdir_picker._render_submit_receipt 是同一件事；两边各写一份是因为两个模块取 Telegram 接口的方式不同（这里直接导入，
# 那边每次现取模块），测试各自按自己的方式替换，合到一处会让其中一边的替换落空
async def _render_submit_receipt(*, chat_id: int, message_id: int, first: TgOutMessage) -> None:
    """首条回执写回占位消息。编辑结果说不准（返回 None）时任务已经提交了：改发一条新回执、删掉占位消息，
    不然占位消息可能一直停在「正在提交…」，用户以为没提交又发一次文件。"""
    if first.reply_markup:
        edit_ok = await tg_edit_message_kb(chat_id, message_id, first.text, reply_markup=first.reply_markup)
    else:
        edit_ok = await tg_edit_message(chat_id, message_id, first.text)
    if edit_ok is not None:
        return
    sent_mid = await tg_send_message_ret(chat_id, first.text, reply_markup=first.reply_markup)
    if not sent_mid:
        biz.warn_once(
            "⚠️ 离线回执编辑结果不明，改发新回执也没发出去：任务已经提交，占位消息可能还停在「正在提交…」。建议：用 /queue 看离线队列，不要重复提交。",
            key=f"cloud115:file_receipt_resend_failed:{chat_id}:{message_id}",
            chat_id=int(chat_id),
            message_id=int(message_id),
        )
        return
    biz.warn_once(
        "⚠️ 离线回执编辑结果不明：已改发一条新回执，接着删掉占位消息（它可能已经改成回执，也可能还停在「正在提交…」）。无需操作。",
        key=f"cloud115:file_receipt_resent:{chat_id}:{message_id}",
        chat_id=int(chat_id),
        message_id=int(message_id),
        new_message_id=int(sent_mid),
    )
    if int(sent_mid) != int(message_id):
        await _delete_replaced_placeholder(chat_id=chat_id, message_id=message_id, new_message_id=int(sent_mid))


async def _delete_replaced_placeholder(*, chat_id: int, message_id: int, new_message_id: int) -> None:
    try:
        await tg_delete_message(chat_id, message_id)
    except Exception:
        biz.warn_once(
            "⚠️ 改发离线回执后删除占位消息失败：聊天里会多一条旧消息，以新发的那条回执为准；不影响已经提交的任务，不要重复提交。",
            key=f"cloud115:file_receipt_resent_delete_failed:{chat_id}:{message_id}",
            chat_id=int(chat_id),
            message_id=int(message_id),
            new_message_id=int(new_message_id),
            exc_info=True,
        )


async def _handle_file_cancel(*, chat_id: int, message_id: int, qid: str, user_id: int, total: int) -> None:
    try:
        await tg_edit_message_clear_kb(chat_id, message_id, "已取消提交。你可以修改文件内容后重新发送。")
    except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
        biz.warn_once(
            "ℹ️ 编辑取消消息失败：可能是消息已被删除。影响：用户可能看不到取消提示。建议：如需排查请查看 "
            "traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )
    if qid:
        await tg_answer_callback(qid, "已取消")
    biz.ok("✅ 已取消文件离线提交：用户已确认取消，本次不会提交任何离线任务。无需操作。", 聊天ID=chat_id, 用户ID=user_id, 总数=total)


async def _handle_file_empty_urls(*, chat_id: int, message_id: int, user_id: int) -> None:
    try:
        await tg_edit_message_clear_kb(
            chat_id,
            message_id,
            "⚠️ 未识别到可提交的离线链接（magnet/ed2k/thunder）。\n建议：确认链接完整，磁力不要被换行截断。",
        )
    except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
        biz.warn_once(
            "ℹ️ 编辑空链接提示失败：可能是消息已被删除。影响：用户可能看不到提示。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )
    biz.warn("⚠️ 未发现可提交链接：文件解析后未识别到 magnet/ed2k 等离线链接。建议检查文件内容是否包含完整链接。", 聊天ID=chat_id, 用户ID=user_id)


async def _handle_file_submit(*, chat_id: int, message_id: int, qid: str, user_id: int, urls: List[str]) -> None:
    if qid:
        await tg_answer_callback(qid, "开始提交")
    if not urls:
        await _handle_file_empty_urls(chat_id=chat_id, message_id=message_id, user_id=user_id)
        return
    try:
        await tg_edit_message_clear_kb(chat_id, message_id, f"🚀 开始提交离线任务：共 {len(urls)} 条（将自动去重）")
    except (httpx.HTTPError, asyncio.TimeoutError, OSError) as e:
        biz.warn_once(
            "ℹ️ 编辑开始提交提示失败：将继续提交。影响：用户可能看不到开始提示。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=e,
        )
    biz.ok("✅ 已确认提交文件离线任务：将按去重规则提交到 115。无需操作。", 聊天ID=chat_id, 用户ID=user_id, 总数=len(urls))
    await _submit_offline_with_placeholder(chat_id=chat_id, user_id=user_id, urls=urls, message_id=message_id)


async def _process_115file_callback(cb: Dict[str, Any]) -> None:
    """Handle confirm buttons for file->offline flow."""
    data = str(cb.get("data") or "")
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = (msg.get("chat") or {}) if isinstance(msg, dict) else {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    user = cb.get("from") or {}
    user_id = int(user.get("id") or 0) if isinstance(user, dict) else 0

    action, token = _parse_cb(data)
    if not action or not token:
        if qid:
            await tg_answer_callback(qid, "无效操作")
        return

    meta = await SESSION_MANAGER.require_callback(
        FILE_SCOPE,
        token,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=tg_answer_callback,
        clear_keyboard=tg_clear_keyboard,
        expire_text="会话已过期，请重新发送文件",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
    )
    if not meta:
        # require_callback already answered and cleared kb.
        return

    # Prevent double click: pop session early (best-effort)
    SESSION_MANAGER.pop(FILE_SCOPE, token)

    urls = list(meta.get("urls") or []) if isinstance(meta, dict) else []
    try:
        total = int(meta.get("total") or 0)
    except (ValueError, TypeError):
        total = len(urls)

    if action == "cancel":
        await _handle_file_cancel(chat_id=chat_id, message_id=message_id, qid=qid, user_id=user_id, total=total)
        return

    if action != "submit":
        if qid:
            await tg_answer_callback(qid, "无效操作")
        return
    await _handle_file_submit(chat_id=chat_id, message_id=message_id, qid=qid, user_id=user_id, urls=urls)


__all__ = [
    "FILE_CB_PREFIX",
    "FILE_SCOPE",
    "_process_115file_callback",
]


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
