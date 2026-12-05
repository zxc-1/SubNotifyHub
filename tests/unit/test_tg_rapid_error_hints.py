from __future__ import annotations

import pytest

from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS
from tg_bot.features.rapid.error_hints import build_error_hint, terminal_failure_reason


def _buttons(keyboard: dict | None) -> list[str]:
    if not keyboard:
        return []
    return [btn["callback_data"] for row in keyboard["inline_keyboard"] for btn in row]


@pytest.mark.parametrize("code", ["QUARK_SHARE_PASSWORD_INVALID", "SOURCE_SHARE_PARSE_FAILED"])
def test_password_and_parse_errors_prompt_reply_without_retry(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="task-1")
    assert "提取码" in text or "密码" in text
    assert not any("retry" in cb for cb in _buttons(keyboard))


@pytest.mark.parametrize("code", ["QUARK_SHARE_RATE_LIMITED", "QUARK_SHARE_NETWORK_FAILED", "NATIVE_PROVIDER_UNAVAILABLE"])
def test_only_rate_limited_and_network_errors_offer_retry_button(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="task-1")
    assert any("retry:task-1" in cb for cb in _buttons(keyboard))
    assert not any("config" in cb for cb in _buttons(keyboard))


@pytest.mark.parametrize(
    "code",
    [
        "NATIVE_ACCOUNT_UNAVAILABLE",
        "NATIVE_AUTH_REQUIRED",
        "AUTH_PROVIDER_UNAUTHORIZED",
        "CREDENTIAL_KEY_MISSING",
        "CREDENTIAL_DECRYPT_FAILED",
        "NATIVE_CREDENTIAL_REFRESH_CONFLICT",
        "NATIVE_TEMP_RESOURCE_CONFIG_REQUIRED",
    ],
)
def test_source_configuration_errors_point_to_python_source_config(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="task-1")
    assert "来源配置" in text
    assert "Rapid" in text
    assert "PowerList" not in text
    assert "挂载" not in text
    assert any("config" in cb for cb in _buttons(keyboard))
    assert not any("retry" in cb for cb in _buttons(keyboard))


def test_missing_source_account_does_not_blame_temporary_directory() -> None:
    text, keyboard = build_error_hint("NATIVE_ACCOUNT_UNAVAILABLE")
    assert "来源配置" in text
    assert "账号凭据" in text
    assert "临时目录" not in text
    assert any("config" in cb for cb in _buttons(keyboard))


@pytest.mark.parametrize("code", ["TARGET_AUTH_MISSING", "TARGET_TRANSPORT_NOT_CONFIGURED"])
def test_target_configuration_errors_point_to_115_cookie(code: str) -> None:
    text, keyboard = build_error_hint(code)
    assert "115" in text
    assert "Cookie" in text
    assert any("config" in cb for cb in _buttons(keyboard))
    assert "PowerList" not in text
    assert "挂载" not in text


@pytest.mark.parametrize(
    "code",
    [
        "OPENLIST_RETIRED",
        "OPENLIST_FROZEN",
        "TARGET_TYPE_RETIRED",
        "OPENLIST_PROVIDER_NOT_CONFIGURED",
        "OPENLIST_MOVE_TARGET_NOT_CONFIGURED",
        "OPENLIST_AUTH_FAILED",
        "OPENLIST_API_FAILED",
    ],
)
def test_retired_execution_errors_require_new_share_without_replay(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="history-task")
    assert "退役" in text
    assert "重新发送分享链接" in text
    assert "PowerList" not in text
    assert "挂载" not in text
    assert not any("retry" in cb or "confirm" in cb for cb in _buttons(keyboard))


def test_expired_share_has_no_retry() -> None:
    text, keyboard = build_error_hint("QUARK_SHARE_EXPIRED")
    assert not any("retry" in cb for cb in _buttons(keyboard))
    assert "失效" in text or "过期" in text


def test_unsupported_provider_lists_supported_disks() -> None:
    text, _keyboard = build_error_hint("SOURCE_UNSUPPORTED_PROVIDER")
    for spec in SUPPORTED_SHARE_PROVIDERS:
        assert spec.display_name in text


def test_unsupported_provider_does_not_advertise_115_as_source() -> None:
    # 115 已不是秒传来源（只作目标），把它列进「支持」清单会让贴 115 链接的用户
    # 看到「不支持…支持：115、夸克…」的自相矛盾提示。
    text, _keyboard = build_error_hint("SOURCE_UNSUPPORTED_PROVIDER")
    assert "115" not in text


