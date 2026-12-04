"""配置页账号密码整串遮挡：已设置返回 ****、未设置返回空串；token / API key / cookie 仍是首尾各 4 位。

conftest 已把 ENV_PATH 指到每个测试自己的 tmp_path/.env。
"""

from __future__ import annotations

import pytest

from core.runtime_env import get_env_path
from core.storage import load_env_file, update_env_file
from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import FIELD_REGISTRY, AdminConfigField, build_env_key_mapping
from services.admin_config.hdhive_accounts import merge_hdhive_accounts
from services.admin_config.usecases import AdminConfigUsecase
from settings.runtime import get_settings, reload_settings

MH_PASSWORD = "mediahelp-login-secret"
CD2_PASSWORD = "cd2-login-secret-value"
FORWARD_TOKEN = "forward-token-0123456789"
COOKIE = "UID=1234; CID=abcdef; SEID=0987654321"

FULL_MASK_FIELDS = {("forward", "mediahelp_password"), ("crawler_cd2", "password")}


def _usecase() -> AdminConfigUsecase:
    return AdminConfigUsecase(
        settings_provider=get_settings,
        env_loader=lambda: load_env_file(get_env_path()),
        env_updater=lambda changes, verify: update_env_file(changes, verify=verify),
        config_key_mapping=build_env_key_mapping(),
        hdhive_merger=merge_hdhive_accounts,
        env_path=get_env_path(),
    )


def _store(values: dict[str, str]) -> None:
    update_env_file(values, verify=True)
    reload_settings()


@pytest.mark.asyncio
async def test_get_config_masks_account_passwords_completely() -> None:
    _store(
        {
            "MEDIAHELP_LOGIN_PASSWORD": MH_PASSWORD,
            "CRAWLER_DELIVER_CD2_PASSWORD": CD2_PASSWORD,
            "FORWARD_BRIDGE_TOKEN": FORWARD_TOKEN,
            "CLOUD115_COOKIE": COOKIE,
        }
    )

    config = (await _usecase().build_unified_config())["config"]

    assert config["forward"]["mediahelp_password"] == "****"
    assert config["crawler_cd2"]["password"] == "****"
    assert config["forward"]["token"] == "forw****6789"
    assert config["cloud115"]["cookie"] == "UID=****4321"


@pytest.mark.asyncio
async def test_unset_account_passwords_are_empty_strings() -> None:
    config = (await _usecase().build_unified_config())["config"]

    assert config["forward"]["mediahelp_password"] == ""
    assert config["crawler_cd2"]["password"] == ""


@pytest.mark.asyncio
async def test_export_without_secrets_uses_the_same_mask() -> None:
    _store({"MEDIAHELP_LOGIN_PASSWORD": MH_PASSWORD, "CRAWLER_DELIVER_CD2_PASSWORD": CD2_PASSWORD, "FORWARD_BRIDGE_TOKEN": FORWARD_TOKEN})

    exported = await _usecase().export_config(include_secrets=False)

    assert exported["config"]["forward"]["mediahelp_password"] == "****"
    assert exported["config"]["crawler_cd2"]["password"] == "****"
    assert exported["config"]["forward"]["token"] == "forw****6789"


@pytest.mark.asyncio
async def test_saving_the_full_mask_back_keeps_the_stored_passwords() -> None:
    _store({"MEDIAHELP_LOGIN_PASSWORD": MH_PASSWORD, "CRAWLER_DELIVER_CD2_PASSWORD": CD2_PASSWORD})
    config = (await _usecase().build_unified_config())["config"]

    result = await _usecase().save_unified_config(
        {"forward": {"mediahelp_password": config["forward"]["mediahelp_password"]}, "crawler_cd2": {"password": config["crawler_cd2"]["password"]}},
        app=None,
        user="admin",
    )

    assert result["ok"] is True, result
    assert result["flash"]["title"] == "无变更"
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == MH_PASSWORD
    assert get_settings().CRAWLER_DELIVER_CD2_PASSWORD == CD2_PASSWORD


@pytest.mark.asyncio
async def test_importing_an_old_partially_masked_export_keeps_the_stored_password() -> None:
    # 改成整串遮挡之前导出的脱敏文件里是首尾各 4 位的占位串，导入时不能把它当成新密码写进去。
    _store({"MEDIAHELP_LOGIN_PASSWORD": MH_PASSWORD})
    old_export = {"meta": {"kind": "config-export", "schema_version": 2}, "config": {"forward": {"mediahelp_password": "medi****cret"}}}

    result = await _usecase().import_config(old_export, app=None, user="admin")

    assert result["ok"] is True, result
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == MH_PASSWORD


@pytest.mark.asyncio
async def test_importing_another_instances_old_masked_export_keeps_the_stored_password() -> None:
    _store({"MEDIAHELP_LOGIN_PASSWORD": MH_PASSWORD})
    other_instance_export = {"meta": {"kind": "config-export", "schema_version": 2}, "config": {"forward": {"mediahelp_password": "abcd****wxyz"}}}

    result = await _usecase().import_config(other_instance_export, app=None, user="admin")

    assert result["ok"] is True, result
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == MH_PASSWORD


@pytest.mark.asyncio
async def test_a_password_shaped_like_an_old_mask_is_still_shown_as_the_full_mask() -> None:
    _store({"MEDIAHELP_LOGIN_PASSWORD": "abcd****wxyz"})

    config = (await _usecase().build_unified_config())["config"]
    exported = await _usecase().export_config(include_secrets=False)

    assert config["forward"]["mediahelp_password"] == "****"
    assert exported["config"]["forward"]["mediahelp_password"] == "****"


@pytest.mark.asyncio
async def test_saving_a_new_password_still_replaces_it() -> None:
    _store({"MEDIAHELP_LOGIN_PASSWORD": MH_PASSWORD})

    result = await _usecase().save_unified_config({"forward": {"mediahelp_password": "brand-new-password"}}, app=None, user="admin")

    assert result["ok"] is True, result
    assert get_settings().MEDIAHELP_LOGIN_PASSWORD == "brand-new-password"


def test_full_mask_is_an_explicit_registry_attribute_on_login_passwords_only() -> None:
    full = {(section, name) for section, fields in FIELD_REGISTRY.items() for name, field in fields.items() if field.mask == "full"}

    assert full == FULL_MASK_FIELDS
    for section, name in full:
        assert FIELD_REGISTRY[section][name].sensitive is True
    assert {field.mask for fields in FIELD_REGISTRY.values() for field in fields.values()} == {"partial", "full"}


def test_mask_follows_the_registry_attribute_not_the_field_name() -> None:
    codec = AdminConfigEnvCodec(
        {
            "demo": {
                "password": AdminConfigField("DEMO_PASSWORD", sensitive=True),
                "opaque": AdminConfigField("DEMO_OPAQUE", sensitive=True, mask="full"),
            }
        }
    )

    assert codec.mask_if_needed("demo", "password", "abcdefghijklmnop") == "abcd****mnop"
    assert codec.mask_if_needed("demo", "opaque", "abcdefghijklmnop") == "****"
    assert codec.mask_if_needed("demo", "opaque", "  ") == ""
    assert codec.mask_if_needed("demo", "opaque", None) == ""
    assert codec.mask_env_mapping({"DEMO_PASSWORD": "abcdefghijklmnop", "DEMO_OPAQUE": "abcdefghijklmnop"}) == {
        "DEMO_PASSWORD": "abcd****mnop",
        "DEMO_OPAQUE": "****",
    }
