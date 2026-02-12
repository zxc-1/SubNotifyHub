from __future__ import annotations

"""Cloud115 QR login flow (Telegram UI + callbacks).

Refactored out of `tg_bot/cloud115_flow_part2.py`.

IMPORTANT: Keep callback_data formats, session scopes, and TTL behavior unchanged.
"""
import logging
from core.logging import get_biz_logger
biz = get_biz_logger(__name__)


import base64
import uuid
from typing import Any, Dict, List, Optional

from . import service as core
from tg_bot.common.session_manager import SESSION_MANAGER
from ports.tg_bot_api import tg_delete_message


# TG 端可选的 115 绑定类型（扫码登录后换取 cookie 时使用的 app）。
# 注意：这里的 value 必须与 integrations.cloud115.qrcode / 115 登录端支持的 app 名一致。
_LOGIN_APP_CHOICES: List[Dict[str, str]] = [
    {"app": "alipaymini", "label": "支付宝生活"},
    {"app": "wechatmini", "label": "微信生活"},
    {"app": "android", "label": "Android"},
    {"app": "ios", "label": "iOS"},
    {"app": "tv", "label": "TV"},
    {"app": "harmony", "label": "Harmony"},
    {"app": "web", "label": "Web"},
]


def _norm_login_app(app: str, *, fallback: str = "alipaymini") -> str:
    a = str(app or "").strip().lower()
    allowed = {it.get("app") for it in _LOGIN_APP_CHOICES}
    if a in allowed:
        return a
    fb = str(fallback or "alipaymini").strip().lower() or "alipaymini"
    return fb if fb in allowed else "alipaymini"


def _login_app_label(app: str) -> str:
    a = str(app or "").strip().lower()
    for it in _LOGIN_APP_CHOICES:
        if it.get("app") == a:
            return str(it.get("label") or a)
    return a or "alipaymini"


async def _send_cloud115_qrcode(chat_id: int, user_id: int, *, app: Optional[str] = None) -> None:
    """Generate QR code using a specific app binding and send it."""
    try:
        s = core.get_settings()
        default_app = str(getattr(s, "CLOUD115_QR_APP", "alipaymini") or "alipaymini")
        app2 = _norm_login_app(app or default_app, fallback=default_app)

        # request a new qrcode
        core.log_run(core.logger, "tg115_login", chat_id=chat_id, user_id=user_id, app=app2)
        r = await core._start_qrcode_login(app=app2)
        uid = str(r.get("uid") or "").strip()
        if not uid:
            await core.tg_send_message(chat_id, "❌ 生成二维码失败")
            return

        b64 = str(r.get("qr_png_base64") or "").strip()
        if not b64:
            await core.tg_send_message(chat_id, "❌ 生成二维码失败（无图片）")
            return

        png = base64.b64decode(b64.encode("ascii"))
        kb = {
            "inline_keyboard": [
                [
                    {"text": "🔎 查询状态", "callback_data": f"{core._QR_CB_PREFIX}poll:{uid}"},
                    {"text": "🔄 重新生成", "callback_data": f"{core._QR_CB_PREFIX}refresh:{uid}"},
                ],
                [{"text": "❌ 取消", "callback_data": f"{core._QR_CB_PREFIX}cancel:{uid}"}],
            ]
        }

        caption = f"🔐 115 扫码登录（{_login_app_label(app2)}）\n请用 115 App 扫码登录。"

        mid = await core.tg_send_photo_ret(chat_id, png, caption=caption, reply_markup=kb)
        if not mid:
            # fallback to text message if photo failed
            mid = await core.tg_send_message_ret(chat_id, caption, reply_markup=kb)

        if mid:
            SESSION_MANAGER.create(
                core._QR_META_SCOPE,
                token=uid,
                chat_id=int(chat_id),
                user_id=int(user_id),
                message_id=int(mid),
                data={
                    "chat_id": int(chat_id),
                    "message_id": int(mid),
                    "user_id": int(user_id),
                    "app": app2,
                },
                ttl_sec=int(core._QR_META_TTL_SEC),
                sliding=True,
            )

        core.log_ok(core.logger, "tg115_login", chat_id=chat_id, user_id=user_id, uid=uid, app=app2)
    except Exception as e:
        biz.detail("115 二维码登录失败", exc_info=True)
        await core.tg_send_message(chat_id, f"❌ 生成二维码失败：{e}")


