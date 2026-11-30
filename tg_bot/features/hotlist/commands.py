from __future__ import annotations

from importlib import import_module
from typing import List

from core.logging import get_biz_logger
from douban_hotlist.config_state import CONFIG_WRITE_ERRORS
from douban_hotlist.rules import (
    format_auto_rules,
    read_auto_rules,
    read_top_n,
)
from douban_hotlist.store import (
    add_ignore,
    count_ignores,
    create_subscription,
    delete_subscription,
    get_subscription,
    list_ignores,
    list_subscriptions,
    patch_subscription_filters,
    remove_ignore,
)
from douban_hotlist.utils import (
    canonical_list_url,
    canonical_subject_url,
    extract_list_key,
    extract_subject_id,
)
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_send_message

from .availability import HOTLIST_DISABLED_MESSAGE, is_hotlist_enabled
from .rule_logic import apply_rule_tokens, collect_deleted_rule_keys, remove_rule_keys

biz = get_biz_logger(__name__)


def _ui_pages_module():
    return import_module("tg_bot.features.hotlist.ui_pages")


def _default_mode(chat_type: str) -> str:
    # 模式已移除：固定为 incremental
    return "incremental"


def _owner_chat_id(current_chat_id: int) -> int:
    """All hotlist data belong to TG_CHAT_ID (group) if configured."""
    try:
        s = get_settings()
        gid = int(getattr(s, "TG_CHAT_ID", 0) or 0)
        return gid if gid else int(current_chat_id)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ [热榜命令]获取群组ID失败：无法从配置中读取 TG_CHAT_ID。"
            "可能原因：配置项不存在、数据类型转换失败、或属性访问异常。"
            "影响：将使用当前会话 ID 作为群组 ID",
            chat_id=current_chat_id,
            reason=type(e).__name__,
            exc_info=True,
        )
        return int(current_chat_id)


def _command_args(text: str, command_name: str) -> list[str]:
    parts = str(text or "").strip().split()
    if parts and parts[0].lstrip("/").split("@", 1)[0] == command_name:
        return parts[1:]
    return parts


def already_subscribed_text(list_key: str) -> str:
    return f"ℹ️ 已经订阅过：{list_key}\n原有的补抓进度和规则都保留，没有改动。想从头开始，先 /hotlist_del 再重新订阅。"


async def _send_disabled_if_needed(chat_id: int) -> bool:
    if is_hotlist_enabled():
        return False
    await tg_send_message(chat_id, HOTLIST_DISABLED_MESSAGE)
    return True


