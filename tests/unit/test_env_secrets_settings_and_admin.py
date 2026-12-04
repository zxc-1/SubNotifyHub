"""`.env` 加密之后：Settings 读到明文、配置页保存/导入/导出、/debug/config 遮挡。

conftest 已把 ENV_PATH 指到每个测试自己的 tmp_path/.env。
"""

from __future__ import annotations

import json

import pytest

from core.env_secrets import SEALED_ENV_KEYS, default_key_path
from core.runtime_env import get_env_path
from core.storage import load_env_file, update_env_file
from services.admin_config.field_registry import build_env_key_mapping
from services.admin_config.hdhive_accounts import merge_hdhive_accounts
from services.admin_config.usecases import AdminConfigUsecase
from settings.runtime import get_settings, reload_settings

ACCOUNTS = json.dumps([{"username": "alice", "password": "hd-secret-1", "remark": "主号"}], ensure_ascii=False)


def _raw_text() -> str:
    return get_env_path().read_text(encoding="utf-8")


def _usecase(**overrides) -> AdminConfigUsecase:
    params = dict(
        settings_provider=get_settings,
        env_loader=lambda: load_env_file(get_env_path()),
        env_updater=lambda changes, verify: update_env_file(changes, verify=verify),
        config_key_mapping=build_env_key_mapping(),
        hdhive_merger=merge_hdhive_accounts,
        env_path=get_env_path(),
    )
    params.update(overrides)
    return AdminConfigUsecase(**params)


@pytest.mark.parametrize("env_key", SEALED_ENV_KEYS)
def test_settings_read_plaintext_from_encrypted_env(env_key: str) -> None:
    update_env_file({env_key: "secret-value-1"}, verify=True)
    reload_settings()

    assert "secret-value-1" not in _raw_text()
    assert getattr(get_settings(), env_key) == "secret-value-1"


def test_unreadable_values_fall_back_to_not_configured() -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS, "CRAWLER_DELIVER_CD2_PASSWORD": "cd2-secret"}, verify=True)
    default_key_path().unlink()
    reload_settings()

    s = get_settings()
    assert s.HDHIVE_ACCOUNTS is None
    assert s.CRAWLER_DELIVER_CD2_PASSWORD == ""


def test_assigning_plaintext_to_a_loaded_settings_object_still_works() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-old"}, verify=True)
    reload_settings()
    s = get_settings()

    s.MEDIAHELP_LOGIN_PASSWORD = "mh-assigned"
    assert s.MEDIAHELP_LOGIN_PASSWORD == "mh-assigned"


@pytest.mark.asyncio
async def test_blank_password_on_save_keeps_the_stored_password() -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS}, verify=True)
    reload_settings()

    result = await _usecase().save_unified_config(
        {"hdhive": {"hdhive_accounts": [{"username": "alice", "remark": "改了备注", "has_password": True}]}},
        app=None,
        user="admin",
    )

    assert result["ok"] is True, result
    assert "hd-secret-1" not in _raw_text()
    accounts = json.loads(get_settings().HDHIVE_ACCOUNTS)
    assert accounts == [{"username": "alice", "password": "hd-secret-1", "remark": "改了备注"}]


@pytest.mark.asyncio
async def test_saving_the_same_password_again_is_not_a_change() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-same"}, verify=True)
    reload_settings()
    before = _raw_text()

    result = await _usecase().save_unified_config({"forward": {"mediahelp_password": "mh-same"}}, app=None, user="admin")

    assert result["ok"] is True, result
    assert result["flash"]["title"] == "无变更"
    assert _raw_text() == before


@pytest.mark.asyncio
async def test_failed_apply_rolls_back_to_a_still_encrypted_old_password() -> None:
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-old"}, verify=True)
    reload_settings()

    def _boom() -> None:
        raise RuntimeError("reload failed")

    result = await _usecase(strict_reload_settings_fn=_boom).save_unified_config({"forward": {"mediahelp_password": "mh-new"}}, app=None, user="admin")

    assert result["ok"] is False
    raw = load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"]
    assert raw.startswith("enc:v1:")
    reload_settings()
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == "mh-old"


