from __future__ import annotations

from importlib import import_module
from typing import Optional

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _hotlist_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HOTLIST)


def _ui_router_flow_module():
    return import_module("tg_bot.features.hotlist.ui_router_flow")


def _commands_module():
    return import_module("tg_bot.features.hotlist.commands")


def _ui_pages_module():
    return import_module("tg_bot.features.hotlist.ui_pages")


async def handle_hotlist_callback(cb):
    return await _ui_router_flow_module().handle_hotlist_callback(cb)


async def handle_cmd_hotlist(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_add(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_add(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_builtin(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_builtin(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_del(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_del(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_ignore(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_ignore(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_ignores(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_ignores(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_rules(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_rules(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_rule(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_rule(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_unignore(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_unignore(chat_id, user_id, chat_type, text)


async def handle_cmd_hotlist_subs(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _commands_module().handle_cmd_hotlist_subs(chat_id, user_id, chat_type, text)


async def show_hotlist_preview(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    message_id: Optional[int] = None,
) -> None:
    return await _ui_pages_module().show_hotlist_preview(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        url=url,
        message_id=message_id,
    )


def is_douban_hotlist_url(url: str) -> bool:
    return _ui_pages_module().is_douban_hotlist_url(url)


__all__ = [
    "is_douban_hotlist_url",
    "show_hotlist_preview",
    "handle_hotlist_callback",
    "handle_cmd_hotlist",
    "handle_cmd_hotlist_builtin",
    "handle_cmd_hotlist_add",
    "handle_cmd_hotlist_del",
    "handle_cmd_hotlist_ignores",
    "handle_cmd_hotlist_rules",
    "handle_cmd_hotlist_rule",
    "handle_cmd_hotlist_ignore",
    "handle_cmd_hotlist_unignore",
    "handle_cmd_hotlist_subs",
]


def register_callbacks(reg) -> None:
    """Register callback routes for this feature."""
    try:
        prefix = _hotlist_cb_prefix()
    except ImportError as e:
        biz.detail(
            "ℹ️ [热榜功能]无法导入回调前缀模块：回调路由注册失败。"
            "可能原因：模块不存在、循环导入、或模块初始化错误。"
            "影响：热榜功能的回调处理将无法注册,用户无法使用热榜交互功能",
            reason=type(e).__name__,
            exc_info=True,
        )
        return
    reg.add_prefix(prefix, handle_hotlist_callback, name="hotlist")


def register_commands(reg, *, chat_id: int, user_id: int, chat_type: str, args, arg_text: str) -> None:
    """Register command handlers for this feature."""

    async def _cmd_hotlist() -> None:
        await handle_cmd_hotlist(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_add() -> None:
        await handle_cmd_hotlist_add(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_del() -> None:
        await handle_cmd_hotlist_del(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_ignore() -> None:
        await handle_cmd_hotlist_ignore(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_unignore() -> None:
        await handle_cmd_hotlist_unignore(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_ignores() -> None:
        await handle_cmd_hotlist_ignores(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_rules() -> None:
        await handle_cmd_hotlist_rules(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_rule() -> None:
        await handle_cmd_hotlist_rule(chat_id, user_id, chat_type, arg_text)

    async def _cmd_hotlist_builtin() -> None:
        await handle_cmd_hotlist_builtin(chat_id, user_id, chat_type, arg_text)

    # command aliases
    reg.add(["hotlist", "holist"], _cmd_hotlist)
    reg.add(["hotlist_add"], _cmd_hotlist_add)
    reg.add(["hotlist_del"], _cmd_hotlist_del)
    reg.add(["hotlist_ignore"], _cmd_hotlist_ignore)
    reg.add(["hotlist_unignore"], _cmd_hotlist_unignore)
    reg.add(["hotlist_ignores"], _cmd_hotlist_ignores)
    reg.add(["hotlist_rules"], _cmd_hotlist_rules)
    reg.add(["hotlist_rule"], _cmd_hotlist_rule)
    reg.add(["hotlist_builtin"], _cmd_hotlist_builtin)


def register_url_handlers(reg) -> None:
    """Register URL handlers for this feature.

    This allows router orchestration to stay table-driven while enabling
    douban hotlist preview to *consume* matching URLs.
    """

    async def _handle_one(*, chat_id: int, user_id: int, chat_type: str, url: str, ctx=None) -> bool:
        await show_hotlist_preview(chat_id=chat_id, user_id=user_id, chat_type=chat_type, url=url)
        return True

    reg.add(name="hotlist-preview", match=is_douban_hotlist_url, handle_one=_handle_one)
