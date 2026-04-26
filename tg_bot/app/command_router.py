from __future__ import annotations

import asyncio
import importlib
from typing import TYPE_CHECKING, Any, List

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_send_message

if TYPE_CHECKING:
    from tg_bot.app.feature_registry import CommandRegistry

biz = get_biz_logger(__name__)


def _feature_registry_module():
    return importlib.import_module("tg_bot.app.feature_registry")


def _menu_module():
    return importlib.import_module("tg_bot.common.menu")


def _storage_module():
    return importlib.import_module("tg_bot.storage")


def build_command_routes(*args: Any, **kwargs: Any) -> Any:
    return _feature_registry_module().build_command_routes(*args, **kwargs)


async def _send_help_view(*args: Any, **kwargs: Any) -> Any:
    return await _menu_module()._send_help_view(*args, **kwargs)


async def _send_link_menu(*args: Any, **kwargs: Any) -> Any:
    return await _menu_module()._send_link_menu(*args, **kwargs)


async def _send_lixian_menu(*args: Any, **kwargs: Any) -> Any:
    return await _menu_module()._send_lixian_menu(*args, **kwargs)


async def _send_main_menu(*args: Any, **kwargs: Any) -> Any:
    return await _menu_module()._send_main_menu(*args, **kwargs)


def set_lixian_dir_pick_mode(*args: Any, **kwargs: Any) -> Any:
    return _storage_module().set_lixian_dir_pick_mode(*args, **kwargs)


async def handle_command(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    cmd: str,
    args: List[str] | None = None,
    arg_text: str = "",
) -> bool:
    """Handle bot commands in a table-driven manner.

    Returns True if handled.
    """
    cmd = str(cmd or "").strip().lstrip("/").lower()
    args = list(args or [])

    async def _cmd_start_menu() -> None:
        await _send_main_menu(chat_id, user_id)

    async def _cmd_help() -> None:
        await _send_help_view(chat_id, user_id)

    async def _cmd_lixian() -> None:
        await _send_lixian_menu(chat_id, user_id)

    async def _cmd_link() -> None:
        await _send_link_menu(chat_id, user_id)

    async def _cmd_resetpwd() -> None:
        """Reset Web Admin password and send the new password via TG.

        SECURITY:
        - Requires TG authorization (TG_BOT_ALLOWED_USER_IDS).
        - Only allowed in private chat to reduce leakage risk.
        - Sets must_change_password=True so web UI forces change next login.
        """
        if str(chat_type or "") != "private":
            await tg_send_message(chat_id, "⚠️ /resetpwd 只能在私聊中使用（避免密码泄露）")
            return

        try:
            from core.admin_auth import generate_random_password, hash_password, save_admin_credentials
        except Exception:
            biz.fail("❌ 重置管理员密码失败：无法加载安全模块（admin_auth）。建议检查镜像/代码是否完整以及依赖是否可导入。", exc_info=True)
            await tg_send_message(chat_id, "❌ 重置失败：无法加载安全模块")
            return

        settings = get_settings()
        new_password = generate_random_password(10)
        password_hash = hash_password(new_password)

        try:
            await asyncio.to_thread(
                save_admin_credentials,
                settings.ADMIN_USERNAME,
                password_hash,
                settings,
                True,
            )
        except TypeError:
            # Backward-compatible call signature
            await asyncio.to_thread(
                save_admin_credentials,
                settings.ADMIN_USERNAME,
                password_hash,
                settings=settings,
                must_change_password=True,
            )
        except Exception:
            biz.fail("❌ 重置管理员密码失败：写入管理员凭据文件失败。建议检查 /data 挂载路径与文件权限。", exc_info=True)
            await tg_send_message(chat_id, "❌ 重置失败：无法写入管理员密码文件（检查 /data 权限）")
            return

        msg = (
            "✅ 已重置后台管理员密码（下次登录需修改）\n\n"
            f"用户名：{settings.ADMIN_USERNAME}\n"
            f"新密码：{new_password}\n\n"
            "请尽快登录后台 /admin 修改为你自己的强密码。"
        )
        await tg_send_message(chat_id, msg)

    async def _cmd_version() -> None:
        v = str(getattr(get_settings(), "APP_VERSION", "") or "").strip() or "unknown"
        await tg_send_message(chat_id, f"版本：{v}")

    async def _cmd_chatid() -> None:
        await tg_send_message(chat_id, f"Chat ID: {chat_id}\nUser ID: {user_id}\nChatType: {chat_type}")

    async def _cmd_dirset() -> None:
        await asyncio.to_thread(set_lixian_dir_pick_mode, user_id, "ask")
        await tg_send_message(chat_id, "🧭 已开启：提交前弹出目录选择")

    async def _cmd_dirreset() -> None:
        await asyncio.to_thread(set_lixian_dir_pick_mode, user_id, "default")
        await tg_send_message(chat_id, "🧭 已关闭：使用默认目录直接提交")

    def _builtin_register(reg: CommandRegistry) -> None:
        # menu
        reg.add(["start", "menu"], _cmd_start_menu)
        reg.add(["help", "h"], _cmd_help)
        # panels
        reg.add(["lixian", "115", "off"], _cmd_lixian)
        reg.add(["link", "bind"], _cmd_link)
        # misc / compat
        reg.add(["version"], _cmd_version)
        reg.add(["chatid"], _cmd_chatid)
        reg.add(["resetpwd", "reset_password", "resetpass"], _cmd_resetpwd)
        reg.add(["dirset"], _cmd_dirset)
        reg.add(["dirreset"], _cmd_dirreset)

    cmd_routes = build_command_routes(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        args=args,
        arg_text=arg_text,
        builtin_register=_builtin_register,
    )

    fn = cmd_routes.get(cmd)
    if fn is None:
        return False
    await fn()
    return True
