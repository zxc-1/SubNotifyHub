"""Telegram bot menu builders.

Separated from tg_bot.service to keep modules smaller and reduce circular
dependencies with sub-flows (e.g., 115 dir picker needing to go "back" to menu).
"""

from __future__ import annotations

import asyncio
from importlib import import_module
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_edit_message_kb, tg_send_message

biz = get_biz_logger(__name__)


# storage helpers (menu rendering depends on current lixian settings)


def _storage_module():
    return import_module("tg_bot.storage")


def get_lixian_dir_pick_mode(*args, **kwargs):
    return _storage_module().get_lixian_dir_pick_mode(*args, **kwargs)


# Menu callbacks (main / lixian / link)


def _menu_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.MENU)


def __getattr__(name: str):
    if name == "_MENU_CB_PREFIX":
        return _menu_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"_MENU_CB_PREFIX"})


def _is_hotlist_enabled() -> bool:
    try:
        return bool(getattr(get_settings(), "HOTLIST_ENABLED", True))
    except Exception as e:
        biz.warn_once("⚠️ 获取热榜开关失败：将按启用处理。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return True


def _help_text() -> str:
    commands = ["/start", "/help", "/account", "/lixian", "/link", "/crawler", "/rapid"]
    if _is_hotlist_enabled():
        commands.append("/hotlist")
    commands.append("/115login")
    return (
        "📌 使用说明\n"
        "\n"
        f"主命令：{' '.join(commands)}\n"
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
        "🕷 采集投递\n"
        "• /crawler：打开采集投递面板\n"
        "• /csearch <关键词|ID>：搜索入库条目\n"
        "• /cdeliver <ID> [115|cd2]：投递条目\n"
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
    except Exception as e:
        biz.warn_once("⚠️ 获取版本号失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return "unknown"


def _kb_main() -> Dict[str, Any]:
    prefix = _menu_cb_prefix()
    rows = [
        [{"text": "📥 /lixian 离线下载", "callback_data": f"{prefix}go:lixian"}],
        [{"text": "🔗 /link 分享链接", "callback_data": f"{prefix}go:link"}],
        [{"text": "🕷 /crawler 采集投递", "callback_data": f"{prefix}go:crawler"}],
        [{"text": "⚡ /rapid 秒传任务", "callback_data": f"{prefix}go:rapid"}],
    ]
    if _is_hotlist_enabled():
        rows.append([{"text": "🔥 /hotlist 热榜订阅", "callback_data": f"{prefix}go:hotlist"}])
    rows.extend(
        [
            [{"text": "🧾 /account 账号信息", "callback_data": f"{prefix}go:account"}],
            [
                {"text": "🆔 Chat ID", "callback_data": f"{prefix}act:chatid"},
                {"text": "❓ 帮助", "callback_data": f"{prefix}go:help"},
            ],
        ]
    )
    return {"inline_keyboard": rows}


async def _kb_lixian(user_id: int) -> Dict[str, Any]:
    prefix = _menu_cb_prefix()
    mode = await asyncio.to_thread(get_lixian_dir_pick_mode, user_id)
    # default => submit directly; ask => prompt a directory picker each time
    tag = "✅" if mode == "ask" else "❌"
    return {
        "inline_keyboard": [
            [{"text": "🔐 115 扫码登录", "callback_data": f"{prefix}act:115login"}],
            [{"text": "📂 选择离线目录", "callback_data": f"{prefix}act:dir"}],
            [{"text": f"🧭 提交前选目录：{tag}", "callback_data": f"{prefix}act:dirpick"}],
            [
                {"text": "🧹 恢复默认目录", "callback_data": f"{prefix}act:dirreset"},
                {"text": "📊 队列", "callback_data": f"{prefix}act:queue"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{prefix}go:main"}],
        ]
    }


def _kb_link() -> Dict[str, Any]:
    prefix = _menu_cb_prefix()
    return {
        "inline_keyboard": [
            [
                {"text": "📋 订阅列表", "callback_data": f"{prefix}act:sub"},
                {"text": "▶️ 执行订阅", "callback_data": f"{prefix}act:runmenu"},
            ],
            [
                {"text": "🔗 绑定", "callback_data": f"{prefix}act:bind_help"},
                {"text": "🧷 查询绑定", "callback_data": f"{prefix}act:map_help"},
                {"text": "🧹 解除绑定", "callback_data": f"{prefix}act:unbind_help"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{prefix}go:main"}],
        ]
    }


def _kb_help() -> Dict[str, Any]:
    prefix = _menu_cb_prefix()
    return {
        "inline_keyboard": [
            [
                {"text": "📥 /lixian", "callback_data": f"{prefix}go:lixian"},
                {"text": "🔗 /link", "callback_data": f"{prefix}go:link"},
            ],
            [
                {"text": "🕷 /crawler", "callback_data": f"{prefix}go:crawler"},
                {"text": "⚡ /rapid", "callback_data": f"{prefix}go:rapid"},
            ],
            [{"text": "⬅️ 返回", "callback_data": f"{prefix}go:main"}],
        ]
    }


async def _send_main_menu(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    """Send main menu."""
    lines = [
        "👋 主菜单",
        "- /lixian：115 离线 / 登录 / 目录 / 队列",
        "- /link：分享链接订阅 / 绑定 / 执行",
        "- /crawler：采集投递 / 计划 / 入库条目",
        "- /rapid：网盘分享秒传到 115",
    ]
    if _is_hotlist_enabled():
        lines.append("- /hotlist：热榜订阅（豆瓣榜单）")
    lines.extend(
        [
            "- /account：账号信息（MediaHelp / 115）",
            "",
            f"版本：{_fmt_version()}",
        ]
    )
    text = "\n".join(lines)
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
