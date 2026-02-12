from __future__ import annotations

"""Telegram bot menu builders.

Separated from tg_bot.service to keep modules smaller and reduce circular
dependencies with sub-flows (e.g., 115 dir picker needing to go "back" to menu).
"""
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


from typing import Any, Dict, Optional

import asyncio

from tg_bot.callbacks.prefixes import CBPrefix
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_send_message, tg_edit_message_kb

# storage helpers (menu rendering depends on current lixian settings)
from tg_bot.storage import get_lixian_dir_pick_mode

# Menu callbacks (main / lixian / link)
_MENU_CB_PREFIX = CBPrefix.MENU


def _help_text() -> str:
    return (
        "📌 使用说明\n"
        "\n"
        "主命令：/start /help /account /lixian /link /hotlist /115login\n"
        "其余功能建议用按钮进入（也支持手动输入隐藏命令）。\n"
        "\n"
        "✅ 115 离线下载（Cookie 必有）\n"
        "• 直接发送 magnet/ed2k/ftp 链接（一条消息多行，数量不限制）\n"
        "• http(s) 直链不会自动当作离线任务（会走普通链接/确认流程）\n"
        "• 指定目录（不改默认目录）：\n"
        "  dir=<目录CID>\n"
        "  magnet:?xt=urn:btih:...\n"
        "  magnet:?xt=urn:btih:...\n"
        "• 选择/保存默认目录：/lixian → 📂 选择离线目录 → ✅ 选当前目录\n"
        "• 查看队列：/lixian → 📊 队列（或输入 /queue）\n"
        "\n"
        "🔗 分享链接 / 订阅（TMDB → MediaHelp）\n"
        "• 发送 115 分享链接：自动识别并创建/更新订阅（可附带 tmdb:12345）\n"
        "• /s <片名/年份/季>：搜索 TMDB 并一键创建订阅（例：/s 咽喉 2024 或 /s 咽喉 S01）\n"
        "• /search <关键词>：只搜索 TMDB（不订阅）\n"
        "\n"
        "🧩 隐藏命令（不在命令菜单里，但可以手动输入）\n"
        "• /subs：订阅列表\n"
        "• /run <编号/关键词>：执行订阅（按提示选择）\n"
        "• /dir：选择 115 目录（同 /lixian 菜单）\n"
        "• /queue：查看 115 任务队列\n"
        "• /resetpwd：重置后台管理员密码（仅私聊，需授权）\n"
    )


def _fmt_version() -> str:
    try:
        v = str(getattr(get_settings(), "APP_VERSION", "") or "").strip()
        return v or "unknown"
    except Exception:
        biz.detail("⚠️ 获取版本号失败", exc_info=True)
        return "unknown"


def _kb_main() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "📥 /lixian 离线下载", "callback_data": f"{_MENU_CB_PREFIX}go:lixian"}],
            [{"text": "🔗 /link 分享链接", "callback_data": f"{_MENU_CB_PREFIX}go:link"}],
            [{"text": "🔥 /hotlist 热榜订阅", "callback_data": f"{_MENU_CB_PREFIX}go:hotlist"}],
            [{"text": "🧾 /account 账号信息", "callback_data": f"{_MENU_CB_PREFIX}go:account"}],
            [
                {"text": "🆔 Chat ID", "callback_data": f"{_MENU_CB_PREFIX}act:chatid"},
                {"text": "❓ 帮助", "callback_data": f"{_MENU_CB_PREFIX}go:help"},
            ],
        ]
    }


async def _kb_lixian(user_id: int) -> Dict[str, Any]:
    mode = await asyncio.to_thread(get_lixian_dir_pick_mode, user_id)
    # default => submit directly; ask => prompt a directory picker each time
    tag = "✅" if mode == "ask" else "❌"
    return {
        "inline_keyboard": [
            [{"text": "🔐 115 扫码登录", "callback_data": f"{_MENU_CB_PREFIX}act:115login"}],
            [{"text": "📂 选择离线目录", "callback_data": f"{_MENU_CB_PREFIX}act:dir"}],
            [{"text": f"🧭 提交前选目录：{tag}", "callback_data": f"{_MENU_CB_PREFIX}act:dirpick"}],
            [
                {"text": "🧹 恢复默认目录", "callback_data": f"{_MENU_CB_PREFIX}act:dirreset"},
                {"text": "📊 队列", "callback_data": f"{_MENU_CB_PREFIX}act:queue"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{_MENU_CB_PREFIX}go:main"}],
        ]
    }


def _kb_link() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "📋 订阅列表", "callback_data": f"{_MENU_CB_PREFIX}act:sub"},
                {"text": "▶️ 执行订阅", "callback_data": f"{_MENU_CB_PREFIX}act:runmenu"},
            ],
            [
                {"text": "🔗 绑定", "callback_data": f"{_MENU_CB_PREFIX}act:bind_help"},
                {"text": "🧷 查询绑定", "callback_data": f"{_MENU_CB_PREFIX}act:map_help"},
                {"text": "🧹 解除绑定", "callback_data": f"{_MENU_CB_PREFIX}act:unbind_help"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{_MENU_CB_PREFIX}go:main"}],
        ]
    }


def _kb_help() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "📥 /lixian", "callback_data": f"{_MENU_CB_PREFIX}go:lixian"},
                {"text": "🔗 /link", "callback_data": f"{_MENU_CB_PREFIX}go:link"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{_MENU_CB_PREFIX}go:main"}],
        ]
    }


async def _send_main_menu(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    """Send main menu."""
    text = (
        "👋 主菜单\n"
        "- /lixian：115 离线 / 登录 / 目录 / 队列\n"
        "- /link：分享链接订阅 / 绑定 / 执行\n"
        "- /hotlist：热榜订阅（豆瓣榜单）\n"
        "- /account：账号信息（MediaHelp / 115）\n"
        "\n"
        f"版本：{_fmt_version()}"
    )
    kb = _kb_main()
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def _send_lixian_menu(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    text = "📥 115 离线菜单\n请选择："
    kb = await _kb_lixian(user_id)
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def _send_link_menu(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    text = "🔗 分享链接 / 订阅菜单\n请选择："
    kb = _kb_link()
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def _send_help_view(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    text = _help_text()
    kb = _kb_help()
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)
