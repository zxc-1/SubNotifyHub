from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from douban_hotlist.config_state import CONFIG_WRITE_ERRORS
from tg_bot.features.hotlist.availability import HOTLIST_DISABLED_MESSAGE, is_hotlist_enabled


@dataclass(frozen=True)
class PendingRuleFlowDeps:
    load_pending_rule_input: Callable[..., Any]
    delete_pending_rule_input_best_effort: Callable[..., None]
    pending_rule_modules: Callable[[], tuple[Any, Any, Any, Any, Any]]
    tg_send_message: Callable[[int, str], Awaitable[None]]
    hotlist_ui_pages: Any
    warn: Callable[..., None]


def load_pending_rule_input(*, chat_id: int, user_id: int, get_pending_rule_input: Callable[..., Any], biz: Any) -> Any:
    try:
        return get_pending_rule_input(chat_id=chat_id, user_id=user_id)
    except (ImportError, KeyError, TypeError, OSError) as exc:
        biz.warn_once("⚠️ 获取待处理规则输入失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
        return None


def pending_rule_modules() -> tuple[Any, Any, Any, Any, Any]:
    from douban_hotlist.rules import normalize_keywords, read_auto_rules
    from douban_hotlist.store import get_subscription, patch_subscription_filters
    from douban_hotlist.utils import canonical_list_url

    return normalize_keywords, read_auto_rules, get_subscription, patch_subscription_filters, canonical_list_url


def load_pending_rule_modules_or_none(
    *,
    modules_loader: Callable[[], tuple[Any, Any, Any, Any, Any]],
    warn: Callable[..., None],
) -> tuple[Any, Any, Any, Any, Any] | None:
    try:
        return modules_loader()
    except Exception as exc:
        warn(
            "⚠️ 加载待处理榜单规则 helper 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            site="tg_bot.app.dispatch_message._load_pending_rule_modules_or_none.import_helpers",
            reason="pending_rule_helper_import_failed",
            exception_policy="degrade-with-log",
            exc=exc,
        )
        return None


def build_pending_rule_context(
    *,
    pending: Any,
    chat_id: int,
    user_id: int,
    chat_type: str,
    text: str,
    hotlist_ui_pages: Any,
    canonical_list_url: Callable[[str], str],
) -> dict[str, Any]:
    list_key = str(pending.get("list_key") or "").strip()
    return {
        "chat_id": chat_id,
        "user_id": user_id,
        "owner_id": int(pending.get("owner_chat_id") or hotlist_ui_pages.owner_chat_id(chat_id)),
        "list_key": list_key,
        "list_url": str(pending.get("list_url") or "").strip() or canonical_list_url(list_key),
        "chat_type": str(pending.get("chat_type") or chat_type),
        "message_id": int(pending.get("message_id") or 0),
        "token": str(pending.get("panel_token") or "").strip(),
        "field": str(pending.get("field") or "").strip().lower(),
        "answer": str(text or "").strip(),
    }


def should_render_pending_rule_panel(context: dict[str, Any]) -> bool:
    return bool(context["message_id"] and context["token"] and context["list_key"])


def pending_rule_year_invalid_message() -> str:
    return "⚠️ 年份格式无效：请输入 2020-2024、≥2022、≤2018、2023 或 不限"


def pending_rule_missing_subscription_message() -> str:
    return "⚠️ 规则更新失败：榜单订阅不存在，请重新打开热榜规则面板后再试"


def delete_pending_rule_input_best_effort(
    *,
    chat_id: int,
    user_id: int,
    delete_pending_rule_input: Callable[..., Any],
    biz: Any,
) -> None:
    try:
        delete_pending_rule_input(chat_id=chat_id, user_id=user_id)
    except (RuntimeError, ValueError, ImportError, KeyError, TypeError, OSError) as exc:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：删除待处理规则输入失败（已忽略） - "
            f"聊天ID={chat_id}, user_id={user_id}, 原因={type(exc).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


async def render_pending_rule_panel(*, hotlist_ui_pages: Any, context: dict[str, Any], page: str) -> None:
    if not should_render_pending_rule_panel(context):
        return
    await hotlist_ui_pages.render_rules_panel_in_message(
        chat_id=context["chat_id"],
        user_id=context["user_id"],
        chat_type=context["chat_type"],
        list_key=context["list_key"],
        list_url=context["list_url"],
        message_id=context["message_id"],
        token=context["token"],
        back_token=None,
        page=page,
    )


async def render_pending_rule_panel_best_effort(
    *,
    hotlist_ui_pages: Any,
    context: dict[str, Any],
    page: str,
    warn: Callable[..., None],
) -> None:
    try:
        await render_pending_rule_panel(hotlist_ui_pages=hotlist_ui_pages, context=context, page=page)
    except Exception as exc:
        warn(
            "⚠️ 刷新热榜规则面板失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            site="tg_bot.app.dispatch_message._render_pending_rule_panel_best_effort.render_rules_panel",
            reason="pending_rule_panel_refresh_failed",
            exception_policy="best-effort",
            exc=exc,
        )


def is_pending_rule_cancel(answer: str) -> bool:
    return answer.lower() in ("取消", "cancel", "c", "x")


def is_pending_rule_clear(answer: str) -> bool:
    return answer.lower() in ("清空", "clear", "reset")


async def cancel_pending_rule_input(*, deps: PendingRuleFlowDeps, context: dict[str, Any]) -> bool:
    deps.delete_pending_rule_input_best_effort(chat_id=context["chat_id"], user_id=context["user_id"])
    await deps.tg_send_message(context["chat_id"], "已取消输入")
    await render_pending_rule_panel_best_effort(
        hotlist_ui_pages=deps.hotlist_ui_pages,
        context=context,
        page="main",
        warn=deps.warn,
    )
    return True


def load_pending_rule_subscription(*, owner_id: int, list_key: str, get_subscription: Callable[..., Any]) -> dict[str, Any] | None:
    sub = get_subscription(chat_id=owner_id, list_key=list_key)
    return sub if isinstance(sub, dict) else None


def load_pending_rule_rules(*, subscription: dict[str, Any], read_auto_rules: Callable[..., Any]) -> dict[str, Any]:
    filters = subscription.get("filters") or {}
    if not isinstance(filters, dict):
        filters = {}
    rules = filters.get("auto_rules") or {}
    return dict(rules) if isinstance(rules, dict) else {}


def append_pending_rule_list(rules: dict[str, Any], *, key: str, items: list[str]) -> None:
    cur = [str(x).strip() for x in (rules.get(key) or []) if str(x).strip()]
    seen = {x.lower() for x in cur}
    for item in items:
        value = str(item).strip()
        if (not value) or (value.lower() in seen):
            continue
        cur.append(value)
        seen.add(value.lower())
    if cur:
        rules[key] = cur
    else:
        rules.pop(key, None)


def parse_pending_rule_year_range(value: str) -> tuple[int | None, int | None] | None:
    raw = str(value or "").strip()
    if not raw or raw.lower() in ("不限", "all", "any", "*", "none", "no"):
        return None, None
    raw = raw.replace("—", "-").replace("–", "-").replace("~", "-")
    match = re.fullmatch(r"(?:>=|≥)\s*(\d{4})", raw)
    if match:
        return int(match.group(1)), None
    match = re.fullmatch(r"(?:<=|≤)\s*(\d{4})", raw)
    if match:
        return None, int(match.group(1))
    match = re.fullmatch(r"(\d{4})\s*-\s*(\d{4})", raw)
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.fullmatch(r"(\d{4})", raw)
    if match:
        year = int(match.group(1))
        return year, year
    return None


def apply_pending_rule_year_answer(*, rules: dict[str, Any], answer: str) -> tuple[bool, str]:
    year_range = parse_pending_rule_year_range(answer)
    if year_range is None:
        return False, pending_rule_year_invalid_message()
    year_min, year_max = year_range
    if year_min is None and year_max is None:
        rules.pop("year_min", None)
        rules.pop("year_max", None)
        return True, "year"
    if year_min is not None:
        rules["year_min"] = int(year_min)
    else:
        rules.pop("year_min", None)
    if year_max is not None:
        rules["year_max"] = int(year_max)
    else:
        rules.pop("year_max", None)
    return True, "year"


def apply_pending_rule_answer(*, rules: dict[str, Any], field: str, answer: str, normalize_keywords: Callable[..., list[str]]) -> tuple[bool, str, str | None]:
    if field == "year_range":
        ok, result = apply_pending_rule_year_answer(rules=rules, answer=answer)
        return ok, "year", None if ok else result
    if field in ("kw_white", "kw_black", "tag_white", "tag_black"):
        if is_pending_rule_clear(answer):
            rules.pop(field, None)
        else:
            append_pending_rule_list(rules, key=field, items=normalize_keywords(answer))
        return True, "kw" if field.startswith("kw_") else "tag", None
    return True, "main", None


async def complete_pending_rule_update(*, deps: PendingRuleFlowDeps, context: dict[str, Any], page: str) -> bool:
    deps.delete_pending_rule_input_best_effort(chat_id=context["chat_id"], user_id=context["user_id"])
    await deps.tg_send_message(context["chat_id"], "✅ 已更新规则")
    await render_pending_rule_panel_best_effort(
        hotlist_ui_pages=deps.hotlist_ui_pages,
        context=context,
        page=page,
        warn=deps.warn,
    )
    return True


async def handle_pending_rule_missing_subscription(*, deps: PendingRuleFlowDeps, chat_id: int, user_id: int) -> bool:
    deps.delete_pending_rule_input_best_effort(chat_id=chat_id, user_id=user_id)
    await deps.tg_send_message(chat_id, pending_rule_missing_subscription_message())
    return True


async def handle_pending_rule_failure(*, deps: PendingRuleFlowDeps, chat_id: int, user_id: int) -> bool:
    deps.delete_pending_rule_input_best_effort(chat_id=chat_id, user_id=user_id)
    await deps.tg_send_message(chat_id, "⚠️ 处理失败：请重试（或用 /hotlist_rule 命令设置）")
    return True


async def handle_pending_rule_input(*, text: str, chat_id: int, user_id: int, chat_type: str, deps: PendingRuleFlowDeps) -> bool:
    pending = deps.load_pending_rule_input(chat_id=chat_id, user_id=user_id)
    if not pending:
        return False
    # H3: 命令永远优先。存在 pending 时用户仍可能改主意去发 /命令，
    # 此处不消费、交回命令分发，避免把命令误当作规则关键词写入并静默吞掉。
    if str(text or "").strip().startswith("/"):
        return False
    if not is_hotlist_enabled():
        deps.delete_pending_rule_input_best_effort(chat_id=chat_id, user_id=user_id)
        await deps.tg_send_message(chat_id, HOTLIST_DISABLED_MESSAGE)
        return True

    modules = load_pending_rule_modules_or_none(modules_loader=deps.pending_rule_modules, warn=deps.warn)
    if modules is None:
        return await handle_pending_rule_failure(deps=deps, chat_id=chat_id, user_id=user_id)
    normalize_keywords, read_auto_rules, get_subscription, patch_subscription_filters, canonical_list_url = modules
    context = build_pending_rule_context(
        pending=pending,
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        text=text,
        hotlist_ui_pages=deps.hotlist_ui_pages,
        canonical_list_url=canonical_list_url,
    )
    if is_pending_rule_cancel(context["answer"]):
        return await cancel_pending_rule_input(deps=deps, context=context)
    subscription = load_pending_rule_subscription(
        owner_id=context["owner_id"],
        list_key=context["list_key"],
        get_subscription=get_subscription,
    )
    if subscription is None:
        return await handle_pending_rule_missing_subscription(deps=deps, chat_id=chat_id, user_id=user_id)
    rules = load_pending_rule_rules(subscription=subscription, read_auto_rules=read_auto_rules)
    ok, page, failure_message = apply_pending_rule_answer(
        rules=rules,
        field=context["field"],
        answer=context["answer"],
        normalize_keywords=normalize_keywords,
    )
    if not ok:
        await deps.tg_send_message(chat_id, str(failure_message or pending_rule_year_invalid_message()))
        return True
    try:
        patch_subscription_filters(
            chat_id=context["owner_id"],
            list_key=context["list_key"],
            patch={"auto_rules": rules},
            expected_version=int(subscription.get("rules_version") or 0),
            expected_generation=subscription.get("generation"),
        )
    except CONFIG_WRITE_ERRORS as exc:
        await deps.tg_send_message(chat_id, f"规则更新失败：{exc}")
        return True
    return await complete_pending_rule_update(deps=deps, context=context, page=page)
