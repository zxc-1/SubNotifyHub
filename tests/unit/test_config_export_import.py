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

from services.admin_config.field_registry import build_env_key_mapping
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


class TestExportConfig:
    @pytest.mark.asyncio
    async def test_export_default_masks_secrets(self):
        uc = AdminConfigUsecase(settings_provider=lambda: _settings(), next_run_fetcher=None)
        result = await uc.export_config(include_secrets=False)
        assert result["meta"]["kind"] == "config-export"
        assert result["meta"]["app"] == "SubNotifyHub"
        assert result["meta"]["schema_version"] == 1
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
        assert "p@ssw0rd" not in json.dumps(hd, ensure_ascii=False)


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
            "meta": {"kind": "config-export", "includes_secrets": True},
            "config": {"settings": {"emby_api_key": "new-real-key"}},
        }
        result = await uc.import_config(payload, app=None, user="admin")
        assert result["ok"] is True
        assert any(c.get("EMBY_API_KEY") == "new-real-key" for c in calls)
