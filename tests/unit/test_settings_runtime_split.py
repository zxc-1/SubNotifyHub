from pathlib import Path


def test_runtime_module_imports_binding_owner() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_binding import SettingsProxy, bind_settings, reset_settings, get_settings_optional" in text
    assert "class SettingsProxy" not in text


def test_runtime_module_imports_reload_bus() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_reload import SettingsBus, get_settings_bus" in text
    assert "class SettingsBus" not in text


def test_runtime_module_imports_rescue_builder() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_rescue import construct_rescue_settings, build_settings_best_effort" in text
    assert "def _construct_rescue_settings" not in text


def test_runtime_module_imports_health_state() -> None:
    text = Path("settings/runtime.py").read_text(encoding="utf-8")
    assert "from settings.runtime_health import get_settings_load_errors, in_safe_mode" in text
    assert "def get_settings_load_errors" not in text
    assert "def in_safe_mode" not in text