async def handle_cloud115_qrcode_login(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    """TG 端 115 扫码登录：先弹出登录方式按钮，再生成二维码。"""
    # NOTE: Telegram 不支持把文本消息直接“编辑成图片”。
    # 因此这里采用两步：先发一个“选择登录方式”的按钮消息；用户点选后再单独发送二维码图片。
    s = core.get_settings()
    default_app = str(getattr(s, "CLOUD115_QR_APP", "alipaymini") or "alipaymini")
    default_app = _norm_login_app(default_app, fallback="alipaymini")

    # Build keyboard
    rows: List[List[Dict[str, str]]] = []
    token = uuid.uuid4().hex
    row: List[Dict[str, str]] = []
    for it in _LOGIN_APP_CHOICES:
        app = str(it.get("app") or "").strip()
        label = str(it.get("label") or app)
        if app == default_app:
            label = f"✅ {label}"
        row.append({"text": label, "callback_data": f"{core._QRSEL_CB_PREFIX}pick:{token}:{app}"})
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([{"text": "❌ 取消", "callback_data": f"{core._QRSEL_CB_PREFIX}cancel:{token}"}])

    text = (
        "🔐 115 扫码登录\n"
        "请选择绑定类型（决定本次扫码登录绑定到哪个客户端类型）：\n"
        "- 支付宝/微信生活：更适合稳定 cookie\n"
        "- Android/iOS/TV/Web：按你的常用端选择\n\n"
        "提示：同一类型可能会顶掉该类型已登录设备。"
    )

    # Send / edit selection message
    if edit_message_id:
        await core.tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup={"inline_keyboard": rows})
        mid = edit_message_id
    else:
        mid = await core.tg_send_message_ret(chat_id, text, reply_markup={"inline_keyboard": rows})

    if mid:
        SESSION_MANAGER.create(
            core._QRSEL_META_SCOPE,
            token=token,
            chat_id=int(chat_id),
            user_id=int(user_id),
            message_id=int(mid),
            data={"chat_id": int(chat_id), "message_id": int(mid), "user_id": int(user_id), "default_app": default_app},
            ttl_sec=int(core._QRSEL_META_TTL_SEC),
            sliding=True,
        )


