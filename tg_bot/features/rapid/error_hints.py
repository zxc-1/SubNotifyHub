"""秒传失败错误码 → (用户文案, 自助按钮) 映射。

按可操作性把 40+ 错误码归为几类，给不同文案与按钮：
- 密码类：提示补/改提取码，靠用户重发（不给按钮）。
- 失效类：告知失效，无法重试。
- 限流/网络类：可稍后重试（给 🔁 重试）。
- 配置缺失类：给 🔧 去配置检查。
- 来源不支持：列支持的盘。
- 大小/哈希类：说明新任务会改用 PowerList 传输。
未覆盖错误码 fallback 只显示错误码，不在无法确定可重试性时提供按钮。
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS

# 类别常量
_PASSWORD = "password"
_EXPIRED = "expired"
_RATE = "rate"
_CONFIG = "config"
_UNSUPPORTED = "unsupported"
_OVERSIZE = "oversize"
_HASH = "hash"
_EMPTY = "empty"
_RESTART = "restart"

_CODE_CATEGORY: dict[str, str] = {
    "QUARK_SHARE_PASSWORD_INVALID": _PASSWORD,
    "SOURCE_SHARE_PARSE_FAILED": _PASSWORD,
    "QUARK_SHARE_EXPIRED": _EXPIRED,
    "SOURCE_LINK_NOT_FOUND": _EXPIRED,
    "OPENLIST_NOT_FOUND": _EXPIRED,
    "SOURCE_LINK_AUTH_FAILED": _EXPIRED,
    "QUARK_SHARE_RATE_LIMITED": _RATE,
    "QUARK_SHARE_NETWORK_FAILED": _RATE,
    "OPENLIST_API_FAILED": _RATE,
    "SOURCE_RANGE_UPSTREAM_FAILED": _RATE,
    "OPENLIST_PROVIDER_NOT_CONFIGURED": _CONFIG,
    "OPENLIST_QUARK_CREDENTIAL_INVALID": _CONFIG,
    "OPENLIST_QUARK_STORAGE_NOT_CONFIGURED": _CONFIG,
    "SOURCE_TRANSPORT_NOT_CONFIGURED": _CONFIG,
    "TARGET_TRANSPORT_NOT_CONFIGURED": _CONFIG,
    "OPENLIST_AUTH_FAILED": _CONFIG,
    "OPENLIST_TRANSFER_AUTH_FAILED": _CONFIG,
    "OPENLIST_TRANSFER_TARGET_NOT_CONFIGURED": _CONFIG,
    "OPENLIST_TRANSFER_TARGET_AMBIGUOUS": _CONFIG,
    "OPENLIST_MOVE_TARGET_NOT_CONFIGURED": _CONFIG,
    "OPENLIST_MOVE_TARGET_AMBIGUOUS": _CONFIG,
    "SOURCE_UNSUPPORTED_PROVIDER": _UNSUPPORTED,
    "SOURCE_TYPE_UNSUPPORTED": _UNSUPPORTED,
    "SOURCE_HYBRID_SIZE_LIMIT": _OVERSIZE,
    "SOURCE_HASH_UNAVAILABLE": _HASH,
    "SOURCE_HASH_UNUSABLE_FOR_TARGET": _HASH,
    "QUARK_SHARE_NO_FILE": _EMPTY,
    "OPENLIST_SHARE_NO_FILE": _EMPTY,
    "TASK_SECRET_UNAVAILABLE_AFTER_RESTART": _RESTART,
}

# registry 是支持来源的唯一权威；115 只作目标。
_SUPPORTED_DISKS = "、".join(spec.display_name for spec in SUPPORTED_SHARE_PROVIDERS)


def _rapid_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)


def _retry_button(task_id: str | None) -> list[dict[str, str]]:
    tid = str(task_id or "").strip()
    if not tid:
        return []
    return [{"text": "🔁 重试", "callback_data": f"{_rapid_prefix()}retry:{tid}"}]


def _config_button() -> list[dict[str, str]]:
    return [{"text": "🔧 去配置检查", "callback_data": f"{_rapid_prefix()}config"}]


def build_error_hint(error_code: str | None, *, task_id: str | None = None) -> tuple[str, dict[str, Any] | None]:
    """错误码 → (文案, 键盘)。键盘为 None 表示无自助按钮。"""
    code = str(error_code or "").strip() or "NETDISK_RAPID_TASK_FAILED"
    category = _CODE_CATEGORY.get(code)
    if category == _PASSWORD:
        return (f"🔑 需要提取码或提取码有误。\n请回复「密码:xxxx」后重发分享链接。\n错误码：{code}", None)
    if category == _EXPIRED:
        return (f"🔗 分享已失效或不存在，无法处理。\n请确认链接有效后重发。\n错误码：{code}", None)
    if category == _RATE:
        retry = _retry_button(task_id)
        keyboard = {"inline_keyboard": [retry]} if retry else None
        return (f"⏳ 来源限流或网络异常，请稍后重试。\n错误码：{code}", keyboard)
    if category == _CONFIG:
        return (
            f"🔧 PowerList（OpenList v4 兼容）入库服务未正确配置，请检查 Rapid 和 115 目标挂载。\n错误码：{code}",
            {"inline_keyboard": [_config_button()]},
        )
    if category == _UNSUPPORTED:
        return (f"🚫 不支持的网盘来源。\n支持：{_SUPPORTED_DISKS}。\n错误码：{code}", None)
    if category == _OVERSIZE:
        return (f"📦 旧任务受混合哈希大小限制。\n新任务会跳过全文哈希并改用 PowerList 传输。\n错误码：{code}", None)
    if category == _HASH:
        return (f"🧬 来源没有可用的秒传哈希。\n新任务会直接改用 PowerList 传输；若仍失败，请检查 115 目标挂载。\n错误码：{code}", None)
    if category == _EMPTY:
        return (f"📭 分享中没有可处理的文件。\n错误码：{code}", None)
    if category == _RESTART:
        return (f"♻️ 服务重启导致密钥丢失，请重发分享链接。\n错误码：{code}", None)
    return (f"❌ 处理失败。\n错误码：{code}", None)


def terminal_failure_reason(error_code: str | None, error_message: str | None) -> str:
    """将内部 OpenList 失败转换为 PowerList 用户文案，未分类错误保留原始诊断。"""
    code = str(error_code or "").strip()
    default = "请在 /rapid → 失败任务 中查看详情"
    raw_reason = str(error_message or default).strip()
    if code.startswith("OPENLIST_"):
        hint, _keyboard = build_error_hint(code)
        fallback_hint = f"❌ 处理失败。\n错误码：{code}"
        if hint != fallback_hint:
            raw_reason = "\n".join(line for line in hint.splitlines() if not line.startswith("错误码："))
    return raw_reason.replace("PowerList（OpenList v4 兼容）", "PowerList").replace("OpenList", "PowerList").replace("PowerList入库", "PowerList 入库").strip()
