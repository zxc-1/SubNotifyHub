from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from services.admin_config.field_registry import FIELD_REGISTRY


def test_admin_config_registry_contains_core_sections() -> None:
    for section in ("settings", "notifier", "telegram", "cloud115", "forward", "hdhive"):
        assert section in FIELD_REGISTRY
        assert FIELD_REGISTRY[section]


def test_admin_config_registry_fields_expose_required_metadata() -> None:
    field = FIELD_REGISTRY["settings"]["emby_api_key"]

    assert field.env_key == "EMBY_API_KEY"
    assert field.sensitive is True
    assert hasattr(field, "default")
    assert hasattr(field, "restart_required")


def test_routes_config_no_longer_owns_config_key_mapping_literal() -> None:
    source = Path("admin/routes_config.py").read_text(encoding="utf-8")

    assert "CONFIG_KEY_MAPPING" not in source
    assert "SENSITIVE_FIELDS" not in source


def test_build_config_consumes_registry_defaults_for_known_drift_fields() -> None:
    from services.admin_config.usecases import AdminConfigUsecase

    usecase = AdminConfigUsecase(settings_provider=lambda: SimpleNamespace())
    config = usecase.config_builder(SimpleNamespace())

    assert config["forward"]["enabled"] == FIELD_REGISTRY["forward"]["enabled"].default
    assert config["hdhive"]["checkin_cron"] == FIELD_REGISTRY["hdhive"]["checkin_cron"].default


def test_default_public_projection_keeps_hdhive_contract_shape() -> None:
    from services.admin_config.usecases import AdminConfigUsecase

    usecase = AdminConfigUsecase(settings_provider=lambda: SimpleNamespace())
    config = usecase.config_builder(SimpleNamespace())

    assert set(config["hdhive"].keys()) == {
        "hdhive_accounts",
        "checkin_enabled",
        "checkin_schedule_mode",
        "checkin_random_window_start",
        "checkin_random_window_end",
        "checkin_cron",
        "checkin_discovery_enabled",
        "checkin_action_id_override",
        "checkin_discovery_ttl_sec",
    }
