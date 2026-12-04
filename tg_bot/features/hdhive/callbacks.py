"""HDHive callback handler."""

from __future__ import annotations

import asyncio
import time
from html import escape
from importlib import import_module
from types import ModuleType
from typing import Any, Dict

from application.usecases.subscription_entrypoints import library_actor, native_selected
from core.logging import get_biz_logger
from core.stage_timer import StageTimer
from domain.media_workflows.errors import MediaWorkflowError
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb
from tg_bot.common.bg_tasks import spawn_bg_task
from tg_bot.common.callback_guard import CALLBACK_GUARD
from tg_bot.common.progress import TgProgressMessage
from tg_bot.common.session_manager import SESSION_MANAGER

from .constants import HDHIVE_SCOPE

biz = get_biz_logger(__name__)


def _hdhive_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HDHIVE)


def __getattr__(name: str):
    if name == "HDHIVE_CB_PREFIX":
        return _hdhive_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"HDHIVE_CB_PREFIX"})


def _service_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.service")


def _views_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.views")


def _handlers_module() -> ModuleType:
    return import_module("tg_bot.features.hdhive.handlers")


def _is_zero_unlock_points(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return value == 0
    if isinstance(value, str):
        try:
            return float(value.strip()) == 0
        except (TypeError, ValueError):
            return False
    return False


def _as_bool(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off", ""}:
            return False
    if value is None:
        return default
    return bool(value)


async def _handle_resource_result(
    chat_id: int,
    user_id: int,
    message_id: int,
    tok: str,
    pan_type: str,
    url: str,
    res_info: dict,
    media_info: dict,
) -> None:
    """Handle resource URL result: auto-forward 115 or show link."""
    # NOTE: heavy share recognition must NOT run in callback handler.
    # We keep this helper for legacy callers; new flow uses progress + background jobs.
    service = _service_module()
    views = _views_module()
    if service.is_115_url(url):
        tip = views.build_115_auto_message(url, media_info)
        kb = {
            "inline_keyboard": [
                [{"text": "⬅️ 返回资源列表", "callback_data": f"{_hdhive_cb_prefix()}pan:{tok}:{pan_type}"}],
            ]
        }
        await tg_edit_message_kb(chat_id, message_id, tip, reply_markup=kb)
    else:
        text, kb = views.build_result_message(tok, url, pan_type, res_info)
        await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)


def _new_job_id() -> str:
    try:
        import uuid

        return uuid.uuid4().hex[:12]
    except Exception:
        return str(int(time.time() * 1000))[-12:]


async def _hdhive_fetch_job(  # noqa: C901  # modularity: ignore
    *,
    pm: TgProgressMessage,
    chat_id: int,
    user_id: int,
    message_id: int,
    tok: str,
    pan_type: str,
    slug: str,
    res_info: dict,
    media_info: dict,
    do_unlock: bool,
    job_id: str,
) -> None:
    st = StageTimer()
    service = _service_module()
    views = _views_module()
    hb_task, hb_stop = pm.start_heartbeat(hint="仍在处理中（后台执行中）…")
    try:
        await pm.step(1, 4, "已收到请求，开始后台获取资源链接", ok=True)

        # stage: unlock (optional)
        existing_result = dict(res_info) if isinstance(res_info, dict) and (res_info.get("full_url") or res_info.get("url")) else {}
        if existing_result:
            result = existing_result
            await pm.step(2, 4, "页面已包含资源链接，直接复用")
        elif do_unlock:
            t1 = time.perf_counter()
            await pm.step(2, 4, "正在解锁资源（可能需要扣点/网络请求）")
            result = await asyncio.to_thread(service.unlock_resource, slug, pan_type)
            st.mark("hdhive_unlock", t1)
        else:
            result = {}
            await pm.step(2, 4, "正在获取资源链接")

        # stage: fetch url
        t2 = time.perf_counter()
        if (not result) or (not isinstance(result, dict)):
            result = {}
        if not result.get("url") and not result.get("full_url"):
            result = await asyncio.to_thread(service.get_resource_url, slug, pan_type)
        st.mark("hdhive_get_url", t2)

        url = service.build_full_url(result)

        # stage: render result
        t3 = time.perf_counter()
        if service.is_115_url(url):
            tip = views.build_115_auto_message(url, media_info)
            kb = {
                "inline_keyboard": [
                    [{"text": "⬅️ 返回资源列表", "callback_data": f"{_hdhive_cb_prefix()}pan:{tok}:{pan_type}"}],
                ]
            }
            # Single-message UX: reuse the same progress message for share recognition.
            # NOTE: We stop heartbeat before handing off to avoid edit-races.
            await pm.set_with_kb(tip + "\n\n⏳ 已进入分享识别流程（本条消息将持续更新）。", kb)

            hb_stop.set()
            try:
                hb_task.cancel()
            except Exception as exc:
                biz.warn_once(
                    "⚠️ HDHive 回调心跳任务取消失败：已忽略（不影响主流程）。建议：检查任务状态/事件循环是否已关闭。",
                    exc=exc,
                )

            # Continue share recognition (job is already in background; ok to await).
            from tg_bot.features.share.resolve_no_tmdb import handle_share_without_tmdb

            # Pass upstream hints (title/year/season) from HDHive to reduce mis-binding.
            # Root cause guard: a stale strong cache for the same share_code can override
            # recognition. Providing hints allows the resolver to validate/ignore bad cache.
            hint_text = None
            hint_text_raw = None
            season_hint = None
            try:
                name0 = str((media_info or {}).get("name") or "").strip()
                year0 = str((media_info or {}).get("year") or "").strip()
                if name0:
                    hint_text_raw = name0
                    hint_text = f"{name0} ({year0})" if year0 else name0
            except Exception:
                hint_text = None
                hint_text_raw = None

            try:
                import re

                remark0 = str((res_info or {}).get("remark") or "").strip()
                m = re.search(r"\bS(\d{1,2})\b", remark0, flags=re.IGNORECASE)
                if m:
                    season_hint = int(m.group(1))
            except Exception:
                season_hint = None

            await handle_share_without_tmdb(
                chat_id,
                user_id,
                url,
                hint_text=hint_text,
                hint_text_raw=hint_text_raw,
                season_hint=season_hint,
                edit_message_id=int(pm.message_id or message_id or 0) or None,
            )
            return
        else:
            text, kb = views.build_result_message(tok, url, pan_type, res_info)
            await pm.set_with_kb(text, kb)

        st.mark("hdhive_render", t3)
        await pm.done_ok("资源处理完成：链接已展示（如为 115 链接会继续进入分享识别）。")

        biz.ok(
            "✅ [Hdhive]资源处理完成",
            stage="hdhive",
            job_id=job_id,
            pan_type=pan_type,
            slug=slug,
            is_115=service.is_115_url(url),
            elapsed_ms=st.total_ms(),
            top_slow_stages=st.top_slow(),
        )

    except Exception as e:
        biz.fail(
            "❌ [Hdhive]资源处理失败：后台获取/解锁资源时发生异常。建议：检查 HDHive 登录状态/网络，并使用 job_id/slug/pan_type 定位日志与 traceback。",
            stage="hdhive",
            job_id=job_id,
            pan_type=pan_type,
            slug=slug,
            elapsed_ms=st.total_ms(),
            top_slow_stages=st.top_slow(),
            exc_info=True,
        )
        reason = str(e).strip() or type(e).__name__
        if len(reason) > 180:
            reason = reason[:178] + "…"
        try:
            await pm.done_fail(f"处理失败：{reason}（已记录日志）。建议：检查登录状态/网络后重试。")
        except Exception as exc:
            biz.warn_once(
                "⚠️ HDHive 进度消息失败态更新失败：已忽略（不影响回调结束）。建议：检查 Telegram 出站/消息是否已失效。",
                exc=exc,
            )
    finally:
        hb_stop.set()
        try:
            hb_task.cancel()
        except Exception as exc:
            biz.warn_once(
                "⚠️ HDHive 回调心跳任务取消失败：已忽略（不影响主流程）。建议：检查任务状态/事件循环是否已关闭。",
                exc=exc,
            )


async def _native_resource_callback(action: str, reference: str, cbid: str, chat_id: int, user_id: int, message_id: int) -> None:
    if not native_selected() or not reference or not user_id:
        await tg_answer_callback(cbid, "当前会话的原生 HDHive 操作不可用", True)
        return
    actor = library_actor("tg", str(user_id))
    try:
        commands = _handlers_module().native_manual_resource()
        if action == "native-confirm":
            receipt = await commands.confirm(actor, chat_id=chat_id, quote_ref=reference)
            await tg_answer_callback(cbid, "已受理")
            markup = {
                "inline_keyboard": [
                    [
                        {
                            "text": "查看受理结果",
                            "callback_data": f"{_hdhive_cb_prefix()}native-result:{receipt['job_id']}",
                        }
                    ]
                ]
            }
            await tg_edit_message_kb(chat_id, message_id, "HDHive 资源请求已进入原生任务队列。", reply_markup=markup)
            return
        current = await commands.result(actor, chat_id=chat_id, job_id=reference)
    except MediaWorkflowError as exc:
        text = "确认已过期或不属于当前会话" if exc.code in {"HDHIVE_QUOTE_UNAVAILABLE", "NOT_FOUND"} else f"当前无法处理（{exc.code}）"
        await tg_answer_callback(cbid, text, True)
        return
    if current["state"] != "succeeded" or not current.get("url"):
        await tg_answer_callback(cbid, f"当前任务状态：{current.get('code') or current['state']}", True)
        return
    url = escape(current["url"], quote=False)
    password = current.get("password")
    text = f"{url}\n提取码：{escape(password, quote=False)}" if password else url
    await _handlers_module().tg_send_message(user_id, text)
    await tg_answer_callback(cbid, "请在与机器人的私聊中查看资源链接")


async def process_hdhive_callback(cb: Dict[str, Any]) -> None:  # noqa: C901  # modularity: ignore
    data = str(cb.get("data") or "").strip()
    cbid = str(cb.get("id") or "").strip()

    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    chat_id = int((chat or {}).get("id") or 0)
    user_id = int((frm or {}).get("id") or 0)
    message_id = int((msg or {}).get("message_id") or 0)
    prefix = _hdhive_cb_prefix()

    if not data.startswith(prefix):
        await tg_answer_callback(cbid, "已忽略")
        return

    rest = data[len(prefix) :]
    parts = rest.split(":")
    action = parts[0] if parts else ""
    tok = parts[1] if len(parts) >= 2 else ""

    if action in {"native-confirm", "native-result"}:
        await _native_resource_callback(action, tok if len(parts) == 2 else "", cbid, chat_id, user_id, message_id)
        return

    # Validate session BEFORE ACK so a single answerCallbackQuery carries the
    # real result (owner mismatch / expired). Telegram only honors the first
    # answer per callback_query.id — see M4: a second "无权限" answer used to be
    # silently dropped after an early "已收到".
    if not tok:
        try:
            await tg_answer_callback(cbid, "会话参数缺失，请重新发送链接")
            await tg_edit_message_kb(chat_id, message_id, "⏳ 会话参数缺失，请重新发送链接", reply_markup=None)
        except Exception:
            biz.warn_once(
                "⚠️ 更新缺失提示失败：已忽略。建议：检查 Telegram API/网络连通性。",
                key=f"hdhive:edit_missing:{chat_id}:{message_id}",
                exc_info=True,
            )
        return

    it = SESSION_MANAGER.get_item(HDHIVE_SCOPE, tok, touch=True)
    if not it:
        try:
            await tg_answer_callback(cbid, "会话已过期，请重新发送链接")
            await tg_edit_message_kb(chat_id, message_id, "⏳ 会话已过期，请重新发送链接", reply_markup=None)
        except Exception:
            biz.warn_once(
                "⚠️ 更新过期提示失败：已忽略。建议：检查 Telegram API/网络连通性。",
                key=f"hdhive:edit_expired:{chat_id}:{message_id}",
                exc_info=True,
            )
        return
    if int(it.chat_id or 0) != int(chat_id or 0) or int(it.user_id or 0) != int(user_id or 0):
        try:
            await tg_answer_callback(cbid, "无权限：该按钮只允许原发送者操作", True)
        except Exception:
            biz.warn_once(
                "⚠️ 发送无权限提示失败：已忽略。建议：检查 Telegram API/网络连通性。",
                key=f"hdhive:answer_forbid:{chat_id}:{user_id}:{message_id}",
                exc_info=True,
            )
        return

    if native_selected():
        await tg_answer_callback(cbid, "原生模式的 HDHive 手工资源操作暂不可用", True)
        return

    if action == "retry":
        meta = it.data
        retry_url = str(meta.get("retry_url") or "").strip()
        original_message_id = int(it.message_id or message_id or 0)
        if not retry_url:
            await tg_answer_callback(cbid, "重试信息已失效，请重新发送链接")
            await tg_edit_message_kb(
                chat_id,
                original_message_id,
                "⏳ 重试信息已失效，请重新发送 HDHive 链接",
                reply_markup=None,
            )
            return

        guard_key = f"hdhive_retry:{chat_id}:{original_message_id}:{tok}"
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok:
            if not ok:
                await tg_answer_callback(cbid, "正在处理中，请勿重复点击")
                return
            try:
                await tg_answer_callback(cbid, "已收到")
            except Exception:
                biz.warn_once(
                    "⚠️ HDHive 重试回调 ACK 失败：已忽略（不影响后续处理）。建议：检查 Telegram API/网络连通性。",
                    key=f"hdhive:retry_ack:{chat_id}:{user_id}:{original_message_id}",
                    exc_info=True,
                )
            await _handlers_module().handle_hdhive_link(
                chat_id=chat_id,
                user_id=user_id,
                chat_type=str(meta.get("chat_type") or "private"),
                url=retry_url,
                edit_message_id=original_message_id,
            )
        return

    # Owner validated → ACK to stop the spinner for the legitimate user.
    try:
        await tg_answer_callback(cbid, "已收到")
    except Exception:
        biz.warn_once(
            "⚠️ 回调 ACK 失败：已忽略（不影响后续处理）。建议：检查 Telegram API/网络连通性。",
            key=f"hdhive:ack:{chat_id}:{user_id}:{message_id}",
            exc_info=True,
        )

    meta = it.data

    group_data = meta.get("group_data", {})
    media_info = meta.get("media_info", {})
    views = _views_module()

    # ── 返回主菜单 ──
    if action == "back":
        text, kb = views.build_main_menu(tok, group_data, media_info)
        await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)
        return

    # ── 选择网盘 ──
    if action == "pan":
        pan_type = parts[2] if len(parts) >= 3 else ""
        resources = group_data.get(pan_type, [])
        if not resources:
            await tg_answer_callback(cbid, "该网盘下没有资源")
            return
        text, kb = views.build_pan_menu(tok, pan_type, resources, media_info)
        await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)
        return

    # ── 选择资源 ──
    if action == "res":
        pan_type = parts[2] if len(parts) >= 3 else ""
        try:
            idx = int(parts[3]) if len(parts) >= 4 else -1
        except (ValueError, TypeError):
            idx = -1

        resources = group_data.get(pan_type, [])
        if idx < 0 or idx >= len(resources):
            await tg_answer_callback(cbid, "资源不存在")
            return

        res = resources[idx]
        slug = res.get("slug", "")
        points = res.get("unlock_points")
        has_existing_url = bool(str(res.get("full_url") or res.get("url") or "").strip())
        is_unlocked = _as_bool(res.get("is_unlocked", False)) or has_existing_url
        is_zero_point = _is_zero_unlock_points(points)
        is_free = points is None or is_zero_point or is_unlocked

        if is_free:
            # 幂等保护：防止慢网络下重复点击/并发投递重复拉起 fetch job。
            guard_key = f"hdhive_fetch:{chat_id}:{message_id}:{tok}:{pan_type}:{slug}"
            async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok:
                if not ok:
                    await tg_answer_callback(cbid, "正在处理中，请勿重复点击")
                    return
                jid = _new_job_id()
                pm = await TgProgressMessage.ensure(
                    chat_id=chat_id,
                    message_id=message_id,
                    job_id=jid,
                    title="⏳ 获取资源链接中",
                    initial="已进入后台获取流程，稍后会更新结果。",
                )
                await spawn_bg_task(
                    _hdhive_fetch_job(
                        pm=pm,
                        chat_id=chat_id,
                        user_id=user_id,
                        message_id=message_id,
                        tok=tok,
                        pan_type=pan_type,
                        slug=str(slug or ""),
                        res_info=dict(res or {}),
                        media_info=dict(media_info or {}),
                        do_unlock=is_zero_point and not is_unlocked,
                        job_id=jid,
                    ),
                    name=f"hdhive_fetch:{jid}",
                    domain="TG/Hdhive",
                    action="fetch",
                    job_id=jid,
                    chat_id=chat_id,
                    user_id=user_id,
                )
        else:
            # 付费资源 → 显示确认页
            text, kb = views.build_unlock_confirm(tok, res, pan_type)
            await tg_edit_message_kb(chat_id, message_id, text, reply_markup=kb)
        return

    # ── 确认解锁 ──
    if action == "unlock":
        pan_type = parts[2] if len(parts) >= 3 else ""
        slug = parts[3] if len(parts) >= 4 else ""

        if not slug:
            await tg_answer_callback(cbid, "解锁信息丢失")
            return

        # Idempotency guard: 付费解锁会扣积分，必须防止连点/并发投递重复扣费。
        guard_key = f"hdhive_unlock:{chat_id}:{message_id}:{tok}:{slug}"
        async with CALLBACK_GUARD.guard(guard_key, ttl_sec=300.0) as ok:
            if not ok:
                await tg_answer_callback(cbid, "正在处理中，请勿重复点击")
                return

            jid = _new_job_id()
            pm = await TgProgressMessage.ensure(
                chat_id=chat_id,
                message_id=message_id,
                job_id=jid,
                title="⏳ 解锁并获取链接中",
                initial="已进入后台解锁流程，稍后会更新结果。",
            )

            # 找到对应资源信息
            res_info = None
            for r in group_data.get(pan_type, []):
                if r.get("slug") == slug:
                    res_info = r
                    break

            await spawn_bg_task(
                _hdhive_fetch_job(
                    pm=pm,
                    chat_id=chat_id,
                    user_id=user_id,
                    message_id=message_id,
                    tok=tok,
                    pan_type=pan_type,
                    slug=str(slug or ""),
                    res_info=dict(res_info or {}),
                    media_info=dict(media_info or {}),
                    do_unlock=True,
                    job_id=jid,
                ),
                name=f"hdhive_unlock:{jid}",
                domain="TG/Hdhive",
                action="unlock",
                job_id=jid,
                chat_id=chat_id,
                user_id=user_id,
            )
        return

    await tg_answer_callback(cbid, "未知操作")
