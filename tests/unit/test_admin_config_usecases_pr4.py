from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import build_env_key_mapping, resolve_restart_required_keys
from services.admin_config.usecases import AdminConfigUsecase


def test_routes_config_no_longer_owns_hdhive_account_merge_logic() -> None:
    source = Path("admin/routes_config.py").read_text(encoding="utf-8")

    assert "def _parse_hdhive_accounts_raw(" not in source
    assert "def _hdhive_accounts_for_ui(" not in source
    assert "def _merge_hdhive_accounts(" not in source


def test_admin_config_schema_exposes_hdhive_projection_fields() -> None:
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    assert "hdhive" in DEFAULT_PUBLIC_CONFIG_FIELDS
    assert "hdhive_accounts" in DEFAULT_PUBLIC_CONFIG_FIELDS["hdhive"]
    assert "checkin_cron" in DEFAULT_PUBLIC_CONFIG_FIELDS["hdhive"]


def test_admin_config_usecase_exposes_pr4_methods() -> None:
    assert callable(getattr(AdminConfigUsecase, "build_unified_config", None))
    assert callable(getattr(AdminConfigUsecase, "save_unified_config", None))


def test_resolve_restart_required_keys_excludes_runtime_notifier_retry_tuning() -> None:
    assert resolve_restart_required_keys(
        [
            "NOTIFIER_RETRY_BACKOFF_MAX_SEC",
            "NOTIFIER_RETRY_JITTER_RATIO",
            "EPISODE_DEDUP_STRATEGY",
        ]
    ) == ["EPISODE_DEDUP_STRATEGY"]


@pytest.mark.asyncio
async def test_build_unified_config_includes_hdhive_next_run() -> None:
    settings = SimpleNamespace()

    async def _next_run_fetcher() -> dict[str, str]:
        return {"next_run_at": "2026-03-22T08:00:00+08:00", "planned_for_date": "2026-03-22"}

    uc = AdminConfigUsecase(
        settings_provider=lambda: settings,
        config_builder=lambda current: {"hdhive": {"checkin_enabled": True}},
        next_run_fetcher=_next_run_fetcher,
    )

    result = await uc.build_unified_config()

    assert result["config"]["hdhive"]["checkin_next_run_at"] == "2026-03-22T08:00:00+08:00"
    assert result["config"]["hdhive"]["checkin_planned_for_date"] == "2026-03-22"
    assert "status" not in result


@pytest.mark.asyncio
async def test_build_unified_config_no_longer_exposes_sidebar_status_payload() -> None:
    uc = AdminConfigUsecase(settings_provider=lambda: SimpleNamespace())

    result = await uc.build_unified_config()

    assert "config" in result
    assert "status" not in result


@pytest.mark.asyncio
async def test_save_unified_config_ignores_masked_secret() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_API_KEY": "old-secret"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "emby_api_key", "********")],
        config_key_mapping={"settings": {"emby_api_key": "EMBY_API_KEY"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_api_key": "********"}}, app=None, user="admin")

    assert result["ok"] is True
    assert "无变更" in result["flash"]["title"]
    assert calls == []


@pytest.mark.asyncio
async def test_save_unified_config_persists_non_sensitive_cron_with_asterisks() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        return None

    uc = AdminConfigUsecase(
        env_loader=lambda: {"HDHIVE_CHECKIN_CRON": "5 9 * * *"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("hdhive", "checkin_cron", "15 6 * * *")],
        config_key_mapping={"hdhive": {"checkin_cron": "HDHIVE_CHECKIN_CRON"}},
        codec=AdminConfigEnvCodec(),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"hdhive": {"checkin_cron": "15 6 * * *"}}, app=None, user="admin")

    assert result["ok"] is True
    assert calls == [
        ({"HDHIVE_CHECKIN_CRON": "15 6 * * *"}, True),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_rolls_back_on_runtime_apply_failure() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _apply_runtime_settings(_app, _changed_keys=None) -> None:
        raise RuntimeError("bad config")

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "http://new.local")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "http://new.local"}}, app=object(), user="admin")

    assert result["ok"] is False
    assert "配置校验失败" in result["detail"]
    assert calls == [
        ({"EMBY_BASE_URL": "http://new.local"}, True),
        ({"EMBY_BASE_URL": "http://old.local"}, False),
    ]


@pytest.mark.asyncio
async def test_save_unified_config_stops_when_env_snapshot_cannot_load() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    def _load_boom() -> dict[str, str]:
        raise OSError("env unreadable")

    uc = AdminConfigUsecase(
        env_loader=_load_boom,
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=lambda app, changed_keys=None: None,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "http://new.local")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "http://new.local"}}, app=object(), user="admin")

    assert result == {"ok": False, "detail": "读取当前配置快照失败，保存已中止"}
    assert calls == []


