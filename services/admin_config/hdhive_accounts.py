from __future__ import annotations

import json
from typing import Any

from core.cache.persist_cache import kv_cache_get_json, kv_cache_get_json_async
from core.logging import get_trace_id
from core.logging.admin_ops import logger


def parse_hdhive_accounts_raw(raw: str) -> list[dict[str, Any]]:
    raw0 = str(raw or "").strip()
    if not raw0:
        return []

    try:
        data = json.loads(raw0)
    except json.JSONDecodeError as exc:
        logger.warn_once(
            "⚠️ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 不是合法 JSON，将按未配置处理（仅支持多账号；这会导致签到无法运行）。建议：检查是否是 JSON 数组格式。",
            key="admin:hdhive_accounts_parse_error",
            配置项="HDHIVE_ACCOUNTS",
            样例=(raw0[:120] + ("…" if len(raw0) > 120 else "")),
            错误类型=type(exc).__name__,
            trace_id=get_trace_id(),
            exc_info=True,
        )
        return []

    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        bad = [item for item in data if not isinstance(item, dict)]
        if bad:
            logger.warn_once(
                "⚠️ HDHive 多账号解析：账号列表中存在非对象条目，已跳过（不影响其他账号）。建议：确保每个条目都是 {username,password,remark}。",
                key="admin:hdhive_accounts_list_item_not_object",
                配置项="HDHIVE_ACCOUNTS",
                实际条目数=len(data),
                非对象条目数=len(bad),
                trace_id=get_trace_id(),
            )
        return [item for item in data if isinstance(item, dict)]

    logger.warn_once(
        "⚠️ HDHive 多账号解析失败：HDHIVE_ACCOUNTS 的 JSON 结构不是对象/数组，将按未配置处理。建议：使用 JSON 数组，例如 [{'username': 'a', 'password': 'b'}]。",
        key="admin:hdhive_accounts_bad_shape",
        配置项="HDHIVE_ACCOUNTS",
        实际类型=type(data).__name__,
        trace_id=get_trace_id(),
    )
    return []


def hdhive_accounts_for_ui(settings: Any) -> list[dict[str, Any]]:
    raw = str(getattr(settings, "HDHIVE_ACCOUNTS", "") or "")
    items = parse_hdhive_accounts_raw(raw)
    out: list[dict[str, Any]] = []
    for item in items:
        username = str(item.get("username") or item.get("user") or "").strip()
        if not username:
            logger.warn_once(
                "⚠️ HDHive 多账号解析：发现缺少用户名的账号条目，已跳过。建议：每个条目必须包含 username 字段。",
                key="admin:hdhive_accounts_missing_username_ui",
                配置项="HDHIVE_ACCOUNTS",
                trace_id=get_trace_id(),
            )
            continue

        remark = str(item.get("remark") or item.get("note") or "").strip()
        password = str(item.get("password") or item.get("pass") or "").strip()
        ui_item: dict[str, Any] = {
            "username": username,
            "remark": remark,
            "has_password": bool(password),
        }
        last_checkin = kv_cache_get_json(f"hdhive:checkin:last:{username}")
        if isinstance(last_checkin, dict) and last_checkin:
            ui_item["last_checkin"] = last_checkin
        out.append(ui_item)
    return out


def hdhive_accounts_for_export(settings: Any) -> list[dict[str, Any]]:
    """构建脱敏导出中的账号摘要。

    保留用户名和备注以便核对，但不输出密码或签到缓存等运行时状态。
    """
    raw = str(getattr(settings, "HDHIVE_ACCOUNTS", "") or "")
    out: list[dict[str, Any]] = []
    for item in parse_hdhive_accounts_raw(raw):
        username = str(item.get("username") or item.get("user") or "").strip()
        if not username:
            continue
        password = str(item.get("password") or item.get("pass") or "").strip()
        out.append(
            {
                "username": username,
                "remark": str(item.get("remark") or item.get("note") or "").strip(),
                "has_password": bool(password),
            }
        )
    return out


async def hdhive_accounts_for_ui_async(settings: Any) -> list[dict[str, Any]]:
    raw = str(getattr(settings, "HDHIVE_ACCOUNTS", "") or "")
    items = parse_hdhive_accounts_raw(raw)
    out: list[dict[str, Any]] = []
    for item in items:
        username = str(item.get("username") or item.get("user") or "").strip()
        if not username:
            logger.warn_once(
                "⚠️ HDHive 多账号解析：发现缺少用户名的账号条目，已跳过。建议：每个条目必须包含 username 字段。",
                key="admin:hdhive_accounts_missing_username_ui",
                配置项="HDHIVE_ACCOUNTS",
                trace_id=get_trace_id(),
            )
            continue

        remark = str(item.get("remark") or item.get("note") or "").strip()
        password = str(item.get("password") or item.get("pass") or "").strip()
        ui_item: dict[str, Any] = {
            "username": username,
            "remark": remark,
            "has_password": bool(password),
        }
        last_checkin = await kv_cache_get_json_async(f"hdhive:checkin:last:{username}")
        if isinstance(last_checkin, dict) and last_checkin:
            ui_item["last_checkin"] = last_checkin
        out.append(ui_item)
    return out


