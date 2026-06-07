import asyncio
from pathlib import Path

import pytest

from settings import runtime
from settings.runtime_binding import SettingsProxy
from settings.runtime_reload import SettingsBus


def test_runtime_module_imports_binding_owner() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")

    assert "from settings.runtime_binding import" in text
    assert "class SettingsProxy" not in text
    assert "def bind_settings" not in text
    assert "def reset_settings" not in text
    assert "def get_settings_optional" not in text
    assert runtime.SettingsProxy.__module__ == "settings.runtime_binding"
    assert runtime.bind_settings.__module__ == "settings.runtime_binding"
    assert runtime.reset_settings.__module__ == "settings.runtime_binding"
    assert runtime.get_settings_optional.__module__ == "settings.runtime_binding"


def test_runtime_module_imports_reload_bus() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")

    assert "from settings.runtime_reload import SettingsBus, get_settings_bus" in text
    assert "class SettingsBus" not in text
    assert "def get_settings_bus" not in text
    assert runtime.SettingsBus.__module__ == "settings.runtime_reload"
    assert runtime.get_settings_bus.__module__ == "settings.runtime_reload"


def test_settings_bus_wait_events_are_event_loop_local() -> None:
    bus = SettingsBus()
    loop1 = asyncio.new_event_loop()
    loop2 = asyncio.new_event_loop()

    async def _long_wait() -> int:
        return await bus.wait_for_update(0, timeout=10)

    async def _short_wait() -> int:
        return await bus.wait_for_update(0, timeout=0.01)

    task = loop1.create_task(_long_wait())
    try:
        loop1.run_until_complete(asyncio.sleep(0))
        with pytest.raises(asyncio.TimeoutError):
            loop2.run_until_complete(_short_wait())
    finally:
        task.cancel()
        try:
            loop1.run_until_complete(task)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
        loop1.close()
        loop2.close()


def test_runtime_module_imports_rescue_builder() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")

    assert "from settings.runtime_rescue import" in text
    assert "construct_rescue_settings" in text
    assert "build_settings_best_effort" in text
    assert "def _construct_rescue_settings" not in text
    assert "def _build_settings_best_effort" not in text
    assert "def _build_settings_or_raise" not in text
    assert runtime.construct_rescue_settings.__module__ == "settings.runtime_rescue"
    assert runtime.build_settings_best_effort.__module__ == "settings.runtime_rescue"


def test_runtime_module_imports_health_state() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")

    assert "from settings.runtime_health import get_settings_load_errors, in_safe_mode" in text
    assert "def get_settings_load_errors" not in text
    assert "def in_safe_mode" not in text
    assert runtime.get_settings_load_errors.__module__ == "settings.runtime_health"
    assert runtime.in_safe_mode.__module__ == "settings.runtime_health"


def test_runtime_get_settings_prefers_bound_settings() -> None:
    original = runtime.get_settings()
    injected = SettingsProxy(original.unwrap())
    token = runtime.bind_settings(injected)

    try:
        assert runtime.get_settings() is injected
    finally:
        runtime.reset_settings(token)

    assert runtime.get_settings() is original


def test_runtime_get_settings_warns_and_falls_back_when_binding_read_fails(monkeypatch) -> None:
    original = runtime.get_settings()
    seen: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def _boom():
        raise RuntimeError("binding read failed")

    def _fake_warn_once(*args, **kwargs):
        seen.append((args, kwargs))

    monkeypatch.setattr(runtime, "_get_settings_optional_unchecked", _boom)
    monkeypatch.setattr(runtime.biz, "warn_once", _fake_warn_once)

    assert runtime.get_settings() is original
    assert len(seen) == 1
    assert "将使用全局 settings" in str(seen[0][0][0])
