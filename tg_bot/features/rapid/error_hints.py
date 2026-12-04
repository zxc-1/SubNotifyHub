"""Rapid 失败的用户说明和自助按钮，按来源配置、重试与人工核验分类。"""

from __future__ import annotations

from importlib import import_module
from typing import Any

from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS
from services.netdisk_rapid.sanitization import redact_sensitive_text

_PASSWORD = "password"
_EXPIRED = "expired"
_RATE = "rate"
_CONFIG = "config"
_TARGET_CONFIG = "target_config"
_UNSUPPORTED = "unsupported"
_HASH = "hash"
_EMPTY = "empty"
_SECRET = "secret"
_RETIRED = "retired"
_UPLOAD = "upload"
_UNCERTAIN = "uncertain"

_CODE_CATEGORY: dict[str, str] = {
    "QUARK_SHARE_PASSWORD_INVALID": _PASSWORD,
    "SOURCE_SHARE_PARSE_FAILED": _PASSWORD,
    "NATIVE_SHARE_PASSWORD_INVALID": _PASSWORD,
    "TASK_SECRET_REQUIRED": _SECRET,
    "TASK_SECRET_EXPIRED": _SECRET,
    "TASK_SECRET_NOT_FOUND": _SECRET,
    "TASK_SECRET_UNAVAILABLE": _SECRET,
    "TASK_SECRET_OWNER_MISMATCH": _SECRET,
    "TASK_SECRET_UNAVAILABLE_AFTER_RESTART": _SECRET,
    "QUARK_SHARE_EXPIRED": _EXPIRED,
    "SOURCE_LINK_NOT_FOUND": _EXPIRED,
    "SOURCE_LINK_AUTH_FAILED": _EXPIRED,
    "NATIVE_SELECTION_LOCATOR_NOT_FOUND": _EXPIRED,
    "NATIVE_SOURCE_NOT_FOUND": _EXPIRED,
    "QUARK_SHARE_RATE_LIMITED": _RATE,
    "QUARK_SHARE_NETWORK_FAILED": _RATE,
    "SOURCE_RANGE_UPSTREAM_FAILED": _RATE,
    "NATIVE_PROVIDER_RATE_LIMITED": _RATE,
    "NATIVE_PROVIDER_UNAVAILABLE": _RATE,
    "NATIVE_PROVIDER_UPSTREAM_FAILED": _RATE,
    "AUTH_PROVIDER_RATE_LIMITED": _RATE,
    "AUTH_PROVIDER_UNAVAILABLE": _RATE,
    "AUTH_PROVIDER_UPSTREAM_FAILED": _RATE,
    "NATIVE_ACCOUNT_UNAVAILABLE": _CONFIG,
    "NATIVE_AUTH_REQUIRED": _CONFIG,
    "NATIVE_DOWNLOAD_LOGIN_REQUIRED": _CONFIG,
    "AUTH_PROVIDER_UNAUTHORIZED": _CONFIG,
    "AUTH_CREDENTIAL_MISSING": _CONFIG,
    "CREDENTIAL_KEY_MISSING": _CONFIG,
    "CREDENTIAL_DECRYPT_FAILED": _CONFIG,
    "NATIVE_CREDENTIAL_REFRESH_CONFLICT": _CONFIG,
    "NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED": _CONFIG,
    "NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED": _CONFIG,
    "SOURCE_TRANSPORT_NOT_CONFIGURED": _CONFIG,
    "TARGET_AUTH_MISSING": _TARGET_CONFIG,
    "TARGET_TRANSPORT_NOT_CONFIGURED": _TARGET_CONFIG,
    "SOURCE_UNSUPPORTED_PROVIDER": _UNSUPPORTED,
    "SOURCE_TYPE_UNSUPPORTED": _UNSUPPORTED,
    "NATIVE_PROVIDER_NOT_IMPLEMENTED": _UNSUPPORTED,
    "SOURCE_HYBRID_SIZE_LIMIT": _HASH,
    "SOURCE_HASH_UNAVAILABLE": _HASH,
    "SOURCE_HASH_UNUSABLE_FOR_TARGET": _HASH,
    "QUARK_SHARE_NO_FILE": _EMPTY,
    "TARGET_TYPE_RETIRED": _RETIRED,
    "TARGET_UPLOAD_INTERRUPTED": _UPLOAD,
    "TARGET_UPLOAD_TIMEOUT": _UPLOAD,
    "NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED": _UNCERTAIN,
    "NATIVE_TEMP_RESOURCE_NOT_OWNED": _UNCERTAIN,
    "TARGET_UPLOAD_VERIFY_FAILED": _UNCERTAIN,
    "TARGET_UPLOAD_CHECKPOINT_INVALID": _UNCERTAIN,
    "TARGET_UPLOAD_VERIFY_UNAVAILABLE": _UNCERTAIN,
    "TARGET_UPLOAD_CANCEL_FAILED": _UNCERTAIN,
}