@pytest.mark.asyncio
async def test_save_unified_config_falls_back_to_apply_app_only_on_type_error() -> None:
    applied: list[tuple[object, object]] = []

    async def _apply_runtime_settings(app, changed_keys=None) -> None:
        applied.append((app, changed_keys))
        if changed_keys is not None:
            raise TypeError("legacy signature")

    uc = AdminConfigUsecase(
        env_loader=lambda: {"EMBY_BASE_URL": "http://old.local"},
        env_updater=lambda changes, verify: True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        iter_payload_fields=lambda payload: [("settings", "emby_base_url", "http://new.local")],
        config_key_mapping={"settings": {"emby_base_url": "EMBY_BASE_URL"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: ["EMBY_BASE_URL"],
    )

    result = await uc.save_unified_config({"settings": {"emby_base_url": "http://new.local"}}, app="app", user="admin")

    assert result["ok"] is True
    assert result["restart_required_keys"] == ["EMBY_BASE_URL"]
    assert applied == [("app", ["EMBY_BASE_URL"]), ("app", None)]


@pytest.mark.asyncio
async def test_save_unified_config_writes_runtime_notifier_env_keys() -> None:
    codec = AdminConfigEnvCodec()
    updates: list[tuple[dict[str, str | None], bool]] = []
    applied: list[tuple[object, list[str] | None]] = []

    async def _apply_runtime_settings(app, changed_keys=None) -> None:
        applied.append((app, None if changed_keys is None else list(changed_keys)))

    uc = AdminConfigUsecase(
        env_loader=lambda: {
            "NOTIFIER_CHANNEL_TIMEOUT_SEC": "15.0",
            "NOTIFIER_SEND_PARALLEL": "0",
            "NOTIFIER_SEND_REQUIRE_ALL": "1",
            "NOTIFIER_RETRY_BACKOFF_MAX_SEC": "60.0",
            "NOTIFIER_RETRY_JITTER_RATIO": "0.1",
        },
        env_updater=lambda changes, verify: updates.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_apply_runtime_settings,
        config_key_mapping=build_env_key_mapping(),
        codec=codec,
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    payload = {
        "notifier": {
            "notifier_timeout": 17.5,
            "notifier_parallel": True,
            "notifier_require_all": False,
            "notifier_backoff_max": 88.0,
            "notifier_jitter": 0.25,
        }
    }

    result = await uc.save_unified_config(payload, app="app", user="admin")

    assert result["ok"] is True
    assert updates == [
        (
            {
                "NOTIFIER_CHANNEL_TIMEOUT_SEC": "17.5",
                "NOTIFIER_SEND_PARALLEL": "1",
                "NOTIFIER_SEND_REQUIRE_ALL": "0",
                "NOTIFIER_RETRY_BACKOFF_MAX_SEC": "88",
                "NOTIFIER_RETRY_JITTER_RATIO": "0.25",
            },
            True,
        )
    ]
    assert applied == [
        (
            "app",
            [
                "NOTIFIER_CHANNEL_TIMEOUT_SEC",
                "NOTIFIER_SEND_PARALLEL",
                "NOTIFIER_SEND_REQUIRE_ALL",
                "NOTIFIER_RETRY_BACKOFF_MAX_SEC",
                "NOTIFIER_RETRY_JITTER_RATIO",
            ],
        )
    ]


@pytest.mark.asyncio
async def test_save_unified_config_calls_post_apply_hook_after_runtime_apply_success() -> None:
    events: list[tuple[str, list[str]]] = []

    async def _runtime_applicator(_app, changed_keys=None) -> None:
        events.append(("runtime", list(changed_keys or [])))

    async def _post_apply_hook(_app, changed_keys=None) -> None:
        events.append(("post", list(changed_keys or [])))

    uc = AdminConfigUsecase(
        env_loader=lambda: {"CLOUD115_COOKIE": "old"},
        env_updater=lambda changes, verify: True,
        reload_settings_fn=lambda: None,
        runtime_applicator=_runtime_applicator,
        post_apply_hook=_post_apply_hook,
        iter_payload_fields=lambda payload: [("cloud115", "cookie", "new")],
        config_key_mapping={"cloud115": {"cookie": "CLOUD115_COOKIE"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"cloud115": {"cookie": "new"}}, app="app", user="admin")

    assert result["ok"] is True
    assert events == [("runtime", ["CLOUD115_COOKIE"]), ("post", ["CLOUD115_COOKIE"])]


@pytest.mark.asyncio
async def test_save_unified_config_rolls_back_when_post_apply_hook_fails() -> None:
    calls: list[tuple[dict[str, str | None], bool]] = []

    async def _post_apply_hook(_app, _changed_keys=None) -> None:
        raise RuntimeError("reset failed")

    uc = AdminConfigUsecase(
        env_loader=lambda: {"CLOUD115_COOKIE": "old"},
        env_updater=lambda changes, verify: calls.append((dict(changes), bool(verify))) or True,
        reload_settings_fn=lambda: None,
        runtime_applicator=lambda app, changed_keys=None: None,
        post_apply_hook=_post_apply_hook,
        iter_payload_fields=lambda payload: [("cloud115", "cookie", "new")],
        config_key_mapping={"cloud115": {"cookie": "CLOUD115_COOKIE"}},
        value_encoder=lambda value, *, env_key: str(value),
        inline_hint_checker=lambda value: False,
        restart_keys_resolver=lambda changed_keys: [],
    )

    result = await uc.save_unified_config({"cloud115": {"cookie": "new"}}, app="app", user="admin")

    assert result["ok"] is False
    assert "配置校验失败" in result["detail"]
    assert calls == [({"CLOUD115_COOKIE": "new"}, True), ({"CLOUD115_COOKIE": "old"}, False)]


@pytest.mark.asyncio
async def test_save_admin_config_route_delegates_to_usecase(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    captured: dict[str, object] = {}

    class _FakeUsecase:
        def __init__(self, **kwargs) -> None:
            captured["init_kwargs"] = kwargs

        async def save_unified_config(self, payload, *, app, user):
            captured["payload"] = payload
            captured["app"] = app
            captured["user"] = user
            return {"ok": True, "flash": {"title": "已保存", "body": "done"}, "restart_required_keys": []}

    monkeypatch.setattr(routes_config, "AdminConfigUsecase", _FakeUsecase)

    request = SimpleNamespace(json=AsyncMock(return_value={"settings": {"emby_base_url": "http://new.local"}}), app="app")

    result = await routes_config.save_admin_config(request, user="admin")

    assert result["ok"] is True
    assert captured["payload"] == {"settings": {"emby_base_url": "http://new.local"}}


@pytest.mark.asyncio
async def test_save_admin_config_invalid_json_body_returns_http_400(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    request = SimpleNamespace(json=AsyncMock(side_effect=ValueError("bad json")), app="app")

    with pytest.raises(HTTPException, match="请求体必须是 JSON 对象"):
        await routes_config.save_admin_config(request, user="admin")


@pytest.mark.asyncio
async def test_save_admin_config_non_object_json_body_returns_http_400(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    request = SimpleNamespace(json=AsyncMock(return_value=["not", "object"]), app="app")

    with pytest.raises(HTTPException, match="请求体必须是 JSON 对象"):
        await routes_config.save_admin_config(request, user="admin")


@pytest.mark.asyncio
async def test_test_emby_connection_invalid_json_body_returns_http_400(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    request = SimpleNamespace(json=AsyncMock(side_effect=ValueError("bad json")))

    with pytest.raises(HTTPException, match="请求体必须是 JSON 对象"):
        await routes_config.test_emby_connection(request, user="admin")


def test_build_admin_config_usecase_uses_registry_derived_mapping_and_restart_resolver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import admin.routes_config as routes_config

    captured: dict[str, object] = {}

    class _FakeUsecase:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(routes_config, "AdminConfigUsecase", _FakeUsecase)

    routes_config._build_admin_config_usecase()

    assert captured["config_key_mapping"] == build_env_key_mapping()
    assert captured["restart_keys_resolver"] is resolve_restart_required_keys
    assert captured["post_apply_hook"] is routes_config._post_apply_config_hook
    assert captured["restart_keys_resolver"](
        [
            "FORWARD_BRIDGE_ENABLED",
            "NOTIFIER_TYPES",
            "HDHIVE_CHECKIN_CRON",
        ]
    ) == [
        "FORWARD_BRIDGE_ENABLED",
        "HDHIVE_CHECKIN_CRON",
    ]


def test_should_reset_dedup_clients_for_cloud115_and_rapid_keys() -> None:
    import admin.routes_config as routes_config

    assert routes_config._should_reset_dedup_clients(["CLOUD115_COOKIE"]) is True
    assert routes_config._should_reset_dedup_clients(["NETDISK_RAPID_ENABLED"]) is True
    assert routes_config._should_reset_dedup_clients(["EMBY_BASE_URL"]) is False


@pytest.mark.asyncio
async def test_post_apply_config_hook_resets_dedup_clients_only_for_cloud115_or_rapid(monkeypatch: pytest.MonkeyPatch) -> None:
    import admin.routes_config as routes_config

    calls: list[str] = []
    monkeypatch.setattr(routes_config.dedup_bootstrap, "reset_clients", lambda: calls.append("reset"))

    await routes_config._post_apply_config_hook(app=None, changed_keys=["EMBY_BASE_URL"])
    assert calls == []

    await routes_config._post_apply_config_hook(app=None, changed_keys=["NETDISK_RAPID_ENABLED"])
    assert calls == ["reset"]
