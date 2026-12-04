"""Cloud115 QR login flow (Telegram UI + callbacks).

Refactored out of `tg_bot/cloud115_flow_part2.py`.

IMPORTANT: Keep callback_data formats, session scopes, and TTL behavior unchanged.
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from importlib import import_module
from typing import Any, Dict, List, Optional

from core.env_utils import env_str
from core.logging import get_biz_logger, log_ok, log_run
from tg_bot.common.session_manager import SESSION_MANAGER

biz = get_biz_logger(__name__)
_COMPAT_SERVICE_LOGGER = get_biz_logger("tg_bot.features.cloud115.service")

QR_META_SCOPE = "115qrmeta"
QRSEL_META_SCOPE = "115qrsmeta"
QR_META_TTL_SEC = 20 * 60
QRSEL_META_TTL_SEC = 10 * 60


def _qrcode_module():
    return import_module("integrations.cloud115.qrcode")


def _login_module():
    return import_module("tg_bot.features.cloud115.login")


def _persistence_module():
    return import_module("tg_bot.features.cloud115.persistence")


def _callback_flows_module():
    return import_module("tg_bot.features.cloud115.callback_flows")


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _tg_bot_api_module():
    return import_module("ports.tg_bot_api")


def _user_error_text(action: str, exc: BaseException | None = None) -> str:
    return import_module("tg_bot.common.outmsg").user_error_text(action, exc)


def _callback_guard():
    return import_module("tg_bot.common.callback_guard").CALLBACK_GUARD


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


def _qr_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.C115_QR)


def _qrsel_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.C115_QRSEL)


async def _send_cloud115_qrcode(chat_id: int, user_id: int, *, app: Optional[str] = None) -> None:
    """Generate QR code using a specific app binding and send it."""
    try:
        tg_api = _tg_bot_api_module()
        default_app = _login_module().current_qrcode_login_app()
        app2 = _norm_login_app(app or default_app, fallback=default_app)

        # request a new qrcode
        log_run(_COMPAT_SERVICE_LOGGER, "tg115_login", chat_id=chat_id, user_id=user_id, app=app2)
        r = await _login_module().start_qrcode_login(app=app2)
        uid = str(r.get("uid") or "").strip()
        if not uid:
            await tg_api.tg_send_message(chat_id, "❌ 生成二维码失败")
            return

        b64 = str(r.get("qr_png_base64") or "").strip()
        if not b64:
            await tg_api.tg_send_message(chat_id, "❌ 生成二维码失败（无图片）")
            return

        png = base64.b64decode(b64.encode("ascii"))
        qr_prefix = _qr_cb_prefix()
        kb = {
            "inline_keyboard": [
                [
                    {"text": "🔎 查询状态", "callback_data": f"{qr_prefix}poll:{uid}"},
                    {"text": "🔄 重新生成", "callback_data": f"{qr_prefix}refresh:{uid}"},
                ],
                [{"text": "❌ 取消", "callback_data": f"{qr_prefix}cancel:{uid}"}],
            ]
        }

        caption = f"🔐 115 扫码登录（{_login_app_label(app2)}）\n请用 115 App 扫码登录。"

        mid = await tg_api.tg_send_photo_ret(chat_id, png, caption=caption, reply_markup=kb)
        if not mid:
            # fallback to text message if photo failed
            mid = await tg_api.tg_send_message_ret(chat_id, caption, reply_markup=kb)

        if mid:
            SESSION_MANAGER.create(
                QR_META_SCOPE,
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
                ttl_sec=int(QR_META_TTL_SEC),
                sliding=True,
            )

        log_ok(_COMPAT_SERVICE_LOGGER, "tg115_login", chat_id=chat_id, user_id=user_id, uid=uid, app=app2)
    except Exception as e:
        biz.warn_once("115 二维码登录失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        await _tg_bot_api_module().tg_send_message(chat_id, _user_error_text("生成二维码", e))


async def handle_cloud115_qrcode_login(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    """TG 端 115 扫码登录：先弹出登录方式按钮，再生成二维码。"""
    tg_api = _tg_bot_api_module()
    # NOTE: Telegram 不支持把文本消息直接“编辑成图片”。
    # 因此这里采用两步：先发一个“选择登录方式”的按钮消息；用户点选后再单独发送二维码图片。
    default_app = _login_module().current_qrcode_login_app()
    default_app = _norm_login_app(default_app, fallback="alipaymini")

    # Build keyboard
    rows: List[List[Dict[str, str]]] = []
    token = uuid.uuid4().hex
    qrsel_prefix = _qrsel_cb_prefix()
    row: List[Dict[str, str]] = []
    for it in _LOGIN_APP_CHOICES:
        app = str(it.get("app") or "").strip()
        label = str(it.get("label") or app)
        if app == default_app:
            label = f"✅ {label}"
        row.append({"text": label, "callback_data": f"{qrsel_prefix}pick:{token}:{app}"})
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([{"text": "❌ 取消", "callback_data": f"{qrsel_prefix}cancel:{token}"}])

    text = (
        "🔐 115 扫码登录\n"
        "请选择绑定类型（决定本次扫码登录绑定到哪个客户端类型）：\n"
        "- 支付宝/微信生活：更适合稳定 cookie\n"
        "- Android/iOS/TV/Web：按你的常用端选择\n\n"
        "提示：同一类型可能会顶掉该类型已登录设备。"
    )

    # Send / edit selection message
    if edit_message_id:
        await tg_api.tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup={"inline_keyboard": rows})
        mid = edit_message_id
    else:
        mid = await tg_api.tg_send_message_ret(chat_id, text, reply_markup={"inline_keyboard": rows})

    if mid:
        SESSION_MANAGER.create(
            QRSEL_META_SCOPE,
            token=token,
            chat_id=int(chat_id),
            user_id=int(user_id),
            message_id=int(mid),
            data={"chat_id": int(chat_id), "message_id": int(mid), "user_id": int(user_id), "default_app": default_app},
            ttl_sec=int(QRSEL_META_TTL_SEC),
            sliding=True,
        )


def _build_qr_context(cb: Dict[str, Any]) -> tuple[str, str, int, int, int]:
    data = str(cb.get("data") or "")
    qid = str(cb.get("id") or "")
    msg = cb.get("message") or {}
    chat = (msg.get("chat") or {}) if isinstance(msg, dict) else {}
    user = cb.get("from") or {}
    return data, qid, int(chat.get("id") or 0), int(msg.get("message_id") or 0), int(user.get("id") or 0) if isinstance(user, dict) else 0


def _parse_qrsel_action(data: str) -> tuple[str, str, str]:
    qrsel_prefix = _qrsel_cb_prefix()
    if not data.startswith(qrsel_prefix):
        return "", "", ""
    parts = data[len(qrsel_prefix) :].split(":")
    if len(parts) < 2:
        return "", "", ""
    return (parts[0] or "").strip(), (parts[1] or "").strip(), (parts[2] or "").strip() if len(parts) >= 3 else ""


def _parse_qr_action(data: str) -> tuple[str, str]:
    qr_prefix = _qr_cb_prefix()
    if not data.startswith(qr_prefix):
        return "", ""
    rest = data[len(qr_prefix) :]
    if ":" not in rest:
        return "", ""
    action, uid = rest.split(":", 1)
    return action, (uid or "").strip()


async def _safe_answer_processing(qid: str) -> None:
    tg_api = _tg_bot_api_module()
    try:
        await tg_api.tg_answer_callback(qid, "处理中…")
    except Exception:
        biz.detail(
            "ℹ️ [Telegram 回调应答]失败：无法向用户发送'处理中'提示。"
            "可能原因：网络超时、Telegram API 限流、或回调已过期。"
            "影响：用户界面可能显示加载状态，但不影响实际操作执行",
            exc_info=True,
        )


async def _safe_clear_keyboard(chat_id: int, message_id: int, *, detail_message: str) -> None:
    tg_api = _tg_bot_api_module()
    try:
        await tg_api.tg_clear_keyboard(chat_id, message_id)
    except (RuntimeError, ValueError) as e:
        biz.detail(detail_message, chat_id=chat_id, message_id=message_id, reason=type(e).__name__)


async def _safe_delete_message(chat_id: int, message_id: int, *, detail_message: str) -> bool:
    tg_api = _tg_bot_api_module()
    try:
        await tg_api.tg_delete_message(chat_id, message_id)
        return True
    except (RuntimeError, ValueError) as e:
        biz.detail(detail_message, chat_id=chat_id, message_id=message_id, reason=type(e).__name__)
        return False


async def _mark_qr_expired(chat_id: int, message_id: int, uid: str, *, answer_qid: Optional[str] = None) -> None:
    tg_api = _tg_bot_api_module()
    if answer_qid:
        try:
            await tg_api.tg_answer_callback(answer_qid, "二维码已过期")
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 回调应答]失败：无法向用户发送'二维码已过期'提示。"
                "可能原因：回调已超时、网络问题、或 Telegram API 限流。"
                "影响：用户界面可能显示加载状态，但会话已清理",
                qid=answer_qid,
                reason=type(e).__name__,
            )
    _qrcode_module().QR_SESSIONS.pop(uid, None)
    SESSION_MANAGER.pop(QR_META_SCOPE, uid)
    await _safe_clear_keyboard(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 键盘清除]失败：无法移除过期二维码消息的按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：用户可能仍看到无效的按钮，但点击不会有响应"
        ),
    )
    try:
        await tg_api.tg_edit_message_caption_kb(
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
            exc_info=True,
        )


def _is_expired_status(phase: str, status: str) -> bool:
    if phase in ("expired", "timeout"):
        return True
    try:
        return int(status) >= 3
    except (TypeError, ValueError) as e:
        biz.detail(
            "ℹ️ [状态码解析]失败：无法将二维码状态转换为整数。可能原因：115 API 返回了非数字状态码、或数据格式变更。影响：降级使用字符串匹配判断是否过期",
            status=status,
            reason=type(e).__name__,
        )
        return status in ("expired", "timeout", "-1")


async def _handle_qrsel_cancel(chat_id: int, message_id: int, token: str) -> None:
    tg_api = _tg_bot_api_module()
    SESSION_MANAGER.pop(QRSEL_META_SCOPE, token)
    deleted = await _safe_delete_message(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 消息删除]失败：无法删除取消的登录选择消息。"
            "可能原因：消息已被用户删除、Bot 无删除权限、或消息 ID 无效。"
            "影响：消息会保留在聊天中，尝试清除键盘作为降级方案"
        ),
    )
    if deleted:
        return
    await _safe_clear_keyboard(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 键盘清除]失败：无法移除取消消息的内联键盘按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：用户可能仍看到无效的按钮，但操作已取消"
        ),
    )
    try:
        await tg_api.tg_edit_message_kb(chat_id, message_id, "❌ 已取消", reply_markup={"inline_keyboard": []})
    except (RuntimeError, ValueError) as e:
        biz.detail(
            "ℹ️ [Telegram 消息编辑]失败：无法更新消息为'已取消'状态。"
            "可能原因：消息已被删除、Bot 无编辑权限、或网络问题。"
            "影响：用户可能看不到取消确认，但操作已实际取消",
            chat_id=chat_id,
            message_id=message_id,
            reason=type(e).__name__,
        )


async def _handle_qrsel_pick(chat_id: int, message_id: int, user_id: int, *, app: str, default_app: str) -> None:
    tg_api = _tg_bot_api_module()
    app2 = _norm_login_app(app, fallback=default_app)
    await _safe_clear_keyboard(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 键盘清除]失败：无法移除旧二维码消息的按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：旧消息可能仍显示可点击按钮，但已失效"
        ),
    )
    try:
        await tg_api.tg_edit_message(chat_id, message_id, f"⏳ 正在生成二维码（{_login_app_label(app2)}）…")
    except (RuntimeError, ValueError) as e:
        biz.detail(
            "ℹ️ [Telegram 消息编辑]失败：无法更新消息为'正在生成二维码'提示。"
            "可能原因：消息已被删除、Bot 无编辑权限、或网络超时。"
            "影响：用户看不到生成进度提示，但二维码会正常发送",
            chat_id=chat_id,
            message_id=message_id,
            reason=type(e).__name__,
        )
    await _send_cloud115_qrcode(chat_id, user_id, app=app2)
    await _safe_delete_message(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 消息删除]失败：无法删除登录方式选择消息。"
            "可能原因：消息已被用户删除、Bot 无删除权限、或消息 ID 无效。"
            "影响：旧消息会保留在聊天中，但不影响新二维码的使用"
        ),
    )


async def _handle_qr_cancel(chat_id: int, message_id: int, uid: str) -> None:
    tg_api = _tg_bot_api_module()
    _qrcode_module().QR_SESSIONS.pop(uid, None)
    SESSION_MANAGER.pop(QR_META_SCOPE, uid)
    deleted = await _safe_delete_message(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 消息删除]失败：无法删除二维码消息。可能原因：消息已被用户删除、Bot 无删除权限、或消息 ID 无效。影响：将尝试清除键盘并更新消息状态"
        ),
    )
    if deleted:
        try:
            await tg_api.tg_send_message(chat_id, "❌ 已取消")
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 消息发送]失败：无法发送取消确认消息。可能原因：Bot 被用户屏蔽、聊天不存在、或网络超时。影响：用户看不到取消确认，但操作已实际取消",
                chat_id=chat_id,
                reason=type(e).__name__,
            )
        return
    await _safe_clear_keyboard(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 键盘清除]失败：无法移除取消消息的按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：用户可能仍看到无效的按钮，但操作已取消"
        ),
    )
    try:
        await tg_api.tg_edit_message_caption_kb(chat_id, message_id, "❌ 已取消", reply_markup={"inline_keyboard": []})
    except Exception:
        biz.detail(
            "ℹ️ [Telegram 消息编辑]失败：无法更新消息为'已取消'状态。"
            "可能原因：消息已被删除、Bot 无编辑权限、或网络超时。"
            "影响：用户可能看不到取消确认，但操作已实际取消",
            exc_info=True,
        )


async def _handle_qr_refresh(chat_id: int, message_id: int, user_id: int, uid: str, meta: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    try:
        app = str((meta or {}).get("app") or "").strip() or None
    except (KeyError, TypeError, ValueError) as e:
        biz.detail(
            "ℹ️ [会话数据读取]失败：无法从会话元数据中获取应用类型。可能原因：会话数据格式异常、键缺失、或类型转换失败。影响：将使用默认应用类型重新生成二维码",
            reason=type(e).__name__,
        )
        app = None
    await _safe_clear_keyboard(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 键盘清除]失败：无法移除旧二维码消息的按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：旧消息可能仍显示可点击按钮，但已失效"
        ),
    )
    try:
        await tg_api.tg_edit_message_caption_kb(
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
            chat_id=chat_id,
            message_id=message_id,
            reason=type(e).__name__,
        )
    _qrcode_module().QR_SESSIONS.pop(uid, None)
    SESSION_MANAGER.pop(QR_META_SCOPE, uid)
    await _send_cloud115_qrcode(chat_id, user_id, app=app)


async def _verify_effective_cookie(cookie: str) -> tuple[bool, str]:
    return await _persistence_module().verify_cloud115_cookie_async(cookie)


def _cookie_fingerprint(cookie: str) -> str:
    """脱敏指纹：绝不回显 cookie 原文（含 UID 账号标识）。

    仅暴露长度与 sha1 前 8 位，便于对比两份 cookie 是否一致，同时避免
    把登录凭据材料写进 TG 聊天记录。
    """
    s = str(cookie or "")
    if not s:
        return "(空)"
    return f"len={len(s)},h={hashlib.sha1(s.encode('utf-8')).hexdigest()[:8]}"


def _build_cookie_mismatch_message(normalized_cookie: str, effective_cookie: str) -> str:
    return (
        "✅ 已写入 /data/.env，但当前运行态仍在使用另一份 cookie（可能被环境变量覆盖）。\n"
        f"- 期望指纹：{_cookie_fingerprint(normalized_cookie)}\n"
        f"- 实际指纹：{_cookie_fingerprint(effective_cookie)}\n"
        "请检查：docker-compose 环境变量 / 反代注入的 ENV。"
    )


async def _handle_qr_cookie_success(chat_id: int, message_id: int, uid: str, cookie: str) -> None:
    tg_api = _tg_bot_api_module()
    had_hard_env = bool((env_str("CLOUD115_COOKIE", "") or "").strip()) and (env_str("SNH_RUNTIME_ENV_PATCHED", "") or "") != "1"
    await _safe_clear_keyboard(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 键盘清除]失败：无法移除登录成功消息的按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：用户可能仍看到无效的按钮，但登录已成功"
        ),
    )
    effective_cookie = _persistence_module().current_cloud115_cookie()
    normalized_cookie = ";".join([part.strip() for part in str(cookie or "").split(";") if part.strip()])
    warn_lines: list[str] = []
    if had_hard_env:
        warn_lines.append(
            "\n\n⚠️ 检测到容器/compose 可能硬编码了 CLOUD115_COOKIE 环境变量：\n"
            "- 本次已写入 /data/.env 并热重载\n"
            "- 但**重启后** ENV 优先级更高，会继续覆盖 .env\n"
            "建议：从 docker-compose/环境变量里移除 CLOUD115_COOKIE，统一用 /data/.env 管理。"
        )
    if normalized_cookie and effective_cookie and effective_cookie != normalized_cookie:
        msg = _build_cookie_mismatch_message(normalized_cookie, effective_cookie)
        await tg_api.tg_edit_message_caption_kb(chat_id, message_id, msg + "".join(warn_lines), reply_markup={"inline_keyboard": []})
        SESSION_MANAGER.pop(QR_META_SCOPE, uid)
        return
    ok, reason = await _verify_effective_cookie(effective_cookie)
    status_text = (
        "✅ 登录成功，Cookie 已保存并验证可用" + "".join(warn_lines)
        if ok
        else (
            "⚠️ Cookie 已保存，但校验失败：" + reason + "\n"
            "可能原因：Cookie 格式/解析问题、115 风控/需要人机验证、或扫码绑定类型不适配。\n"
            "建议：换一个登录类型（例如 Web / Android）重新 /115login。" + "".join(warn_lines)
        )
    )
    try:
        await tg_api.tg_send_message(chat_id, status_text)
    except Exception as e:
        biz.detail(
            "ℹ️ [Telegram 状态通知]失败：无法发送登录结果消息。"
            "可能原因：Bot 被禁言、网络超时、或 Telegram API 错误。"
            "影响：用户可能收不到登录结果提示，但 Cookie 已按流程保存/校验",
            chat_id=chat_id,
            reason=type(e).__name__,
            exc_info=True,
        )
    deleted = await _safe_delete_message(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 撤回二维码]失败：无法删除二维码消息，已降级为编辑消息提示。可能原因：消息已被删除、Bot 无删除权限、或 Telegram API 错误。"
        ),
    )
    if not deleted:
        try:
            await tg_api.tg_edit_message_caption_kb(chat_id, message_id, status_text, reply_markup={"inline_keyboard": []})
        except Exception:
            biz.detail(
                "ℹ️ [Telegram 消息编辑]失败：删除失败后也无法编辑二维码消息。影响：聊天中可能残留二维码图片，但会话已完成",
                chat_id=chat_id,
                message_id=message_id,
                exc_info=True,
            )
    SESSION_MANAGER.pop(QR_META_SCOPE, uid)


async def _handle_qr_meta_missing(chat_id: int, message_id: int) -> None:
    tg_api = _tg_bot_api_module()
    try:
        await tg_api.tg_edit_message_clear_kb(chat_id, message_id, "⏱️ 会话已过期，请重新发送 /115login 获取二维码")
    except (RuntimeError, ValueError) as e:
        biz.detail(
            "ℹ️ [Telegram 消息编辑]失败：无法更新消息为会话过期提示。"
            "可能原因：消息已被删除、Bot 无编辑权限、或网络问题。"
            "影响：用户可能看不到过期提示，需手动重新发起登录",
            chat_id=chat_id,
            message_id=message_id,
            reason=type(e).__name__,
        )


async def _handle_qr_poll(chat_id: int, message_id: int, qid: str, uid: str) -> None:
    # M8: 串行化同一 uid 的查询/换取，避免 confirmed 后并发双击把"登录成功"覆盖成"已过期"。
    async with _callback_guard().guard(f"115qrpoll:{uid}", ttl_sec=60.0) as ok:
        if not ok:
            await _safe_answer_processing(qid)
            return
        await _handle_qr_poll_locked(chat_id, message_id, qid, uid)


async def _handle_qr_poll_locked(chat_id: int, message_id: int, qid: str, uid: str) -> None:
    tg_api = _tg_bot_api_module()
    try:
        result = await _login_module().poll_qrcode_status(uid)
    except Exception as e:
        biz.warn_once("⚠️ 查询 115 扫码状态失败：无法轮询二维码状态（已记录日志）。", key="qr_login:poll_status_failed", exc=e)
        await tg_api.tg_answer_callback(qid, _user_error_text("查询", e))
        return
    phase = str(result.get("phase") or "").strip().lower()
    status = str((result.get("status") if phase else (result.get("status") or result.get("state"))) or "").strip().lower()
    if phase in ("waiting", "wait") or status in ("waiting", "wait", "0", "not_scan"):
        await tg_api.tg_answer_callback(qid, "未扫码")
        return
    if phase in ("scanned", "scan") or status in ("scanned", "scan", "1"):
        await tg_api.tg_answer_callback(qid, "已扫码，请确认登录")
        return
    if _is_expired_status(phase, status):
        await _mark_qr_expired(chat_id, message_id, uid, answer_qid=qid)
        return
    try:
        cookie = await _login_module().exchange_qrcode_for_cookie(uid)
    except Exception as e:
        if "session_not_found" in str(e):
            await _mark_qr_expired(chat_id, message_id, uid, answer_qid=qid)
            return
        biz.warn_once("⚠️ 换取 115 Cookie 失败：确认登录后交换 cookie 时发生异常（已记录日志）。", key="qr_login:exchange_cookie_failed", exc=e)
        await tg_api.tg_answer_callback(qid, _user_error_text("获取 Cookie", e))
        return
    if cookie and await _persistence_module().persist_cloud115_cookie_async(cookie):
        await _handle_qr_cookie_success(chat_id, message_id, uid, cookie)
        return
    await _safe_clear_keyboard(
        chat_id,
        message_id,
        detail_message=(
            "ℹ️ [Telegram 键盘清除]失败：无法移除 Cookie 保存失败消息的按钮。"
            "可能原因：消息已被删除、Bot 无编辑权限、或 Telegram API 错误。"
            "影响：用户可能仍看到无效的按钮，但已知晓保存失败"
        ),
    )
    await tg_api.tg_edit_message_caption_kb(chat_id, message_id, "⚠️ 登录成功，但保存 Cookie 失败", reply_markup={"inline_keyboard": []})
    SESSION_MANAGER.pop(QR_META_SCOPE, uid)


async def _process_115qrsel_callback_impl(cb: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    data, qid, chat_id, message_id, user_id = _build_qr_context(cb)
    action, token, app = _parse_qrsel_action(data)
    if not action:
        return
    if not token:
        await tg_api.tg_answer_callback(qid, "无效操作")
        return

    async def _show_expired() -> None:
        # 只在会话真过期时改消息：选好登录方式后会话已删（已处理），别人点的也不碰这条消息
        try:
            await tg_api.tg_edit_message_clear_kb(chat_id, message_id, "⏱️ 会话已过期，请重新发送 /115login")
        except (RuntimeError, ValueError) as e:
            biz.detail(
                "ℹ️ [Telegram 消息编辑]失败：无法更新消息为会话过期提示。"
                "可能原因：消息已被删除、Bot 无编辑权限、或网络问题。"
                "影响：用户可能看不到过期提示，需手动重新发起登录",
                chat_id=chat_id,
                message_id=message_id,
                reason=type(e).__name__,
            )

    meta = await SESSION_MANAGER.require_callback(
        QRSEL_META_SCOPE,
        token,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=tg_api.tg_answer_callback,
        clear_keyboard=tg_api.tg_clear_keyboard,
        expire_text="会话已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
        on_expired=_show_expired,
    )
    if not meta:
        return
    await _safe_answer_processing(qid)
    if action == "cancel":
        await _handle_qrsel_cancel(chat_id, message_id, token)
        return
    if action != "pick":
        await tg_api.tg_answer_callback(qid, "未知操作")
        return
    SESSION_MANAGER.pop(QRSEL_META_SCOPE, token)
    await _handle_qrsel_pick(chat_id, message_id, user_id, app=app, default_app=str(meta.get("default_app") or "alipaymini"))


async def _process_115qr_callback_impl(cb: Dict[str, Any]) -> None:
    tg_api = _tg_bot_api_module()
    data, qid, chat_id, message_id, user_id = _build_qr_context(cb)
    action, uid = _parse_qr_action(data)
    if not action:
        return
    if not uid:
        await tg_api.tg_answer_callback(qid, "无效操作")
        return
    meta = await SESSION_MANAGER.require_callback(
        QR_META_SCOPE,
        uid,
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        qid=qid,
        answer_cb=tg_api.tg_answer_callback,
        clear_keyboard=tg_api.tg_clear_keyboard,
        expire_text="会话已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
        # 只在会话真过期时改消息：登录成功 / 取消 / 刷新后会话已删（已处理），晚到的点击不再改发「会话已过期」
        on_expired=lambda: _handle_qr_meta_missing(chat_id, message_id),
    )
    if not meta:
        return
    await _safe_answer_processing(qid)
    if action == "cancel":
        await _handle_qr_cancel(chat_id, message_id, uid)
        return
    if action == "refresh":
        await _handle_qr_refresh(chat_id, message_id, user_id, uid, meta)
        return
    if action != "poll":
        await tg_api.tg_answer_callback(qid, "未知操作")
        return
    await _handle_qr_poll(chat_id, message_id, qid, uid)


async def _process_115qrsel_callback(cb: Dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115qrsel_callback(cb)


async def _process_115qr_callback(cb: Dict[str, Any]) -> None:
    return await _callback_flows_module()._process_115qr_callback(cb)