async def handle_cmd_hotlist(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    # Default: show interactive menu, like other subsystems.
    # Use `/hotlist ls` to show the legacy plain-text output.
    arg = str(text or "").strip().lower()
    owner_id = _owner_chat_id(chat_id)
    if arg in ("ls", "list", "text"):
        subs = list_subscriptions(chat_id=owner_id)
        if not subs:
            await tg_send_message(
                chat_id,
                "当前没有热榜订阅。\n\n发送豆瓣榜单链接（subject_collection）即可弹出订阅面板，或用 /hotlist_add <链接>。\n内置常用榜单：/hotlist_builtin",
            )
            return

        lines: List[str] = []
        lines.append(f"📌 当前热榜订阅：{len(subs)} 个")
        for i, sub in enumerate(subs, start=1):
            lk = str(sub.get("list_key") or "")
            lu = str(sub.get("list_url") or "")
            f = sub.get("filters") if isinstance(sub, dict) else {}
            if not isinstance(f, dict):
                f = {}
            ign = count_ignores(chat_id=owner_id, list_key=lk)
            ign_s = f"忽略 {ign}" if ign else ""
            rules_s = format_auto_rules(read_auto_rules(f))
            top_n = read_top_n(f)
            tn_s = f"Top{top_n}" if top_n else ""
            lines.append(f"{i}. {lk} {tn_s} {ign_s}\n   {lu}\n   规则：{rules_s}")

        lines.append("\n打开交互面板：/hotlist")
        lines.append("取消订阅：/hotlist_del <list_key>")
        lines.append("内置常用榜单：/hotlist_builtin")
        await tg_send_message(chat_id, "\n".join(lines))
        return

    await _ui_pages_module().show_hotlist_root(chat_id=chat_id, user_id=user_id, chat_type=chat_type, message_id=None)


async def handle_cmd_hotlist_builtin(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    """Show built-in hotlist presets (button UI)."""
    if await _send_disabled_if_needed(chat_id):
        return
    await _ui_pages_module().show_hotlist_builtins_menu(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        page=0,
        message_id=None,
    )


async def handle_cmd_hotlist_rules(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    owner_id = _owner_chat_id(chat_id)
    # /hotlist_rules <list_key>
    parts = str(text or "").strip().split(maxsplit=1)
    lk = parts[1].strip() if len(parts) > 1 else ""
    if not lk:
        await tg_send_message(chat_id, "用法：/hotlist_rules <list_key>")
        return
    sub = get_subscription(chat_id=owner_id, list_key=lk)
    if not sub:
        await tg_send_message(chat_id, f"未订阅：{lk}")
        return
    f = sub.get("filters") if isinstance(sub, dict) else {}
    if not isinstance(f, dict):
        f = {}
    top_n = read_top_n(f)
    rules = dict(f.get("auto_rules") or {})
    rules_s = format_auto_rules(rules)
    lines: List[str] = []
    lines.append(f"🧹 {lk} 规则（影响订阅建任务筛选）")
    if top_n:
        lines.append(f"- 通知 TopN：{top_n}")
    lines.append(f"- 规则：{rules_s}")
    lines.append("")
    lines.append("设置：/hotlist_rule <list_key> min_rating=8 auto_top_n=10 media=movie year_min=2010 tag_black=综艺")
    lines.append("清空：/hotlist_rule <list_key> clear")
    lines.append("删除某项：/hotlist_rule <list_key> del=kw_black")
    await tg_send_message(chat_id, "\n".join(lines))


async def handle_cmd_hotlist_rule(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    owner_id = _owner_chat_id(chat_id)
    # /hotlist_rule <list_key> ...
    parts = _command_args(text, "hotlist_rule")
    if len(parts) < 2:
        await tg_send_message(
            chat_id,
            "用法：/hotlist_rule <list_key> min_rating=8 auto_top_n=10 media=movie|tv year_min=2010 year_max=2024 kw_black=综艺,真人秀 tag_black=纪录片\n"
            "清空：/hotlist_rule <list_key> clear\n"
            "删除：/hotlist_rule <list_key> del=kw_black",
        )
        return
    lk = str(parts[0]).strip()
    if not lk:
        await tg_send_message(chat_id, "参数错误：缺少 list_key")
        return
    sub = get_subscription(chat_id=owner_id, list_key=lk)
    if not sub:
        await tg_send_message(chat_id, f"未订阅：{lk}")
        return
    f = sub.get("filters") if isinstance(sub, dict) else {}
    if not isinstance(f, dict):
        f = {}
    rules = read_auto_rules(f)

    # clear
    rule_tokens = parts[1:]

    clear = len(rule_tokens) == 1 and rule_tokens[0].lower() in ("clear", "reset")
    try:
        updated_rules = {} if clear else apply_rule_tokens(remove_rule_keys(rules, collect_deleted_rule_keys(rule_tokens)), rule_tokens)
        patch_subscription_filters(
            chat_id=owner_id,
            list_key=lk,
            patch={"auto_rules": updated_rules},
            expected_version=int(sub.get("rules_version") or 0),
            expected_generation=sub.get("generation"),
        )
    except CONFIG_WRITE_ERRORS as exc:
        await tg_send_message(chat_id, f"规则更新失败：{exc}")
        return
    if clear:
        await tg_send_message(chat_id, f"🧹 已清空规则：{lk}")
        return
    await tg_send_message(chat_id, f"✅ 已更新规则：{lk}\n当前：{format_auto_rules(updated_rules)}")


async def handle_cmd_hotlist_add(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    owner_id = _owner_chat_id(chat_id)
    # /hotlist_add <url>
    args = _command_args(text, "hotlist_add")
    arg = args[0].strip() if args else ""
    if not arg:
        await tg_send_message(chat_id, "用法：/hotlist_add <豆瓣榜单链接>")
        return
    lk = extract_list_key(arg)
    if not lk:
        await tg_send_message(chat_id, "未识别到榜单链接（需要包含 /subject_collection/<key> ）")
        return
    mode = _default_mode(chat_type)
    was = get_subscription(chat_id=owner_id, list_key=lk)
    if was:
        # 和网页 /add 一样：已订阅时什么都不改，不重置补抓游标、基线和规则
        await tg_send_message(chat_id, already_subscribed_text(lk))
        return
    try:
        created = create_subscription(
            chat_id=owner_id,
            list_key=lk,
            list_url=canonical_list_url(lk),
            mode=mode,
            system_filters={
                "sub_policy": "new_only",
                "page_size": 20,
                "baseline_pages": 1,
                "backfill_cursor": 0,
                "baseline_ready": False,
                "baseline_attempts": 0,
            },
        )
    except CONFIG_WRITE_ERRORS as exc:
        await tg_send_message(chat_id, f"订阅失败：{exc}")
        return
    if not created:
        await tg_send_message(chat_id, already_subscribed_text(lk))
        return
    await tg_send_message(chat_id, f"✅ 已订阅：{lk}")

    # Baseline init for new subscriptions: init snapshot + seen-set (NO auto-create).
    if not was:
        try:
            from core.task_registry import create_task_logged
            from douban_hotlist.backfill import init_baseline_after_subscribe

            create_task_logged(init_baseline_after_subscribe(chat_id=owner_id, list_key=lk), name="hotlist_baseline")
        except (ImportError, RuntimeError) as e:
            # best-effort
            biz.detail(
                "ℹ️ [热榜命令]基线初始化任务创建失败：无法创建热榜基线初始化后台任务。"
                "可能原因：模块导入失败、任务注册表不可用、或运行时错误。"
                "影响：新订阅的热榜将缺少初始快照和已见集合,可能影响后续更新检测",
                list_key=lk,
                reason=type(e).__name__,
                exc_info=True,
            )


async def handle_cmd_hotlist_del(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    owner_id = _owner_chat_id(chat_id)
    rest = str(text or "").strip().split(maxsplit=1)
    arg = rest[1].strip() if len(rest) > 1 else ""
    if not arg:
        await tg_send_message(chat_id, "用法：/hotlist_del <list_key>")
        return
    lk = arg.strip()
    delete_subscription(chat_id=owner_id, list_key=lk)
    await tg_send_message(chat_id, f"🗑️ 已取消订阅：{lk}")


async def handle_cmd_hotlist_ignore(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    owner_id = _owner_chat_id(chat_id)
    # /hotlist_ignore <list_key> <subject_id|url>
    parts = str(text or "").strip().split()
    if len(parts) < 3:
        await tg_send_message(chat_id, "用法：/hotlist_ignore <list_key> <subject_id 或豆瓣条目链接>")
        return
    lk = str(parts[1]).strip()
    arg = str(parts[2]).strip()
    sid = extract_subject_id(arg) or arg
    sid = sid.strip()
    if not lk or not sid:
        await tg_send_message(chat_id, "参数错误：缺少 list_key 或 subject_id")
        return
    add_ignore(chat_id=owner_id, list_key=lk, subject_id=sid)
    n = count_ignores(chat_id=owner_id, list_key=lk)
    await tg_send_message(chat_id, f"🙈 已忽略：{sid}（{lk}，当前忽略 {n} 条）")


async def handle_cmd_hotlist_unignore(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    owner_id = _owner_chat_id(chat_id)
    # /hotlist_unignore <list_key> <subject_id|url>
    parts = str(text or "").strip().split()
    if len(parts) < 3:
        await tg_send_message(chat_id, "用法：/hotlist_unignore <list_key> <subject_id 或豆瓣条目链接>")
        return
    lk = str(parts[1]).strip()
    arg = str(parts[2]).strip()
    sid = extract_subject_id(arg) or arg
    sid = sid.strip()
    if not lk or not sid:
        await tg_send_message(chat_id, "参数错误：缺少 list_key 或 subject_id")
        return
    remove_ignore(chat_id=owner_id, list_key=lk, subject_id=sid)
    n = count_ignores(chat_id=owner_id, list_key=lk)
    await tg_send_message(chat_id, f"✅ 已取消忽略：{sid}（{lk}，当前忽略 {n} 条）")


async def handle_cmd_hotlist_ignores(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    if await _send_disabled_if_needed(chat_id):
        return
    owner_id = _owner_chat_id(chat_id)
    # /hotlist_ignores [list_key]
    parts = str(text or "").strip().split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""

    if not arg:
        subs = list_subscriptions(chat_id=owner_id)
        if not subs:
            await tg_send_message(chat_id, "当前没有热榜订阅。")
            return
        lines: List[str] = ["🙈 忽略统计："]
        for sub in subs:
            lk = str(sub.get("list_key") or "")
            if not lk:
                continue
            n = count_ignores(chat_id=owner_id, list_key=lk)
            if n:
                lines.append(f"- {lk}: {n} 条")
        if len(lines) == 1:
            lines.append("（当前没有忽略条目）")
        lines.append("\n查看某个榜单的忽略列表：/hotlist_ignores <list_key>")
        await tg_send_message(chat_id, "\n".join(lines))
        return

    lk = arg.strip()
    ids = list_ignores(chat_id=owner_id, list_key=lk, limit=200)
    if not ids:
        await tg_send_message(chat_id, f"{lk} 当前没有忽略条目。")
        return

    lines2: List[str] = []
    lines2.append(f"🙈 {lk} 忽略列表：{len(ids)} 条")
    for i, sid in enumerate(ids[:50], start=1):
        lines2.append(f"{i}. {sid}  {canonical_subject_url(sid)}")
    if len(ids) > 50:
        lines2.append(f"… 还有 {len(ids) - 50} 条未展开")
    lines2.append("\n取消忽略：/hotlist_unignore <list_key> <subject_id>")
    await tg_send_message(chat_id, "\n".join(lines2))


async def handle_cmd_hotlist_subs(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    """List current hotlist subscriptions (compat command).

    Historically some routers called this as a dedicated command handler.
    We keep it as a thin wrapper over `/hotlist ls` to avoid code duplication.
    """
    await handle_cmd_hotlist(chat_id=chat_id, user_id=user_id, chat_type=chat_type, text="ls")