async def _process_115qrsel_callback(cb: Dict[str, Any]) -> None:
    data = str(cb.get("data") or "")
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = (msg.get("chat") or {}) if isinstance(msg, dict) else {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    user = cb.get("from") or {}
    user_id = int(user.get("id") or 0) if isinstance(user, dict) else 0

    if not data.startswith(core._QRSEL_CB_PREFIX):
        return

    rest = data[len(core._QRSEL_CB_PREFIX) :]
    parts = rest.split(":")
    if len(parts) < 2:
        await core.tg_answer_callback(qid, "无效操作")
        return

    action = (parts[0] or "").strip()
    token = (parts[1] or "").strip()
    app = (parts[2] or "").strip() if len(parts) >= 3 else ""

    meta = await SESSION_MANAGER.require_callback(
        core._QRSEL_META_SCOPE,
        token,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=core.tg_answer_callback,
        clear_keyboard=core.tg_clear_keyboard,
        expire_text="会话已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
    )
    if not meta:
        try:
            await core.tg_edit_message_clear_kb(chat_id, message_id, "⏱️ 会话已过期，请重新发送 /115login")
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 消息编辑]失败：无法更新消息为会话过期提示。"
                "可能原因：消息已被删除、Bot 无编辑权限、或网络问题。"
                "影响：用户可能看不到过期提示，需手动重新发起登录",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
        return

    try:
        await core.tg_answer_callback(qid, "处理中…")
    except Exception:
        biz.detail(
            "ℹ️ [Telegram 回调应答]失败：无法向用户发送'处理中'提示。"
            "可能原因：网络超时、Telegram API 限流、或回调已过期。"
            "影响：用户界面可能显示加载状态，但不影响实际操作执行",
            exc_info=True
        )

    if action == "cancel":
        SESSION_MANAGER.pop(core._QRSEL_META_SCOPE, token)
        try:
            await tg_delete_message(chat_id, message_id)
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 消息删除]失败：无法删除取消的登录选择消息。"
                "可能原因：消息已被用户删除、Bot 无删除权限、或消息 ID 无效。"
                "影响：消息会保留在聊天中，尝试清除键盘作为降级方案",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
            try:
                await core.tg_clear_keyboard(chat_id, message_id)
            except (RuntimeError, ValueError) as e2:
                biz.detail(
                    "ℹ️ [Telegram 键盘清除]失败：无法移除取消消息的内联键盘按钮。"
                    "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
                    "影响：用户可能仍看到无效的按钮，但操作已取消",
                    chat_id=chat_id, message_id=message_id, reason=type(e2).__name__
                )
            try:
                await core.tg_edit_message_kb(chat_id, message_id, "❌ 已取消", reply_markup={"inline_keyboard": []})
            except (RuntimeError, ValueError) as e3:
                biz.detail(
                    "ℹ️ [Telegram 消息编辑]失败：无法更新消息为'已取消'状态。"
                    "可能原因：消息已被删除、Bot 无编辑权限、或网络问题。"
                    "影响：用户可能看不到取消确认，但操作已实际取消",
                    chat_id=chat_id, message_id=message_id, reason=type(e3).__name__
                )
        return

    if action != "pick":
        await core.tg_answer_callback(qid, "未知操作")
        return

    app2 = _norm_login_app(app, fallback=str(meta.get("default_app") or "alipaymini"))
    # Clear the selection keyboard early to avoid double clicks
    try:
        await core.tg_clear_keyboard(chat_id, message_id)
    except (RuntimeError, ValueError) as e:
        biz.detail(
            "ℹ️ [Telegram 键盘清除]失败：无法移除旧二维码消息的按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：旧消息可能仍显示可点击按钮，但已失效",
            chat_id=chat_id, message_id=message_id, reason=type(e).__name__
        )
    try:
        await core.tg_edit_message(chat_id, message_id, f"⏳ 正在生成二维码（{_login_app_label(app2)}）…")
    except (RuntimeError, ValueError) as e:
        biz.detail(
            "ℹ️ [Telegram 消息编辑]失败：无法更新消息为'正在生成二维码'提示。"
            "可能原因：消息已被删除、Bot 无编辑权限、或网络超时。"
            "影响：用户看不到生成进度提示，但二维码会正常发送",
            chat_id=chat_id, message_id=message_id, reason=type(e).__name__
        )

    # Generate QR and send as a new message
    await _send_cloud115_qrcode(chat_id, user_id, app=app2)

    # Best-effort: delete the picker message to keep chat clean
    try:
        await tg_delete_message(chat_id, message_id)
    except (RuntimeError, ValueError) as e:
        biz.detail(
            "ℹ️ [Telegram 消息删除]失败：无法删除登录方式选择消息。"
            "可能原因：消息已被用户删除、Bot 无删除权限、或消息 ID 无效。"
            "影响：旧消息会保留在聊天中，但不影响新二维码的使用",
            chat_id=chat_id, message_id=message_id, reason=type(e).__name__
        )


