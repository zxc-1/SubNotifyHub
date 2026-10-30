"""METRICS_TOKEN 能在配置页改：注册为 settings.metrics_token（敏感、首尾各 4 位遮挡），保存后不用重启就生效。

conftest 已把 ENV_PATH 指到每个测试自己的 tmp_path/.env。
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import metrics as metrics_api
from core.runtime_env import get_env_path
from core.storage import load_env_file, update_env_file
from services.admin_config.field_registry import FIELD_REGISTRY, build_env_key_mapping, resolve_restart_required_keys
from services.admin_config.hdhive_accounts import merge_hdhive_accounts
from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS
from services.admin_config.usecases import AdminConfigUsecase
from settings.runtime import get_settings, reload_settings

OLD_TOKEN = "prometheus-token-0001"
NEW_TOKEN = "prometheus-token-0002"


def _usecase() -> AdminConfigUsecase:
    return AdminConfigUsecase(
        settings_provider=get_settings,
        env_loader=lambda: load_env_file(get_env_path()),
        env_updater=lambda changes, verify: update_env_file(changes, verify=verify),
        config_key_mapping=build_env_key_mapping(),
        hdhive_merger=merge_hdhive_accounts,
        restart_keys_resolver=resolve_restart_required_keys,
        env_path=get_env_path(),
    )


def _metrics_client() -> TestClient:
    app = FastAPI()
    app.include_router(metrics_api.router)
    return TestClient(app)


def _get_metrics(client: TestClient, token: str) -> int:
    return client.get("/metrics", headers={"Authorization": f"Bearer {token}"}).status_code


def test_metrics_token_is_a_sensitive_partially_masked_settings_field() -> None:
    field = FIELD_REGISTRY["settings"]["metrics_token"]

    assert field.env_key == "METRICS_TOKEN"
    assert field.sensitive is True
    assert field.mask == "partial"
    assert field.restart_required is False
    assert "metrics_token" in DEFAULT_PUBLIC_CONFIG_FIELDS["settings"]


@pytest.mark.asyncio
async def test_config_get_shows_the_token_partially_masked() -> None:
    update_env_file({"METRICS_TOKEN": OLD_TOKEN}, verify=True)
    reload_settings()

    settings = (await _usecase().build_unified_config())["config"]["settings"]

    assert settings["metrics_token"] == "prom****0001"


@pytest.mark.asyncio
async def test_saving_a_new_token_takes_effect_on_metrics_without_restart() -> None:
    update_env_file({"METRICS_TOKEN": OLD_TOKEN}, verify=True)
    reload_settings()
    client = _metrics_client()
    assert _get_metrics(client, OLD_TOKEN) == 200

    result = await _usecase().save_unified_config({"settings": {"metrics_token": NEW_TOKEN}}, app=None, user="admin")

    assert result["ok"] is True, result
    assert "METRICS_TOKEN" not in (result.get("restart_required_keys") or [])
    assert _get_metrics(client, NEW_TOKEN) == 200
    assert _get_metrics(client, OLD_TOKEN) == 401


@pytest.mark.asyncio
async def test_saving_the_masked_value_back_keeps_the_token() -> None:
    update_env_file({"METRICS_TOKEN": OLD_TOKEN}, verify=True)
    reload_settings()
    masked = (await _usecase().build_unified_config())["config"]["settings"]["metrics_token"]

    result = await _usecase().save_unified_config({"settings": {"metrics_token": masked}}, app=None, user="admin")

    assert result["ok"] is True, result
    assert get_settings().METRICS_TOKEN == OLD_TOKEN
    assert _get_metrics(_metrics_client(), OLD_TOKEN) == 200


@pytest.mark.asyncio
async def test_clearing_the_token_turns_metrics_off_again() -> None:
    update_env_file({"METRICS_TOKEN": OLD_TOKEN}, verify=True)
    reload_settings()

    result = await _usecase().save_unified_config({"settings": {"metrics_token": ""}}, app=None, user="admin")

    assert result["ok"] is True, result
    assert _get_metrics(_metrics_client(), OLD_TOKEN) == 403
