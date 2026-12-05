from __future__ import annotations

from types import SimpleNamespace

import pytest

from admin import routes_crawler_api, routes_crawler_tasks_api


def test_resolve_default_deliver_target_parses_string_false_enabled(monkeypatch) -> None:
    import services.crawler.admin_runtime_snapshot as runtime_snapshot
    from services.crawler.delivery_target import DeliveryTarget

    monkeypatch.setattr(
        runtime_snapshot,
        "build_ui_config",
        lambda: {
            "deliver_115": {"enabled": "false"},
            "deliver_cd2": {"enabled": True, "save_path": "/cd2"},
            "deliver_defaults": {"target": "cd2"},
        },
    )

    assert routes_crawler_api._resolve_default_deliver_target() == DeliveryTarget(provider="cd2", save_path="/cd2")


def test_resolve_default_deliver_target_falls_back_to_cd2_when_115_default_is_disabled(monkeypatch) -> None:
    import services.crawler.admin_runtime_snapshot as runtime_snapshot
    from services.crawler.delivery_target import DeliveryTarget

    monkeypatch.setattr(
        runtime_snapshot,
        "build_ui_config",
        lambda: {
            "deliver_115": {"enabled": False, "save_path": "/115"},
            "deliver_cd2": {"enabled": True, "save_path": "/cd2"},
            "deliver_defaults": {"target": "115", "directory_cid_115": 7, "directory_label_115": "Movies"},
        },
    )

    assert routes_crawler_api._resolve_default_deliver_target() == DeliveryTarget(provider="cd2", save_path="/cd2")


def test_resolve_default_deliver_target_returns_none_when_no_provider_is_enabled(monkeypatch) -> None:
    import services.crawler.admin_runtime_snapshot as runtime_snapshot

    monkeypatch.setattr(
        runtime_snapshot,
        "build_ui_config",
        lambda: {
            "deliver_115": {"enabled": False, "save_path": "/115"},
            "deliver_cd2": {"enabled": False, "save_path": "/cd2"},
            "deliver_defaults": {"target": "115", "directory_cid_115": 7, "directory_label_115": "Movies"},
        },
    )

    assert routes_crawler_api._resolve_default_deliver_target() is None


def test_payload_to_plan_parses_false_string_enabled(monkeypatch) -> None:
    import crawler.config as crawler_config

    monkeypatch.setattr(crawler_config, "load_crawler_config", lambda: SimpleNamespace(sources=[]))

    plan = routes_crawler_tasks_api._payload_to_plan({"enabled": "false", "freq": "manual"}, include_keywords=False)

    assert plan["enabled"] is False


def test_settings_from_config_parses_false_string_booleans() -> None:
    settings = routes_crawler_api._settings_from_config(
        {
            "deliver": {"notify_enabled": "false"},
            "deliver_115": {"enabled": "false", "save_path": "/115"},
            "deliver_cd2": {"enabled": "false", "save_path": "/cd2"},
            "deliver_defaults": {"target": "115", "directory_cid_115": 7, "directory_label_115": "Movies"},
        }
    )

    assert settings["notify_enabled"] is False
    assert settings["deliver_115_enabled"] is False
    assert settings["deliver_cd2_enabled"] is False
    assert settings["defaults"]["directory_cid_115"] == 7
    assert settings["defaults"]["directory_label_115"] == "Movies"
    assert settings["deliver_cd2_configured"] is True
    assert "browser_type" not in settings
    assert "cd2_url" not in settings


def test_settings_from_config_prefers_enabled_cd2_when_115_default_is_disabled() -> None:
    settings = routes_crawler_api._settings_from_config(
        {
            "deliver_115": {"enabled": False, "save_path": "/115"},
            "deliver_cd2": {"enabled": True, "save_path": "/cd2"},
            "deliver_defaults": {"target": "115", "directory_cid_115": 7, "directory_label_115": "Movies"},
        }
    )

    assert settings["defaults"]["target"] == "cd2"


@pytest.mark.asyncio
async def test_settings_update_parses_false_string_notify_enabled(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _Usecase:
        async def config_update(self, *, patch):
            captured["patch"] = patch
            return {"ok": True, "data": patch}

    monkeypatch.setattr(routes_crawler_api, "_uc", lambda _request: _Usecase())

    await routes_crawler_api.settings_update(
        SimpleNamespace(),
        body={"notify_enabled": "false", "target": "115"},
        _user="admin",
    )

    patch = captured["patch"]
    assert isinstance(patch, dict)
    assert patch["deliver"]["notify_enabled"] is False
    assert "browser" not in patch


def test_to_task_parses_persisted_false_string_flags() -> None:
    task = routes_crawler_tasks_api._to_task(
        {
            "id": "plan-1",
            "enabled": "false",
            "cron_enabled": "false",
            "cron_expr": "0 * * * *",
            "page_limit": 3,
        },
        [],
    )

    assert task["enabled"] is False
    assert task["freq"] == "manual"


def test_to_task_tolerates_dirty_persisted_page_limit() -> None:
    task = routes_crawler_tasks_api._to_task(
        {
            "id": "plan-1",
            "enabled": True,
            "cron_enabled": False,
            "page_limit": "oops",
        },
        [],
    )

    assert task["page_limit"] == 9
