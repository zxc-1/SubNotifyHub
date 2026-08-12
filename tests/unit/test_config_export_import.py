"""Unit tests for AdminConfigUsecase export/import (config-secret-migration).

**Feature: config-secret-migration**

Tests for:
- export_config(include_secrets=False): masked config + meta envelope
- export_config(include_secrets=True): plaintext secrets + hdhive raw JSON
- import_config: rejects non-export files; round-trips into save_unified_config
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from services.admin_config.field_registry import FIELD_REGISTRY, build_env_key_mapping
from services.admin_config.hdhive_accounts import merge_hdhive_accounts
from services.admin_config.usecases import AdminConfigUsecase


def _settings(**kw):
    base = {
        "EMBY_API_KEY": "abcdefghijklmnop",
        "TG_BOT_TOKEN": "1234567890:secrettoken",
        "EMBY_BASE_URL": "http://emby.local:8096",
        "HDHIVE_ACCOUNTS": '[{"username":"alice","password":"p@ssw0rd"}]',
    }
    base.update(kw)
    return SimpleNamespace(**base)


def configured_usecase() -> AdminConfigUsecase:
    return AdminConfigUsecase(
        settings_provider=lambda: _settings(),
        config_key_mapping=build_env_key_mapping(),
    )


def import_usecase() -> tuple[AdminConfigUsecase, list[dict[str, str | None]]]:
    writes: list[dict[str, str | None]] = []

    async def _apply_runtime(_app, _changed_keys=None):
        return None

    usecase = AdminConfigUsecase(
        settings_provider=lambda: _settings(),
        env_loader=lambda: {},
        env_updater=lambda changes, verify: writes.append(dict(changes)) or True,
        reload_settings_fn=lambda: None,
        strict_reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime,
        config_key_mapping=build_env_key_mapping(),
        hdhive_merger=merge_hdhive_accounts,
    )
    return usecase, writes


class TestExportConfig:
    @pytest.mark.asyncio
    async def test_export_default_masks_secrets(self):
        uc = AdminConfigUsecase(settings_provider=lambda: _settings(), next_run_fetcher=None)
        result = await uc.export_config(include_secrets=False)
        assert result["meta"]["kind"] == "config-export"
        assert result["meta"]["app"] == "SubNotifyHub"
        assert result["meta"]["schema_version"] == 2
        assert result["meta"]["includes_secrets"] is False
        assert "exported_at" in result["meta"]
        assert "*" in str(result["config"]["settings"]["emby_api_key"])

    @pytest.mark.asyncio
    async def test_export_reveals_scalar_secrets(self):
        uc = AdminConfigUsecase(settings_provider=lambda: _settings(), next_run_fetcher=None)
        result = await uc.export_config(include_secrets=True)
        assert result["meta"]["includes_secrets"] is True
        assert result["config"]["settings"]["emby_api_key"] == "abcdefghijklmnop"
        assert result["config"]["telegram"]["bot_token"] == "1234567890:secrettoken"

    @pytest.mark.asyncio
    async def test_export_reveals_hdhive_raw_json(self):
        uc = AdminConfigUsecase(settings_provider=lambda: _settings(), next_run_fetcher=None)
        result = await uc.export_config(include_secrets=True)
        hd = result["config"]["hdhive"]["hdhive_accounts"]
        # plaintext password must survive into the exported payload
        assert "p@ssw0rd" in json.dumps(hd, ensure_ascii=False)

    @pytest.mark.asyncio
    async def test_export_hdhive_masked_when_not_revealing(self):
        uc = AdminConfigUsecase(settings_provider=lambda: _settings(), next_run_fetcher=None)
        result = await uc.export_config(include_secrets=False)
        hd = result["config"]["hdhive"]["hdhive_accounts"]
        assert hd == [{"username": "alice", "remark": "", "has_password": True}]
        assert "p@ssw0rd" not in json.dumps(hd, ensure_ascii=False)

    @pytest.mark.asyncio
    async def test_full_export_matches_import_registry_and_roundtrips_hidden_fields(self):
        settings = _settings(
            EMBY_COVER_PROBE_IMAGES_ENABLED=False,
            COVERS_FAST_PROBE_ENABLED=False,
            COVERS_FAST_PROBE_BUDGET_MS=123,
            CLOUD115_OPEN_ACCESS_TOKEN="open-access-token",
            CLOUD115_OPEN_REFRESH_TOKEN="open-refresh-token",
        )
        source = AdminConfigUsecase(
            settings_provider=lambda: settings,
            config_key_mapping=build_env_key_mapping(),
        )

        exported = await source.export_config(include_secrets=True)

        assert set(exported["config"]) == set(FIELD_REGISTRY)
        for section, fields in FIELD_REGISTRY.items():
            assert set(exported["config"][section]) == set(fields)

        target, writes = import_usecase()
        result = await target.import_config(exported, app=None, user="admin")

        assert result["ok"] is True
        assert result["ignored_fields"] == []
        expected_changes = {
            "EMBY_COVER_PROBE_IMAGES_ENABLED": "0",
            "COVERS_FAST_PROBE_ENABLED": "0",
            "COVERS_FAST_PROBE_BUDGET_MS": "123",
            "CLOUD115_OPEN_ACCESS_TOKEN": "open-access-token",
            "CLOUD115_OPEN_REFRESH_TOKEN": "open-refresh-token",
        }
        assert expected_changes.items() <= writes[-1].items()


class TestImportConfig:
    @pytest.mark.asyncio
    async def test_import_rejects_non_export_file(self):
        uc = AdminConfigUsecase(settings_provider=lambda: _settings())
        with pytest.raises(ValueError):
            await uc.import_config({"foo": "bar"}, app=None, user="admin")

    @pytest.mark.asyncio
    async def test_import_rejects_missing_config(self):
        uc = AdminConfigUsecase(settings_provider=lambda: _settings())
        with pytest.raises(ValueError):
            await uc.import_config({"meta": {"kind": "config-export"}}, app=None, user="admin")

    @pytest.mark.asyncio
    async def test_import_roundtrip_persists_env(self):
        calls: list[dict[str, str | None]] = []

        async def _apply_runtime(_app, _changed_keys=None):
            return None

        uc = AdminConfigUsecase(
            settings_provider=lambda: _settings(),
            env_loader=lambda: {"EMBY_API_KEY": "old"},
            env_updater=lambda changes, verify: calls.append(dict(changes)) or True,
            reload_settings_fn=lambda: None,
            runtime_applicator=_apply_runtime,
            config_key_mapping=build_env_key_mapping(),
        )
        payload = {
            "meta": {"kind": "config-export", "schema_version": 2, "includes_secrets": True},
            "config": {"settings": {"emby_api_key": "new-real-key"}},
        }
        result = await uc.import_config(payload, app=None, user="admin")
        assert result["ok"] is True
        assert any(c.get("EMBY_API_KEY") == "new-real-key" for c in calls)


@pytest.mark.asyncio
async def test_export_uses_schema_v2_and_never_contains_removed_field() -> None:
    result = await configured_usecase().export_config(include_secrets=False)
    removed_field = "rapid_dynamic_" + "openlist_providers"

    assert result["meta"]["schema_version"] == 2
    assert removed_field not in result["config"]["cloud115"]


@pytest.mark.asyncio
@pytest.mark.parametrize("schema_version", [1, 2])
async def test_import_filters_unknown_fields_generically(schema_version: int) -> None:
    usecase, writes = import_usecase()
    removed_field = "rapid_dynamic_" + "openlist_providers"
    payload = {
        "meta": {"kind": "config-export", "schema_version": schema_version},
        "config": {
            "cloud115": {
                "rapid_enabled": False,
                removed_field: ["quark_share"],
            },
            "unknown_group": {"legacy": True},
        },
    }

    result = await usecase.import_config(payload, app=None, user="admin")

    assert result["ok"] is True
    assert result["ignored_fields"] == [
        f"cloud115.{removed_field}",
        "unknown_group.legacy",
    ]
    assert writes[-1] == {"NETDISK_RAPID_ENABLED": "0"}


@pytest.mark.asyncio
async def test_direct_save_still_rejects_unknown_fields() -> None:
    usecase, _writes = import_usecase()
    removed_field = "rapid_dynamic_" + "openlist_providers"

    result = await usecase.save_unified_config(
        {"cloud115": {removed_field: ["quark_share"]}},
        app=None,
        user="admin",
    )

    assert result["ok"] is False
    assert "unknown config field" in result["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("schema_version", [True, "1", 3])
async def test_import_rejects_unsupported_schema_versions(schema_version: object) -> None:
    usecase, _writes = import_usecase()

    with pytest.raises(ValueError, match="schema_version 1 或 2"):
        await usecase.import_config(
            {"meta": {"kind": "config-export", "schema_version": schema_version}, "config": {}},
            app=None,
            user="admin",
        )


@pytest.mark.asyncio
async def test_import_then_export_does_not_restore_removed_field() -> None:
    usecase, _writes = import_usecase()
    removed_field = "rapid_dynamic_" + "openlist_providers"
    result = await usecase.import_config(
        {
            "meta": {"kind": "config-export", "schema_version": 1},
            "config": {"cloud115": {removed_field: ["quark_share"]}},
        },
        app=None,
        user="admin",
    )

    exported = await usecase.export_config(include_secrets=False)

    assert result["ignored_fields"] == [f"cloud115.{removed_field}"]
    assert removed_field not in exported["config"]["cloud115"]