@pytest.mark.asyncio
async def test_failed_apply_writes_an_unreadable_old_value_back_unchanged() -> None:
    # 密钥丢了、旧密文解不开时改了新值又热应用失败：回滚要原样写回旧密文，之后从备份恢复密钥还能解开
    update_env_file({"MEDIAHELP_LOGIN_PASSWORD": "mh-old"}, verify=True)
    old_token = load_env_file(get_env_path())["MEDIAHELP_LOGIN_PASSWORD"]
    default_key_path().unlink()
    reload_settings()

    def _boom() -> None:
        raise RuntimeError("reload failed")

    result = await _usecase(strict_reload_settings_fn=_boom).save_unified_config({"forward": {"mediahelp_password": "mh-new"}}, app=None, user="admin")

    assert result["ok"] is False
    assert load_env_file(get_env_path()).get("MEDIAHELP_LOGIN_PASSWORD") == old_token


@pytest.mark.asyncio
async def test_import_writes_account_passwords_encrypted() -> None:
    payload = {
        "meta": {"kind": "config-export", "schema_version": 2},
        "config": {
            "hdhive": {"hdhive_accounts": [{"username": "alice", "password": "hd-secret-1", "remark": "主号"}]},
            "forward": {"mediahelp_password": "mh-imported"},
        },
    }

    result = await _usecase().import_config(payload, app=None, user="admin")

    assert result["ok"] is True, result
    text = _raw_text()
    assert "hd-secret-1" not in text and "mh-imported" not in text
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == "mh-imported"


@pytest.mark.asyncio
async def test_export_with_secrets_returns_plaintext_passwords() -> None:
    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS, "MEDIAHELP_LOGIN_PASSWORD": "mh-secret"}, verify=True)
    reload_settings()

    exported = await _usecase().export_config(include_secrets=True)

    assert exported["config"]["hdhive"]["hdhive_accounts"] == [{"username": "alice", "password": "hd-secret-1", "remark": "主号"}]
    assert exported["config"]["forward"]["mediahelp_password"] == "mh-secret"


@pytest.mark.asyncio
async def test_debug_config_masks_account_passwords(monkeypatch) -> None:
    from api import debug as debug_api

    update_env_file({"HDHIVE_ACCOUNTS": ACCOUNTS, "DEBUG_ENABLE_DEBUG_API": "1"}, verify=True)
    reload_settings()
    monkeypatch.setattr(debug_api, "get_settings", get_settings)

    response = await debug_api.debug_config()

    body = response.body.decode("utf-8")
    assert response.status_code == 200
    assert "hd-secret-1" not in body
    assert debug_api._is_sensitive_key("HDHIVE_ACCOUNTS")


@pytest.mark.asyncio
async def test_debug_config_masks_secrets_whole_without_length_or_edge_characters(monkeypatch) -> None:
    from api import debug as debug_api

    update_env_file(
        {"MEDIAHELP_LOGIN_PASSWORD": "mh-secret-value", "TG_BOT_TOKEN": "123456789:AAEexampleTokenTail", "DEBUG_ENABLE_DEBUG_API": "1"},
        verify=True,
    )
    reload_settings()
    monkeypatch.setattr(debug_api, "get_settings", get_settings)

    response = await debug_api.debug_config()

    body = response.body.decode("utf-8")
    settings = json.loads(body)["data"]["settings"]
    # 和配置页的账号密码一样整串遮挡：不透露长度和首尾字符
    assert settings["MEDIAHELP_LOGIN_PASSWORD"] == "****"
    assert settings["TG_BOT_TOKEN"] == "****"
    assert settings["DEBUG_ENABLE_DEBUG_API"] is True
    assert "<redacted" not in body
    for leaked in ("mh-secret-value", "mh", "ue", "12", "il"):
        assert f"…{leaked}" not in body and f":{leaked}…" not in body


@pytest.mark.parametrize(
    "key,value,masked",
    [
        ("MEDIAHELP_LOGIN_PASSWORD", "short", "****"),
        ("MEDIAHELP_LOGIN_PASSWORD", "a-much-longer-secret-value", "****"),
        ("MEDIAHELP_LOGIN_PASSWORD", "", ""),
        ("MEDIAHELP_LOGIN_PASSWORD", "   ", ""),
        ("MEDIAHELP_LOGIN_PASSWORD", None, None),
        ("HDHIVE_ACCOUNTS", [{"username": "alice", "password": "hd-secret-1"}], "****"),
        ("HDHIVE_ACCOUNTS", [], []),
        ("MEDIAHELP_BASE", "http://mediahelp.local", "http://mediahelp.local"),
    ],
)
def test_debug_mask_value_hides_whole_secret(key: str, value, masked) -> None:
    from api import debug as debug_api

    assert debug_api._mask_value(key, value) == masked
