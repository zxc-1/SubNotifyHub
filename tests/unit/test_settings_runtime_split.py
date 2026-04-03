from pathlib import Path

from settings import runtime
from settings.runtime_binding import SettingsProxy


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
