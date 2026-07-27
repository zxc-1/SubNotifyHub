from __future__ import annotations

import pytest

from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS
from tg_bot.features.rapid.error_hints import build_error_hint


def _buttons(keyboard: dict | None) -> list[str]:
    if not keyboard:
        return []
    return [btn["callback_data"] for row in keyboard["inline_keyboard"] for btn in row]


@pytest.mark.parametrize("code", ["QUARK_SHARE_PASSWORD_INVALID", "SOURCE_SHARE_PARSE_FAILED"])
def test_password_and_parse_errors_prompt_reply_without_retry(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="task-1")
    assert "提取码" in text or "密码" in text
    assert not any("retry" in cb for cb in _buttons(keyboard))


@pytest.mark.parametrize("code", ["QUARK_SHARE_RATE_LIMITED", "QUARK_SHARE_NETWORK_FAILED", "OPENLIST_API_FAILED"])
def test_only_rate_limited_and_network_errors_offer_retry_button(code: str) -> None:
    text, keyboard = build_error_hint(code, task_id="task-1")
    assert any("retry:task-1" in cb for cb in _buttons(keyboard))
    assert not any("config" in cb for cb in _buttons(keyboard))


def test_config_missing_offers_config_check_button() -> None:
    text, keyboard = build_error_hint("OPENLIST_PROVIDER_NOT_CONFIGURED", task_id="task-1")
    assert "PowerList（OpenList v4 兼容）" in text
    assert any("config" in cb for cb in _buttons(keyboard))
    assert not any("retry" in cb for cb in _buttons(keyboard))


def test_openlist_115_target_missing_offers_config_check_button() -> None:
    text, keyboard = build_error_hint("OPENLIST_MOVE_TARGET_NOT_CONFIGURED")
    assert "OpenList" in text
    assert any("config" in cb for cb in _buttons(keyboard))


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


def test_legacy_oversize_points_to_powerlist_transfer_without_upload_fallback() -> None:
    text, _keyboard = build_error_hint("SOURCE_HYBRID_SIZE_LIMIT")
    assert "PowerList 传输" in text
    assert "上传兜底" not in text


def test_missing_hash_points_to_powerlist_transfer_without_sdk_upload() -> None:
    text, _keyboard = build_error_hint("SOURCE_HASH_UNAVAILABLE")
    assert "PowerList 传输" in text
    assert "真实上传" not in text
