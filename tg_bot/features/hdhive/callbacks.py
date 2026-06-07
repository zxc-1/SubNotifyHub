"""HDHive callback handler."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import Any, Dict

from core.logging import get_biz_logger
from core.stage_timer import StageTimer
from ports.tg_bot_api import tg_answer_callback, tg_edit_message_kb
from tg_bot.common.bg_tasks import spawn_bg_task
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


@dataclass(frozen=True)
class _HdhiveCallbackContext:
    data: str
    cbid: str
    chat_id: int
    user_id: int
    message_id: int
    prefix: str
    parts: list[str]
    action: str
    tok: str


def _hdhive_callback_context(cb: Dict[str, Any]) -> _HdhiveCallbackContext:
    data = str(cb.get("data") or "").strip()
    msg = cb.get("message") or {}
    chat = (msg or {}).get("chat") or {}
    frm = cb.get("from") or {}
    prefix = _hdhive_cb_prefix()
    rest = data[len(prefix) :] if data.startswith(prefix) else ""
    parts = rest.split(":") if rest else []

    return _HdhiveCallbackContext(
        data=data,
        cbid=str(cb.get("id") or "").strip(),
        chat_id=int((chat or {}).get("id") or 0),
        user_id=int((frm or {}).get("id") or 0),
        message_id=int((msg or {}).get("message_id") or 0),
        prefix=prefix,
        parts=parts,
        action=parts[0] if parts else "",
        tok=parts[1] if len(parts) >= 2 else "",
    )


async def _safe_edit_hdhive_message(ctx: _HdhiveCallbackContext, text: str, *, warn_key: str) -> None:
    try:
        await tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup=None)
    except Exception:
        biz.warn_once(
            "⚠️ HDHive 回调消息更新失败：已忽略。建议：检查 Telegram API/网络连通性。",
            key=warn_key,
            exc_info=True,
        )


async def _ack_hdhive_callback(ctx: _HdhiveCallbackContext) -> None:
    try:
        await tg_answer_callback(ctx.cbid, "已收到")
    except Exception:
        biz.warn_once(
            "⚠️ 回调 ACK 失败：已忽略（不影响后续处理）。建议：检查 Telegram API/网络连通性。",
            key=f"hdhive:ack:{ctx.chat_id}:{ctx.user_id}:{ctx.message_id}",
            exc_info=True,
        )


async def _load_hdhive_session(ctx: _HdhiveCallbackContext):
    if not ctx.tok:
        await _safe_edit_hdhive_message(
            ctx,
            "⏳ 会话参数缺失，请重新发送链接",
            warn_key=f"hdhive:edit_missing:{ctx.chat_id}:{ctx.message_id}",
        )
        return None

    item = SESSION_MANAGER.get_item(HDHIVE_SCOPE, ctx.tok, touch=True)
    if not item:
        await _safe_edit_hdhive_message(
            ctx,
            "⏳ 会话已过期，请重新发送链接",
            warn_key=f"hdhive:edit_expired:{ctx.chat_id}:{ctx.message_id}",
        )
        return None

    if int(item.chat_id or 0) == int(ctx.chat_id or 0) and int(item.user_id or 0) == int(ctx.user_id or 0):
        return item

    await _safe_edit_hdhive_message(
        ctx,
        "❌ 无权限：该按钮只允许原发送者操作",
        warn_key=f"hdhive:edit_forbid:{ctx.chat_id}:{ctx.message_id}",
    )
    return None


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


async def _cancel_hdhive_heartbeat(hb_task: asyncio.Task[Any], hb_stop: asyncio.Event) -> None:
    hb_stop.set()
    try:
        hb_task.cancel()
    except Exception as exc:
        biz.warn_once(
            "⚠️ HDHive 回调心跳任务取消失败：已忽略（不影响主流程）。建议：检查任务状态/事件循环是否已关闭。",
            exc=exc,
        )


async def _unlock_or_prepare_hdhive_resource(
    *,
    pm: TgProgressMessage,
    unlock_resource: Callable[[str, str], Any],
    st: StageTimer,
    slug: str,
    pan_type: str,
    do_unlock: bool,
) -> dict:
    if not do_unlock:
        await pm.step(2, 4, "正在获取资源链接")
        return {}

    t1 = time.perf_counter()
    await pm.step(2, 4, "正在解锁资源（可能需要扣点/网络请求）")
    result = await asyncio.to_thread(unlock_resource, slug, pan_type)
    st.mark("hdhive_unlock", t1)
    return result if isinstance(result, dict) else {}


async def _fetch_hdhive_resource_url(
    *,
    get_resource_url: Callable[[str, str], Any],
    build_full_url: Callable[[Any], str],
    st: StageTimer,
    slug: str,
    pan_type: str,
    result: dict,
) -> str:
    t2 = time.perf_counter()
    current: Any = result if isinstance(result, dict) else {}
    if not current.get("url") and not current.get("full_url"):
        current = await asyncio.to_thread(get_resource_url, slug, pan_type)
    st.mark("hdhive_get_url", t2)
    return build_full_url(current)


def _extract_hdhive_share_hints(media_info: dict, res_info: dict) -> tuple[str | None, str | None, int | None]:
    hint_text = None
    hint_text_raw = None
    season_hint = None

    name0 = str((media_info or {}).get("name") or "").strip()
    year0 = str((media_info or {}).get("year") or "").strip()
    if name0:
        hint_text_raw = name0
        hint_text = f"{name0} ({year0})" if year0 else name0

    import re

    remark0 = str((res_info or {}).get("remark") or "").strip()
    match = re.search(r"\bS(\d{1,2})\b", remark0, flags=re.IGNORECASE)
    if match:
        season_hint = int(match.group(1))
    return hint_text, hint_text_raw, season_hint


async def _handle_115_fetch_result(
    *,
    pm: TgProgressMessage,
    chat_id: int,
    user_id: int,
    message_id: int,
    tok: str,
    pan_type: str,
    url: str,
    res_info: dict,
    media_info: dict,
    views: ModuleType,
    hb_task: asyncio.Task[Any],
    hb_stop: asyncio.Event,
) -> None:
    tip = views.build_115_auto_message(url, media_info)
    kb = {
        "inline_keyboard": [
            [{"text": "⬅️ 返回资源列表", "callback_data": f"{_hdhive_cb_prefix()}pan:{tok}:{pan_type}"}],
        ]
    }

    # Single-message UX: reuse the same progress message for share recognition.
    # NOTE: We stop heartbeat before handing off to avoid edit-races.
    await pm.set_with_kb(tip + "\n\n⏳ 已进入分享识别流程（本条消息将持续更新）。", kb)
    await _cancel_hdhive_heartbeat(hb_task, hb_stop)

    from tg_bot.features.share.resolve_no_tmdb import handle_share_without_tmdb

    # Pass upstream hints (title/year/season) from HDHive to reduce mis-binding.
    # Root cause guard: a stale strong cache for the same share_code can override
    # recognition. Providing hints allows the resolver to validate/ignore bad cache.
    hint_text, hint_text_raw, season_hint = _extract_hdhive_share_hints(media_info, res_info)
    await handle_share_without_tmdb(
        chat_id,
        user_id,
        url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        edit_message_id=int(pm.message_id or message_id or 0) or None,
    )


async def _render_hdhive_fetch_result(
    *,
    pm: TgProgressMessage,
    chat_id: int,
    user_id: int,
    message_id: int,
    tok: str,
    pan_type: str,
    url: str,
    res_info: dict,
    media_info: dict,
    is_115_url: Callable[[str], bool],
    build_115_auto_message: Callable[[str, dict], str],
    build_result_message: Callable[[str, str, str, dict], tuple[str, Any]],
    hb_task: asyncio.Task[Any],
    hb_stop: asyncio.Event,
) -> bool:
    if is_115_url(url):
        await _handle_115_fetch_result(
            pm=pm,
            chat_id=chat_id,
            user_id=user_id,
            message_id=message_id,
            tok=tok,
            pan_type=pan_type,
            url=url,
            res_info=res_info,
            media_info=media_info,
            build_115_auto_message=build_115_auto_message,
            hb_task=hb_task,
            hb_stop=hb_stop,
        )
        return True

    text, kb = build_result_message(tok, url, pan_type, res_info)
    await pm.set_with_kb(text, kb)
    return False


async def _mark_hdhive_fetch_failure(pm: TgProgressMessage, exc: Exception) -> None:
    reason = str(exc).strip() or type(exc).__name__
    if len(reason) > 180:
        reason = reason[:178] + "…"
    try:
        await pm.done_fail(f"处理失败：{reason}（已记录日志）。建议：检查登录状态/网络后重试。")
    except Exception as fail_exc:
        biz.warn_once(
            "⚠️ HDHive 进度消息失败态更新失败：已忽略（不影响回调结束）。建议：检查 Telegram 出站/消息是否已失效。",
            exc=fail_exc,
        )


async def _hdhive_fetch_job(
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
        result = await _unlock_or_prepare_hdhive_resource(
            pm=pm,
            unlock_resource=service.unlock_resource,
            st=st,
            slug=slug,
            pan_type=pan_type,
            do_unlock=do_unlock,
        )
        url = await _fetch_hdhive_resource_url(
            get_resource_url=service.get_resource_url,
            build_full_url=service.build_full_url,
            st=st,
            slug=slug,
            pan_type=pan_type,
            result=result,
        )

        t3 = time.perf_counter()
        handled_115 = await _render_hdhive_fetch_result(
            pm=pm,
            chat_id=chat_id,
            user_id=user_id,
            message_id=message_id,
            tok=tok,
            pan_type=pan_type,
            url=url,
            res_info=res_info,
            media_info=media_info,
            is_115_url=service.is_115_url,
            build_115_auto_message=views.build_115_auto_message,
            build_result_message=views.build_result_message,
            hb_task=hb_task,
            hb_stop=hb_stop,
        )
        if handled_115:
            return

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
        await _mark_hdhive_fetch_failure(pm, e)
    finally:
        await _cancel_hdhive_heartbeat(hb_task, hb_stop)


async def _handle_hdhive_back(
    ctx: _HdhiveCallbackContext,
    group_data: dict,
    media_info: dict,
    build_main_menu: Callable[[str, dict, dict], tuple[str, Any]] | None,
) -> None:
    if build_main_menu is None:
        build_main_menu = _views_module().build_main_menu
    text, kb = build_main_menu(ctx.tok, group_data, media_info)
    await tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup=kb)


async def _handle_hdhive_pan(
    ctx: _HdhiveCallbackContext,
    group_data: dict,
    media_info: dict,
    build_pan_menu: Callable[[str, str, list, dict], tuple[str, Any]] | None,
) -> None:
    pan_type = ctx.parts[2] if len(ctx.parts) >= 3 else ""
    resources = group_data.get(pan_type, [])
    if not resources:
        await tg_answer_callback(ctx.cbid, "该网盘下没有资源")
        return

    if build_pan_menu is None:
        build_pan_menu = _views_module().build_pan_menu
    text, kb = build_pan_menu(ctx.tok, pan_type, resources, media_info)
    await tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup=kb)


def _resource_by_callback_index(ctx: _HdhiveCallbackContext, group_data: dict) -> tuple[str, dict | None]:
    pan_type = ctx.parts[2] if len(ctx.parts) >= 3 else ""
    try:
        idx = int(ctx.parts[3]) if len(ctx.parts) >= 4 else -1
    except (ValueError, TypeError):
        idx = -1

    resources = group_data.get(pan_type, [])
    if idx < 0 or idx >= len(resources):
        return pan_type, None
    return pan_type, resources[idx]


async def _spawn_hdhive_fetch(
    *,
    ctx: _HdhiveCallbackContext,
    pan_type: str,
    slug: str,
    res_info: dict,
    media_info: dict,
    do_unlock: bool,
    title: str,
    initial: str,
    action: str,
) -> None:
    jid = _new_job_id()
    pm = await TgProgressMessage.ensure(
        chat_id=ctx.chat_id,
        message_id=ctx.message_id,
        job_id=jid,
        title=title,
        initial=initial,
    )
    await spawn_bg_task(
        _hdhive_fetch_job(
            pm=pm,
            chat_id=ctx.chat_id,
            user_id=ctx.user_id,
            message_id=ctx.message_id,
            tok=ctx.tok,
            pan_type=pan_type,
            slug=str(slug or ""),
            res_info=dict(res_info or {}),
            media_info=dict(media_info or {}),
            do_unlock=do_unlock,
            job_id=jid,
        ),
        name=f"hdhive_{action}:{jid}",
        domain="TG/Hdhive",
        action=action,
        job_id=jid,
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
    )


async def _handle_hdhive_res(
    ctx: _HdhiveCallbackContext,
    group_data: dict,
    media_info: dict,
    build_unlock_confirm: Callable[[str, dict, str], tuple[str, Any]] | None,
) -> None:
    pan_type, res = _resource_by_callback_index(ctx, group_data)
    if res is None:
        await tg_answer_callback(ctx.cbid, "资源不存在")
        return

    points = res.get("unlock_points")
    is_free = points is None or points == 0 or res.get("is_unlocked", False)
    if not is_free:
        if build_unlock_confirm is None:
            build_unlock_confirm = _views_module().build_unlock_confirm
        text, kb = build_unlock_confirm(ctx.tok, res, pan_type)
        await tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup=kb)
        return

    await _spawn_hdhive_fetch(
        ctx=ctx,
        pan_type=pan_type,
        slug=res.get("slug", ""),
        res_info=res,
        media_info=media_info,
        do_unlock=False,
        title="⏳ 获取资源链接中",
        initial="已进入后台获取流程，稍后会更新结果。",
        action="fetch",
    )


def _find_hdhive_resource_by_slug(group_data: dict, pan_type: str, slug: str) -> dict:
    for resource in group_data.get(pan_type, []):
        if resource.get("slug") == slug:
            return resource
    return {}


async def _handle_hdhive_unlock(ctx: _HdhiveCallbackContext, group_data: dict, media_info: dict) -> None:
    pan_type = ctx.parts[2] if len(ctx.parts) >= 3 else ""
    slug = ctx.parts[3] if len(ctx.parts) >= 4 else ""
    if not slug:
        await tg_answer_callback(ctx.cbid, "解锁信息丢失")
        return

    await _spawn_hdhive_fetch(
        ctx=ctx,
        pan_type=pan_type,
        slug=slug,
        res_info=_find_hdhive_resource_by_slug(group_data, pan_type, slug),
        media_info=media_info,
        do_unlock=True,
        title="⏳ 解锁并获取链接中",
        initial="已进入后台解锁流程，稍后会更新结果。",
        action="unlock",
    )


async def _dispatch_hdhive_action(
    ctx: _HdhiveCallbackContext,
    group_data: dict,
    media_info: dict,
    *,
    build_main_menu: Callable[[str, dict, dict], tuple[str, Any]],
    build_pan_menu: Callable[[str, str, list, dict], tuple[str, Any]],
    build_unlock_confirm: Callable[[str, dict, str], tuple[str, Any]] | None,
) -> None:
    if ctx.action == "back":
        await _handle_hdhive_back(ctx, group_data, media_info, build_main_menu)
    elif ctx.action == "pan":
        await _handle_hdhive_pan(ctx, group_data, media_info, build_pan_menu)
    elif ctx.action == "res":
        await _handle_hdhive_res(ctx, group_data, media_info, build_unlock_confirm)
    elif ctx.action == "unlock":
        await _handle_hdhive_unlock(ctx, group_data, media_info)
    else:
        await tg_answer_callback(ctx.cbid, "未知操作")


async def process_hdhive_callback(cb: Dict[str, Any]) -> None:
    ctx = _hdhive_callback_context(cb)
    if not ctx.data.startswith(ctx.prefix):
        await tg_answer_callback(ctx.cbid, "已忽略")
        return

    await _ack_hdhive_callback(ctx)
    item = await _load_hdhive_session(ctx)
    if not item:
        return

    views = _views_module()
    build_main_menu = views.build_main_menu if hasattr(views, "build_main_menu") else None
    build_pan_menu = views.build_pan_menu if hasattr(views, "build_pan_menu") else None
    build_unlock_confirm = views.build_unlock_confirm if hasattr(views, "build_unlock_confirm") else None
    meta = item.data
    await _dispatch_hdhive_action(
        ctx,
        meta.get("group_data", {}),
        meta.get("media_info", {}),
        build_main_menu=build_main_menu,
        build_pan_menu=build_pan_menu,
        build_unlock_confirm=build_unlock_confirm,
    )