def test_unknown_error_falls_back_without_retry() -> None:
    text, keyboard = build_error_hint("SOME_UNMAPPED_CODE", task_id="task-x")
    assert "SOME_UNMAPPED_CODE" in text
    assert not any("retry" in cb for cb in _buttons(keyboard))


@pytest.mark.parametrize("code", ["SOURCE_HYBRID_SIZE_LIMIT", "SOURCE_HASH_UNAVAILABLE", "SOURCE_HASH_UNUSABLE_FOR_TARGET"])
def test_legacy_hash_and_size_errors_explain_native_original_content_transfer(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="old-task")
    assert "重新发送分享链接" in text
    assert "完整下载" in text
    assert "普通上传" in text
    assert "PowerList" not in text
    assert "跳过全文" not in text
    assert not _buttons(keyboard)


@pytest.mark.parametrize("code", ["NATIVE_PROVIDER_RATE_LIMITED", "AUTH_PROVIDER_RATE_LIMITED", "TARGET_UPLOAD_INTERRUPTED", "TARGET_UPLOAD_TIMEOUT"])
def test_native_rate_and_interrupted_upload_offer_retry(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="native-task")
    assert "重试" in text
    assert _buttons(keyboard) == ["rapid:retry:native-task"]
    assert "PowerList" not in text


@pytest.mark.parametrize("code", ["NATIVE_SELECTION_LOCATOR_NOT_FOUND", "NATIVE_SOURCE_NOT_FOUND", "SOURCE_LINK_NOT_FOUND"])
def test_missing_native_source_requires_new_share(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="missing")
    assert "重新发送分享链接" in text
    assert not _buttons(keyboard)


@pytest.mark.parametrize(
    "code", ["NATIVE_SHARE_PASSWORD_INVALID", "TASK_SECRET_REQUIRED", "TASK_SECRET_EXPIRED", "TASK_SECRET_NOT_FOUND", "TASK_SECRET_UNAVAILABLE_AFTER_RESTART"]
)
def test_password_and_task_secret_errors_do_not_claim_encryption_key_loss(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="secret-task")
    assert "提取码" in text
    assert "重新发送分享链接" in text
    assert "密钥丢失" not in text
    assert not _buttons(keyboard)


@pytest.mark.parametrize(
    "code",
    [
        "TARGET_UPLOAD_OUTCOME_UNKNOWN",
        "TARGET_WRITE_OUTCOME_UNKNOWN",
        "NATIVE_SAVE_OUTCOME_UNKNOWN",
        "NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED",
        "HEALTH_REFRESH_OUTCOME_UNKNOWN",
        "QUARK_SAVE_OUTCOME_UNKNOWN",
        "TARGET_UPLOAD_VERIFY_FAILED",
        "NATIVE_TEMP_RESOURCE_NOT_OWNED",
    ],
)
def test_unknown_mutation_outcome_preserves_record_for_manual_verification(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="uncertain-task")
    assert "保留" in text
    assert "记录" in text
    assert "人工核验" in text
    assert not any("retry" in cb or "confirm" in cb for cb in _buttons(keyboard))


def test_unclassified_terminal_reason_keeps_original_redacted_diagnostic() -> None:
    text = terminal_failure_reason("UNCLASSIFIED", "OpenList rejected metadata token=secret https://upstream.invalid/a")
    assert "OpenList rejected metadata" in text
    assert "PowerList" not in text
    assert "secret" not in text
    assert "upstream.invalid" not in text


def test_known_native_terminal_reason_uses_source_configuration_guidance() -> None:
    text = terminal_failure_reason("NATIVE_AUTH_REQUIRED", "provider unauthorized token=secret")
    assert "来源配置" in text
    assert "secret" not in text
    assert "NATIVE_AUTH_REQUIRED" not in text


@pytest.mark.parametrize(
    "code",
    [
        "QUARK_SHARE_PASSWORD_INVALID",
        "SOURCE_SHARE_PARSE_FAILED",
        "TASK_SECRET_REQUIRED",
        "NATIVE_SHARE_PASSWORD_INVALID",
        "TASK_SECRET_UNAVAILABLE",
        "TASK_SECRET_OWNER_MISMATCH",
    ],
)
def test_password_hints_use_matching_inline_share_password_syntax(code: str) -> None:
    text, _keyboard = build_error_hint(code)
    assert "?pwd=" in text
    assert "密码:xxxx" not in text


@pytest.mark.parametrize("code", ["TARGET_UPLOAD_VERIFY_UNAVAILABLE", "TARGET_UPLOAD_CANCEL_FAILED"])
def test_unverified_delivery_or_cancel_preserves_record_for_manual_check(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="uncertain")
    assert "人工核验" in text
    assert "保留任务记录" in text
    assert not _buttons(keyboard)