async def _process_115qr_callback(cb: Dict[str, Any]) -> None:
    data = str(cb.get("data") or "")
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = (msg.get("chat") or {}) if isinstance(msg, dict) else {}
    chat_id = int(chat.get("id") or 0)
    message_id = int(msg.get("message_id") or 0)
    user = cb.get("from") or {}
    user_id = int(user.get("id") or 0) if isinstance(user, dict) else 0

    if not data.startswith(core._QR_CB_PREFIX):
        return

    rest = data[len(core._QR_CB_PREFIX) :]
    if ":" not in rest:
        await core.tg_answer_callback(qid, "无效操作")
        return

    action, uid = rest.split(":", 1)
    uid = (uid or "").strip()

    # session ownership check (avoid others clicking the keyboard)
    meta = await SESSION_MANAGER.require_callback(
        core._QR_META_SCOPE,
        uid,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=core.tg_answer_callback,
        clear_keyboard=core.tg_clear_keyboard,
        expire_text="会话已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
    )
    if not meta:
        # Best-effort: remove stale keyboard + replace content.
        try:
            await core.tg_edit_message_clear_kb(chat_id, message_id, "⏱️ 会话已过期，请重新发送 /115login 获取二维码")
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 消息编辑]失败：无法更新消息为会话过期提示。"
                "可能原因：消息已被删除、Bot 无编辑权限、或网络问题。"
                "影响：用户可能看不到过期提示，需手动重新发起登录",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
        return

    try:
        await core.tg_answer_callback(qid, "处理中…")
    except Exception:
        biz.detail(
            "ℹ️ [Telegram 回调应答]失败：无法向用户发送'处理中'提示。"
            "可能原因：网络超时、Telegram API 限流、或回调已过期。"
            "影响：用户界面可能显示加载状态，但不影响实际操作执行",
            exc_info=True
        )

    if action == "cancel":
        core.QR_SESSIONS.pop(uid, None)
        SESSION_MANAGER.pop(core._QR_META_SCOPE, uid)
        # NOTE: QR is usually sent as a photo message. Telegram Bot API cannot
        # remove the media via editMessageText/caption; editing only changes the
        # caption while the QR image remains visible. For a real "cancel" UX,
        # delete the QR message.
        try:
            await tg_delete_message(chat_id, message_id)
        except Exception:
            # best-effort fallback: at least disable buttons + mark cancelled
            try:
                await core.tg_clear_keyboard(chat_id, message_id)
            except (RuntimeError, ValueError) as e:
                biz.detail(
                    "ℹ️ [Telegram 键盘清除]失败：无法移除取消消息的按钮。"
                    "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
                    "影响：用户可能仍看到无效的按钮，但操作已取消",
                    chat_id=chat_id, message_id=message_id, reason=type(e).__name__
                )
            try:
                await core.tg_edit_message_kb(chat_id, message_id, "❌ 已取消", reply_markup={"inline_keyboard": []})
            except Exception:
                biz.detail(
                    "ℹ️ [Telegram 消息编辑]失败：无法更新消息为'已取消'状态。"
                    "可能原因：消息已被删除、Bot 无编辑权限、或网络超时。"
                    "影响：用户可能看不到取消确认，但操作已实际取消",
                    exc_info=True
                )
        else:
            # Send a short confirmation so user sees the result after deletion.
            try:
                await core.tg_send_message(chat_id, "❌ 已取消")
            except (RuntimeError, ValueError) as e:
                biz.detail(
                    "ℹ️ [Telegram 消息发送]失败：无法发送取消确认消息。"
                    "可能原因：Bot 被用户屏蔽、聊天不存在、或网络超时。"
                    "影响：用户看不到取消确认，但操作已实际取消",
                    chat_id=chat_id, reason=type(e).__name__
                )
        return

    if action == "refresh":
        # Re-generate QR using the same app binding as the original QR message.
        # (Do NOT re-open the picker here; refresh is a one-click action.)
        # Also retire the old session/keyboard so it can't be clicked again.
        try:
            app0 = str((meta or {}).get("app") or "").strip() or None
        except (ValueError, TypeError, KeyError) as e:
            biz.detail(
                "ℹ️ [会话数据读取]失败：无法从会话元数据中获取应用类型。"
                "可能原因：会话数据格式异常、键缺失、或类型转换失败。"
                "影响：将使用默认应用类型重新生成二维码",
                reason=type(e).__name__
            )
            app0 = None

        # Disable old buttons and mark replaced (best-effort).
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 键盘清除]失败：无法移除旧二维码消息的按钮。"
                "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
                "影响：旧消息可能仍显示可点击按钮，但已失效",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
        try:
            await core.tg_edit_message_kb(
                chat_id,
                message_id,
                "🔄 已重新生成二维码，请查看新消息（旧二维码已失效）",
                reply_markup={"inline_keyboard": []},
            )
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 消息编辑]失败：无法更新旧消息为'已重新生成'提示。"
                "可能原因：消息已被删除、Bot 无编辑权限、或网络超时。"
                "影响：用户可能看不到旧二维码失效提示，但新二维码已正常发送",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
        core.QR_SESSIONS.pop(uid, None)
        SESSION_MANAGER.pop(core._QR_META_SCOPE, uid)

        await _send_cloud115_qrcode(chat_id, user_id, app=app0)
        return

    if action != "poll":
        await core.tg_answer_callback(qid, "未知操作")
        return

    # poll status
    try:
        r = await core.poll_qrcode_status(uid)
    except Exception as e:
        await core.tg_answer_callback(qid, f"查询失败：{e}")
        return

    # Prefer normalized phase from core.poll_qrcode_status().
    # core returns: {ok, phase: waiting/scanned/confirmed/expired, status: int, msg}
    phase = str(r.get("phase") or "").strip().lower()
    # Backward compatibility: fall back to numeric status when phase is missing.
    st_raw = r.get("status") if phase else (r.get("status") or r.get("state"))
    st = str(st_raw or "").strip().lower()

    if phase in ("waiting", "wait") or st in ("waiting", "wait", "0", "not_scan"):
        await core.tg_answer_callback(qid, "未扫码")
        return

    if phase in ("scanned", "scan") or st in ("scanned", "scan", "1"):
        await core.tg_answer_callback(qid, "已扫码，请确认登录")
        return

    # Expired handling is critical: some 115 endpoints return status>=3 (e.g. 3/4/5)
    # which would not match the legacy string set ("-1").
    expired = False
    if phase in ("expired", "timeout"):
        expired = True
    else:
        try:
            expired = int(st) >= 3
        except (ValueError, TypeError) as e:
            biz.detail(
                "ℹ️ [状态码解析]失败：无法将二维码状态转换为整数。"
                "可能原因：115 API 返回了非数字状态码、或数据格式变更。"
                "影响：降级使用字符串匹配判断是否过期",
                status=st, reason=type(e).__name__
            )
            expired = st in ("expired", "timeout", "-1")

    if expired:
        await core.tg_answer_callback(qid, "二维码已过期")
        core.QR_SESSIONS.pop(uid, None)
        SESSION_MANAGER.pop(core._QR_META_SCOPE, uid)
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 键盘清除]失败：无法移除过期二维码消息的按钮。"
                "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
                "影响：用户可能仍看到无效的按钮，但点击不会有响应",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
        try:
            await core.tg_edit_message_kb(
                chat_id,
                message_id,
                "⏱️ 二维码已过期，请重新发送 /115login 获取二维码",
                reply_markup={"inline_keyboard": []},
            )
        except Exception:
            biz.detail(
                "ℹ️ [Telegram 消息编辑]失败：无法更新消息为二维码过期提示。"
                "可能原因：消息已被删除、Bot 无编辑权限、或网络超时。"
                "影响：用户可能看不到过期提示，但会话已清理",
                exc_info=True
            )
        return

    # login confirmed
    try:
        cookie = await core.exchange_qrcode_for_cookie(uid)
    except Exception as e:
        # If session was already purged (e.g. expired detected server-side), treat as expired.
        if "session_not_found" in str(e):
            try:
                await core.tg_answer_callback(qid, "二维码已过期")
            except (RuntimeError, ValueError) as e2:
                biz.detail(
                    "ℹ️ [Telegram 回调应答]失败：无法向用户发送'二维码已过期'提示。"
                    "可能原因：回调已超时、网络问题、或 Telegram API 限流。"
                    "影响：用户界面可能显示加载状态，但会话已清理",
                    qid=qid, reason=type(e2).__name__
                )
            core.QR_SESSIONS.pop(uid, None)
            SESSION_MANAGER.pop(core._QR_META_SCOPE, uid)
            try:
                await core.tg_clear_keyboard(chat_id, message_id)
            except (RuntimeError, ValueError) as e2:
                biz.detail(
                    "ℹ️ [Telegram 键盘清除]失败：无法移除过期会话消息的按钮。"
                    "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
                    "影响：用户可能仍看到无效的按钮，但点击不会有响应",
                    chat_id=chat_id, message_id=message_id, reason=type(e2).__name__
                )
            try:
                await core.tg_edit_message_kb(
                    chat_id,
                    message_id,
                    "⏱️ 二维码已过期，请重新发送 /115login 获取二维码",
                    reply_markup={"inline_keyboard": []},
                )
            except (RuntimeError, ValueError) as e2:
                biz.detail(
                    "ℹ️ [Telegram 消息编辑]失败：无法更新消息为会话过期提示。"
                    "可能原因：消息已被删除、Bot 无编辑权限、或网络超时。"
                    "影响：用户可能看不到过期提示，但会话已清理",
                    chat_id=chat_id, message_id=message_id, reason=type(e2).__name__
                )
            return
        await core.tg_answer_callback(qid, f"获取 Cookie 失败：{e}")
        return

    # Success: persist cookie + retire session metadata.
    if cookie and await core.persist_cloud115_cookie_async(cookie):
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 键盘清除]失败：无法移除登录成功消息的按钮。"
                "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
                "影响：用户可能仍看到无效的按钮，但登录已成功",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
        await core.tg_edit_message_kb(chat_id, message_id, "✅ 登录成功，Cookie 已保存并生效", reply_markup={"inline_keyboard": []})
        SESSION_MANAGER.pop(core._QR_META_SCOPE, uid)
    else:
        try:
            await core.tg_clear_keyboard(chat_id, message_id)
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 键盘清除]失败：无法移除 Cookie 保存失败消息的按钮。"
                "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
                "影响：用户可能仍看到无效的按钮，但已知晓保存失败",
                chat_id=chat_id, message_id=message_id, reason=type(e).__name__
            )
        await core.tg_edit_message_kb(chat_id, message_id, "⚠️ 登录成功，但保存 Cookie 失败", reply_markup={"inline_keyboard": []})
        SESSION_MANAGER.pop(core._QR_META_SCOPE, uid)