# 九来源显示名来自统一 registry，115 只作目标。
_SUPPORTED_DISKS = "、".join(spec.display_name for spec in SUPPORTED_SHARE_PROVIDERS)


def _category(code: str) -> str | None:
    if code.startswith("OPENLIST_"):
        return _RETIRED
    if code.endswith("_OUTCOME_UNKNOWN"):
        return _UNCERTAIN
    return _CODE_CATEGORY.get(code)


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
    """错误码 → 用户文案和键盘；不确定结果与退役任务不提供重试。"""
    code = str(error_code or "").strip() or "NETDISK_RAPID_TASK_FAILED"
    category = _category(code)
    if category == _PASSWORD:
        return (f"🔑 需要提取码或提取码有误。\n请核对提取码后重新发送分享链接，可在链接后附上「?pwd=提取码」。\n错误码：{code}", None)
    if category == _SECRET:
        return (f"🔑 任务保存的提取码已过期或不可用。\n请补充提取码并重新发送分享链接，可在链接后附上「?pwd=提取码」。\n错误码：{code}", None)
    if category == _EXPIRED:
        return (f"🔗 分享或所选文件已失效或不存在。\n请确认来源有效后重新发送分享链接，并重新选择文件。\n错误码：{code}", None)
    if category in {_RATE, _UPLOAD}:
        retry = _retry_button(task_id)
        keyboard = {"inline_keyboard": [retry]} if retry else None
        message = "来源限流或网络异常，请稍后重试。" if category == _RATE else "普通上传中断或超时，可重试当前任务以恢复上传。"
        return (f"⏳ {message}\n错误码：{code}", keyboard)
    if category in {_CONFIG, _TARGET_CONFIG}:
        message = (
            "请在管理台 Rapid 来源配置中检查账号凭据和临时目录，更新后再浏览分享。"
            if category == _CONFIG
            else "请在管理台 115 网盘配置中检查 Cookie，确认目标账号可以使用。"
        )
        if code == "NATIVE_ACCOUNT_UNAVAILABLE":
            message = "Rapid 来源账号不可用。请在管理台 Rapid 来源配置中配置该网盘的账号凭据，确认可用后重新发送分享链接。"
        return (f"🔧 {message}\n错误码：{code}", {"inline_keyboard": [_config_button()]})
    if category == _RETIRED:
        return (f"♻️ 历史执行入口已退役。\n请重新发送分享链接，从新入口选择文件或目录。\n错误码：{code}", None)
    if category == _UNCERTAIN:
        return (f"⚠️ 保存或交付结果尚不能确定。\n请保留任务记录，人工核验来源和 115 目标文件后再处理，避免重复提交。\n错误码：{code}", None)
    if category == _UNSUPPORTED:
        return (f"🚫 不支持的网盘来源。\n支持：{_SUPPORTED_DISKS}。\n错误码：{code}", None)
    if category == _HASH:
        return (
            f"🧬 旧任务的大小或哈希条件无法继续使用。\n"
            f"请重新发送分享链接；新入口会在必要时完整下载原文件计算哈希，秒传未命中后普通上传到 115。\n错误码：{code}",
            None,
        )
    if category == _EMPTY:
        return (f"📭 分享中没有可处理的文件。\n错误码：{code}", None)
    return (f"❌ 处理失败。\n错误码：{code}", None)


def terminal_failure_reason(error_code: str | None, error_message: str | None) -> str:
    """已分类错误给操作说明，其余保留脱敏后的原诊断。"""
    code = str(error_code or "").strip()
    if _category(code) is not None:
        hint, _keyboard = build_error_hint(code)
        return "\n".join(line for line in hint.splitlines() if not line.startswith("错误码："))
    return redact_sensitive_text(str(error_message or "请在 /rapid → 失败任务 中查看详情").strip())
