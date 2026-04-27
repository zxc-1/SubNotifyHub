from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException, status

import services.settings.usecases as settings_usecases
from services.settings.usecases import AdminSettingsUsecase


class _AsyncFormRequest:
    def __init__(self, form: dict[str, Any]) -> None:
        self._form = dict(form)

    async def form(self) -> dict[str, Any]:
        return dict(self._form)


class _LogRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def fail(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "fail", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn_once", "msg": msg, "args": args, "key": key, "kwargs": kwargs})


def _assert_policy_event(
    event: dict[str, Any],
    *,
    level: str,
    key: str,
    site: str,
    reason: str,
    policy: str,
) -> None:
    assert event["level"] == level
    assert event["key"] == key
    assert event["kwargs"]["site"] == site
    assert event["kwargs"]["reason"] == reason
    assert event["kwargs"]["exception_policy"] == policy
    degraded = event["kwargs"]["degraded"]
    assert degraded["source"] == site
    assert degraded["reason"] == reason
    assert degraded["recovered_by"] == "services.settings.exception_policy"
    assert degraded["impact_scope"] == "settings_write"
    json.dumps(event["kwargs"], ensure_ascii=False)


def test_settings_usecase_declares_r4a_exception_policy_helper() -> None:
    source = settings_usecases.__loader__.get_source(settings_usecases.__name__)  # type: ignore[union-attr]
    assert source is not None

    assert "def _settings_policy_log_kwargs(" in source
    assert "settings snapshot load=fail-fast" in source
    assert "rollback reload=best-effort" in source
    assert "services.settings.save_forward_settings:settings_snapshot_load_failed" in source
    assert "services.settings.update_settings:settings_snapshot_load_failed" in source
    assert "build_degraded_context(" in source


@pytest.mark.asyncio
async def test_save_admin_settings_snapshot_load_failure_is_fail_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _LogRecorder()
    update_calls: list[dict[str, str | None]] = []
    monkeypatch.setattr(settings_usecases, "logger", recorder)
    monkeypatch.setattr(settings_usecases, "load_env_file", lambda _path: (_ for _ in ()).throw(OSError("env unreadable")))
    monkeypatch.setattr(settings_usecases, "update_env_file", lambda changes, verify=True: update_calls.append(dict(changes)) or True)
    monkeypatch.setattr(
        settings_usecases,
        "get_settings",
        lambda: SimpleNamespace(EMBY_BASE_URL="http://old.local", EMBY_API_KEY="old-key"),
    )

    with pytest.raises(HTTPException) as exc_info:
        await AdminSettingsUsecase().save_admin_settings(_AsyncFormRequest({"EMBY_BASE_URL": "http://new.local", "EMBY_API_KEY": "new-key"}))

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert update_calls == []
    assert len(recorder.events) == 1
    _assert_policy_event(
        recorder.events[0],
        level="fail",
        key="services.settings.save_admin_settings:settings_snapshot_load_failed",
        site="services.settings.save_admin_settings.load_snapshot",
        reason="settings_snapshot_load_failed",
        policy="fail-fast",
    )


@pytest.mark.asyncio
async def test_save_admin_settings_reload_after_rollback_failure_is_best_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _LogRecorder()
    update_calls: list[tuple[dict[str, str | None], bool]] = []
    monkeypatch.setattr(settings_usecases, "logger", recorder)
    monkeypatch.setattr(settings_usecases, "load_env_file", lambda _path: {"EMBY_BASE_URL": "http://old.local", "EMBY_API_KEY": "old-key"})
    monkeypatch.setattr(
        settings_usecases,
        "update_env_file",
        lambda changes, verify=True: update_calls.append((dict(changes), bool(verify))) or True,
    )
    monkeypatch.setattr(
        settings_usecases,
        "reload_settings_strict",
        lambda: (_ for _ in ()).throw(ValueError("invalid settings")),
    )
    monkeypatch.setattr(
        settings_usecases,
        "reload_settings",
        lambda: (_ for _ in ()).throw(RuntimeError("reload old failed")),
    )
    monkeypatch.setattr(
        settings_usecases,
        "get_settings",
        lambda: SimpleNamespace(EMBY_BASE_URL="http://old.local", EMBY_API_KEY="old-key"),
    )

    with pytest.raises(HTTPException) as exc_info:
        await AdminSettingsUsecase().save_admin_settings(_AsyncFormRequest({"EMBY_BASE_URL": "http://new.local", "EMBY_API_KEY": "old-key"}))

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert update_calls == [
        ({"EMBY_BASE_URL": "http://new.local", "EMBY_API_KEY": "old-key"}, True),
        ({"EMBY_BASE_URL": "http://old.local"}, False),
    ]
    warn_events = [event for event in recorder.events if event["level"] == "warn_once"]
    assert len(warn_events) == 1
    _assert_policy_event(
        warn_events[0],
        level="warn_once",
        key="services.settings.save_admin_settings:settings_reload_after_rollback_failed",
        site="services.settings.save_admin_settings.reload_after_rollback",
        reason="settings_reload_after_rollback_failed",
        policy="best-effort",
    )


@pytest.mark.asyncio
async def test_save_forward_settings_snapshot_load_failure_is_fail_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _LogRecorder()
    update_calls: list[dict[str, str | None]] = []
    monkeypatch.setattr(settings_usecases, "logger", recorder)
    monkeypatch.setattr(settings_usecases, "load_env_file", lambda _path: (_ for _ in ()).throw(OSError("env unreadable")))
    monkeypatch.setattr(settings_usecases, "update_env_file", lambda changes, verify=True: update_calls.append(dict(changes)) or True)

    with pytest.raises(HTTPException) as exc_info:
        await AdminSettingsUsecase().save_forward_settings(_AsyncFormRequest({"MEDIAHELP_BASE": "https://new.local"}))

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert update_calls == []
    _assert_policy_event(
        recorder.events[0],
        level="fail",
        key="services.settings.save_forward_settings:settings_snapshot_load_failed",
        site="services.settings.save_forward_settings.load_snapshot",
        reason="settings_snapshot_load_failed",
        policy="fail-fast",
    )


@pytest.mark.asyncio
async def test_update_settings_snapshot_load_failure_is_fail_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _LogRecorder()
    update_calls: list[dict[str, str | None]] = []
    monkeypatch.setattr(settings_usecases, "logger", recorder)
    monkeypatch.setattr(settings_usecases, "load_env_file", lambda _path: (_ for _ in ()).throw(OSError("env unreadable")))
    monkeypatch.setattr(settings_usecases, "update_env_file", lambda changes, verify=True: update_calls.append(dict(changes)) or True)

    with pytest.raises(HTTPException) as exc_info:
        await AdminSettingsUsecase().update_settings({"EMBY_BASE_URL": "http://new.local"})

    assert exc_info.value.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    assert update_calls == []
    _assert_policy_event(
        recorder.events[0],
        level="fail",
        key="services.settings.update_settings:settings_snapshot_load_failed",
        site="services.settings.update_settings.load_snapshot",
        reason="settings_snapshot_load_failed",
        policy="fail-fast",
    )
