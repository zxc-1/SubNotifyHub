"""Telegram picker for the directory used by new native subscriptions."""

import html
import re
from uuid import uuid4

from application.usecases.subscription_entrypoints import get_native_subscription_backend, library_actor, native_selected
from domain.media_workflows.errors import MediaWorkflowError
from ports import tg_bot_api
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common.callback_guard import CALLBACK_GUARD
from tg_bot.common.session_manager import SESSION_MANAGER

_SCOPE = "native-subscription-directory"
_TTL = 10 * 60


def _back_button(origin):
    if re.fullmatch(r"[mt]?[0-9]{1,20}:[0-9]{1,8}", origin):
        return {"text": "⬅️ 返回订阅详情", "callback_data": f"{CBPrefix.MENU}sub:{origin}"}
    return {"text": "⬅️ 返回账号", "callback_data": f"{CBPrefix.MENU}go:account"}


async def _render(ctx, backend, actor, state):
    folder_id, _ = state["path"][-1]
    page = await backend.directory_page(actor, state["binding_id"], folder_id, cursor=state["cursors"][-1], limit=20)
    folders = [(str(row["file_id"]), str(row["name"])) for row in page["items"] if row["is_dir"]]
    token = SESSION_MANAGER.create(
        _SCOPE,
        chat_id=ctx.chat_id,
        user_id=ctx.user_id,
        message_id=ctx.message_id,
        token=uuid4().hex,
        ttl_sec=_TTL,
        data={**state, "folders": folders, "next": page["next_cursor"]},
    )

    def button(label, action):
        return {"text": label, "callback_data": f"{CBPrefix.MENU}subdir:{action}:{token}"}

    rows = [[button("✅ 选当前目录", "save")]]
    rows.extend([button(f"📁 {name[:45]}", f"open{index}")] for index, (_, name) in enumerate(folders))
    navigation = []
    if len(state["path"]) > 1:
        navigation.append(button("⬆️ 上一级", "up"))
    if len(state["cursors"]) > 1:
        navigation.append(button("⬅️ 上一页", "prev"))
    if page["next_cursor"] is not None:
        navigation.append(button("下一页 ➡️", "next"))
    if navigation:
        rows.append(navigation)
    rows.append([_back_button(state["origin"])])
    location = html.escape(" / ".join(name for _, name in state["path"])[-380:])
    current_default = "根目录" if state["root_id"] == "0" else state["root_id"]
    text = f"📁 订阅默认目录：{current_default}\n当前位置：{location}（第 {len(state['cursors'])} 页）"
    edited = await tg_bot_api.tg_edit_message_kb(ctx.chat_id, ctx.message_id, text, reply_markup={"inline_keyboard": rows})
    if edited is False:
        SESSION_MANAGER.pop(_SCOPE, token)
        raise MediaWorkflowError("TELEGRAM_EDIT_FAILED", "目录菜单更新失败")


def _navigate(action, state):
    if action == "next" and state["next"] is not None:
        return {**state, "cursors": [*state["cursors"], state["next"]]}
    if action == "prev" and len(state["cursors"]) > 1:
        return {**state, "cursors": state["cursors"][:-1]}
    if action == "up" and len(state["path"]) > 1:
        return {**state, "path": state["path"][:-1], "cursors": [None]}
    if match := re.fullmatch(r"open([0-9]{1,2})", action):
        index = int(match[1])
        if index < len(state["folders"]):
            return {**state, "path": [*state["path"], state["folders"][index]], "cursors": [None]}
    raise MediaWorkflowError("INVALID_DIRECTORY_ACTION", "目录按钮已失效")


async def _dispatch(ctx, backend):
    actor = library_actor("tg", str(ctx.user_id))
    if ctx.act == "start":
        defaults = await backend.directory_defaults(actor)
        await _render(
            ctx,
            backend,
            actor,
            {
                **defaults,
                "instance": backend.backend_instance_id,
                "path": [("0", "根目录")],
                "cursors": [None],
                "origin": ctx.arg,
            },
        )
        return ""

    session = SESSION_MANAGER.get_item(_SCOPE, ctx.arg, touch=False)
    if session is None:
        return "目录选择已过期，请重新打开"
    if (session.chat_id, session.user_id, session.message_id) != (ctx.chat_id, ctx.user_id, ctx.message_id):
        return "无权限使用此目录选择"
    state = session.data
    if backend.backend_instance_id != state["instance"]:
        SESSION_MANAGER.pop(_SCOPE, ctx.arg)
        return "原生订阅后端已切换，请重新打开目录"
    if ctx.act == "save":
        folder_id, name = state["path"][-1]
        await backend.set_default_directory(actor, state["binding_id"], folder_id, state["revision"], f"tg-dir:{session.token}")
        await tg_bot_api.tg_edit_message_kb(
            ctx.chat_id,
            ctx.message_id,
            f"✅ 已保存订阅默认目录：{html.escape(name[:160])}",
            reply_markup={"inline_keyboard": [[_back_button(state["origin"])]]},
        )
    else:
        await _render(ctx, backend, actor, _navigate(ctx.act, state))
    SESSION_MANAGER.pop(_SCOPE, ctx.arg)
    return ""


async def handle_directory_callback(ctx):
    if not native_selected() or not ctx.user_id or not ctx.message_id:
        await tg_bot_api.tg_answer_callback(ctx.cbid, "原生订阅目录暂不可用，请重新打开")
        return
    async with CALLBACK_GUARD.guard(f"native-dir:{ctx.chat_id}:{ctx.message_id}", ttl_sec=15) as acquired:
        if not acquired:
            await tg_bot_api.tg_answer_callback(ctx.cbid, "目录操作处理中")
            return
        try:
            message = await _dispatch(ctx, get_native_subscription_backend())
        except MediaWorkflowError as exc:
            if exc.code in {"CREDENTIAL_UNAVAILABLE", "ACCOUNT_IDENTITY_CHANGED"}:
                message = f"请在本地配置并验证 115 账号（{exc.code}）"
            else:
                message = f"目录操作未完成（{exc.code}），请重新打开目录"
        await tg_bot_api.tg_answer_callback(ctx.cbid, message)
