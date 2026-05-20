from __future__ import annotations

import re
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


def test_codec_public_projection_defaults_to_hdhive_contract_shape() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()
    config = codec.build_public_config(SimpleNamespace())

    assert set(config["hdhive"].keys()) == {
        "hdhive_accounts",
        "login_discovery_enabled",
        "login_action_id_override",
        "login_discovery_ttl_sec",
        "checkin_enabled",
        "checkin_schedule_mode",
        "checkin_random_window_start",
        "checkin_random_window_end",
        "checkin_cron",
        "checkin_discovery_enabled",
        "checkin_action_id_override",
        "checkin_discovery_ttl_sec",
    }


def test_public_config_projection_excludes_internal_cover_probe_fields() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    internal_fields = {
        "emby_cover_probe_images",
        "covers_fast_probe",
        "covers_fast_probe_budget_ms",
    }

    assert internal_fields.issubset(FIELD_REGISTRY["settings"])
    assert not (internal_fields & set(DEFAULT_PUBLIC_CONFIG_FIELDS["settings"]))
    assert not (internal_fields & set(AdminConfigEnvCodec().build_public_config(SimpleNamespace())["settings"]))


def test_forward_token_frontend_is_treated_as_secret() -> None:
    field_registry_js = Path("static/admin_config/src/utils/fieldRegistry.js").read_text(encoding="utf-8")
    forward_js = Path("static/admin_config/src/pages/forward.js").read_text(encoding="utf-8")

    assert re.search(r"forward_token:\s*\{[^}]*sensitive:\s*true", field_registry_js)
    assert re.search(r"fieldSecret\(\{\s*id:\s*'forward_token'", forward_js)
    assert not re.search(r"fieldInput\(\{\s*id:\s*'forward_token'", forward_js)


def test_frontend_registry_only_exposes_public_config_fields() -> None:
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    field_registry_js = Path("static/admin_config/src/utils/fieldRegistry.js").read_text(encoding="utf-8")
    frontend_pairs = {
        (group, field)
        for group, field in re.findall(
            r"group:\s*'([^']+)'\s*,\s*field:\s*'([^']+)'",
            field_registry_js,
        )
    }
    public_pairs = {(group, field) for group, fields in DEFAULT_PUBLIC_CONFIG_FIELDS.items() for field in fields}

    assert frontend_pairs <= public_pairs
    assert public_pairs - frontend_pairs == {("hdhive", "hdhive_accounts")}


def test_cloud115_public_config_exposes_netdisk_rapid_fields() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    rapid_fields = {
        "rapid_enabled",
        "rapid_openlist_base_url",
        "rapid_openlist_token",
        "rapid_allow_hybrid_hash",
        "rapid_hybrid_max_bytes",
        "rapid_upload_fallback_enabled",
        "rapid_upload_fallback_max_bytes",
        "rapid_dynamic_openlist_providers",
    }

    assert rapid_fields <= set(FIELD_REGISTRY["cloud115"])
    assert rapid_fields <= set(DEFAULT_PUBLIC_CONFIG_FIELDS["cloud115"])

    config = AdminConfigEnvCodec().build_public_config(SimpleNamespace())
    assert rapid_fields <= set(config["cloud115"])
    assert config["cloud115"]["rapid_enabled"] is False
    assert config["cloud115"]["rapid_openlist_token"] == ""
    assert config["cloud115"]["rapid_dynamic_openlist_providers"] == []


def test_cloud115_rapid_frontend_registry_matches_backend_public_fields() -> None:
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    field_registry_js = Path("static/admin_config/src/utils/fieldRegistry.js").read_text(encoding="utf-8")
    frontend_pairs = {
        (group, field)
        for group, field in re.findall(
            r"group:\s*'([^']+)'\s*,\s*field:\s*'([^']+)'",
            field_registry_js,
        )
    }
    public_pairs = {(group, field) for group, fields in DEFAULT_PUBLIC_CONFIG_FIELDS.items() for field in fields}

    assert ("cloud115", "rapid_openlist_token") in frontend_pairs
    assert frontend_pairs <= public_pairs
    assert public_pairs - frontend_pairs == {("hdhive", "hdhive_accounts")}


def test_cloud115_rapid_openlist_token_frontend_is_secret() -> None:
    field_registry_js = Path("static/admin_config/src/utils/fieldRegistry.js").read_text(encoding="utf-8")
    cloud115_js = Path("static/admin_config/src/pages/cloud115.js").read_text(encoding="utf-8")

    assert re.search(r"cloud115_rapid_openlist_token:\s*\{[^}]*sensitive:\s*true", field_registry_js)
    assert re.search(r"fieldSecret\(\{\s*id:\s*'cloud115_rapid_openlist_token'", cloud115_js)
    assert not re.search(r"fieldInput\(\{\s*id:\s*'cloud115_rapid_openlist_token'", cloud115_js)