def _build_old_accounts_map(old_raw: str) -> dict[str, dict[str, str]]:
    old_map: dict[str, dict[str, str]] = {}
    for item in parse_hdhive_accounts_raw(old_raw):
        username = str(item.get("username") or item.get("user") or "").strip()
        if not username:
            continue
        old_map[username] = {
            "password": str(item.get("password") or item.get("pass") or "").strip(),
            "remark": str(item.get("remark") or item.get("note") or "").strip(),
        }
    return old_map


def _coerce_incoming_hdhive_items(*, incoming: Any, old_raw: str, user: str) -> list[Any]:
    del old_raw
    if isinstance(incoming, dict):
        return [incoming]
    if isinstance(incoming, list):
        return incoming
    if incoming is None:
        return []

    logger.warn(
        "⚠️ 保存 HDHive 多账号失败：提交的数据结构不正确，将忽略本次多账号更新。建议：刷新页面后重试。",
        用户=user or None,
        实际类型=type(incoming).__name__,
        trace_id=get_trace_id(),
    )
    raise ValueError(f"hdhive.hdhive_accounts invalid payload type: {type(incoming).__name__}")


def _resolve_hdhive_password(*, username: str, item: dict[str, Any], old_map: dict[str, dict[str, str]]) -> str:
    new_password = str(item.get("password") or "").strip()
    if new_password:
        return new_password
    return str((old_map.get(username) or {}).get("password") or "").strip()


def _merge_hdhive_account_items(
    *,
    incoming_items: list[Any],
    old_map: dict[str, dict[str, str]],
    user: str,
) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in incoming_items:
        if not isinstance(item, dict):
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现非对象条目，已跳过。建议：检查导入/编辑数据格式。",
                key="admin:hdhive_accounts_item_not_dict",
                trace_id=get_trace_id(),
                实际类型=type(item).__name__,
            )
            continue

        username = str(item.get("username") or "").strip()
        if not username:
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现缺少用户名的条目，已跳过。建议：每个账号必须填写用户名。",
                key="admin:hdhive_accounts_missing_username",
                trace_id=get_trace_id(),
            )
            continue
        if username in seen:
            logger.warn_once(
                "⚠️ 保存 HDHive 多账号：发现重复用户名条目，将保留第一条并忽略后续重复。建议：检查是否重复导入/粘贴；如确实需要多账号请确保用户名唯一。",
                key="admin:hdhive_accounts_duplicate_username",
                用户名=username,
                trace_id=get_trace_id(),
            )
            continue
        seen.add(username)

        password = _resolve_hdhive_password(username=username, item=item, old_map=old_map)
        if not password:
            logger.warn(
                "⚠️ 保存 HDHive 多账号：账号缺少密码，已跳过该账号（避免运行时签到失败）。建议：编辑账号补充密码后再保存。",
                用户=user or None,
                用户名=username,
                trace_id=get_trace_id(),
            )
            continue

        out.append(
            {
                "username": username,
                "password": password,
                "remark": str(item.get("remark") or "").strip(),
            }
        )
    return out


def merge_hdhive_accounts(*, old_raw: str, incoming: Any, user: str = "") -> str | None:
    old_map = _build_old_accounts_map(old_raw)
    incoming_items = _coerce_incoming_hdhive_items(incoming=incoming, old_raw=old_raw, user=user)
    if len(incoming_items) == 0:
        return "[]"

    out = _merge_hdhive_account_items(incoming_items=incoming_items, old_map=old_map, user=user)
    if not out:
        logger.fail(
            "❌ 保存 HDHive 多账号失败：提交的账号列表全部无效（可能缺少用户名/密码），已保持原多账号配置不变。建议：检查每个账号是否都有用户名+密码后再保存。",
            用户=user or None,
            trace_id=get_trace_id(),
        )
        raise ValueError("hdhive.hdhive_accounts invalid: all submitted accounts are missing username or password")

    return json.dumps(out, ensure_ascii=False)


__all__ = [
    "hdhive_accounts_for_export",
    "hdhive_accounts_for_ui",
    "hdhive_accounts_for_ui_async",
    "merge_hdhive_accounts",
    "parse_hdhive_accounts_raw",
]
