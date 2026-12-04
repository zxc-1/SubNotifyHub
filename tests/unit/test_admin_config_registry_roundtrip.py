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


def test_codec_public_projection_defaults_to_hdhive_contract_shape() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec

    codec = AdminConfigEnvCodec()
    config = codec.build_public_config(SimpleNamespace())

    assert set(config["hdhive"].keys()) == {
        "hdhive_accounts",
        "login_discovery_enabled",
        "login_action_id_override",
        "login_discovery_ttl_sec",
        "resource_unlock_discovery_enabled",
        "resource_unlock_action_id_override",
        "resource_unlock_discovery_ttl_sec",
        "resource_url_discovery_enabled",
        "resource_url_action_id_override",
        "resource_url_discovery_ttl_sec",
        "encrypt_discovery_enabled",
        "encrypt_action_id_override",
        "encrypt_discovery_ttl_sec",
        "decrypt_discovery_enabled",
        "decrypt_action_id_override",
        "decrypt_discovery_ttl_sec",
        "checkin_enabled",
        "checkin_schedule_mode",
        "checkin_random_window_start",
        "checkin_random_window_end",
        "checkin_cron",
        "checkin_discovery_enabled",
        "checkin_action_id_override",
        "checkin_discovery_ttl_sec",
    }


def test_webhook_trusted_proxy_ips_is_exposed_in_registry_and_public_projection() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    assert "webhook_trusted_proxy_ips" in FIELD_REGISTRY["settings"]
    assert "webhook_trusted_proxy_ips" in DEFAULT_PUBLIC_CONFIG_FIELDS["settings"]

    config = AdminConfigEnvCodec().build_public_config(SimpleNamespace(WEBHOOK_TRUSTED_PROXY_IPS=["10.0.0.1/32"]))

    assert config["settings"]["webhook_trusted_proxy_ips"] == ["10.0.0.1/32"]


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


def test_tmdb_matching_runtime_knobs_are_declared_and_publicly_projected() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS
    from settings.all import Settings

    fields = {
        "tmdb_safe_early_stop": "TMDB_SAFE_EARLY_STOP",
        "tmdb_enable_external_id_recall": "TMDB_ENABLE_EXTERNAL_ID_RECALL",
        "tmdb_external_id_recall_timeout_sec": "TMDB_EXTERNAL_ID_RECALL_TIMEOUT_SEC",
        "tmdb_external_id_recall_providers": "TMDB_EXTERNAL_ID_RECALL_PROVIDERS",
    }

    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    for public_name, env_key in fields.items():
        assert hasattr(settings, env_key)
        assert FIELD_REGISTRY["settings"][public_name].env_key == env_key
        assert public_name in DEFAULT_PUBLIC_CONFIG_FIELDS["settings"]

    config = AdminConfigEnvCodec().build_public_config(SimpleNamespace())
    assert config["settings"]["tmdb_safe_early_stop"] is True
    assert config["settings"]["tmdb_enable_external_id_recall"] is True
    assert config["settings"]["tmdb_external_id_recall_timeout_sec"] == 6.0
    assert config["settings"]["tmdb_external_id_recall_providers"] == "imdb_suggest,douban_suggest"


def test_cloud115_public_config_exposes_netdisk_rapid_fields() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    rapid_fields = {
        "rapid_enabled",
        "rapid_batch_max_concurrency",
        "rapid_temp_resource_ttl_seconds",
        "rapid_cleanup_interval_seconds",
        "rapid_cleanup_batch_size",
        "rapid_spool_max_bytes",
        "rapid_spool_min_free_bytes",
    }

    assert rapid_fields <= set(FIELD_REGISTRY["cloud115"])
    assert rapid_fields <= set(DEFAULT_PUBLIC_CONFIG_FIELDS["cloud115"])

    config = AdminConfigEnvCodec().build_public_config(SimpleNamespace())
    assert rapid_fields <= set(config["cloud115"])
    assert config["cloud115"]["rapid_enabled"] is True
    assert config["cloud115"]["cookie"] == ""
    for retired in ("rapid_openlist_base_url", "rapid_openlist_token"):
        assert retired not in FIELD_REGISTRY["cloud115"]
        assert retired not in DEFAULT_PUBLIC_CONFIG_FIELDS["cloud115"]
        assert retired not in config["cloud115"]
    assert config["cloud115"]["rapid_cleanup_interval_seconds"] == 300
    assert config["cloud115"]["rapid_cleanup_batch_size"] == 20
    assert config["cloud115"]["rapid_spool_max_bytes"] == 100 * 1024**3
    assert config["cloud115"]["rapid_spool_min_free_bytes"] == 1024**3


def test_cloud115_settings_and_public_projection_do_not_expose_dynamic_provider_config() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS
    from settings.all import Settings

    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    removed_env = "NETDISK_RAPID_DYNAMIC_" + "OPENLIST_PROVIDERS"
    removed_field = "rapid_dynamic_" + "openlist_providers"

    assert not hasattr(settings, removed_env)
    assert removed_field not in FIELD_REGISTRY["cloud115"]
    assert removed_field not in DEFAULT_PUBLIC_CONFIG_FIELDS["cloud115"]
    assert removed_field not in AdminConfigEnvCodec().build_public_config(SimpleNamespace())["cloud115"]


def test_crawler_cd2_registered_in_field_registry_with_env_keys() -> None:
    cd2 = FIELD_REGISTRY.get("crawler_cd2")
    assert cd2 is not None

    expected_env_keys = {
        "enabled": "CRAWLER_DELIVER_CD2_ENABLED",
        "save_path": "CRAWLER_SAVE_PATH_CD2",
        "mode": "CRAWLER_DELIVER_CD2_MODE",
        "base_url": "CRAWLER_DELIVER_CD2_BASE_URL",
        "username": "CRAWLER_DELIVER_CD2_USERNAME",
        "password": "CRAWLER_DELIVER_CD2_PASSWORD",
        "grpc_addr": "CRAWLER_DELIVER_CD2_GRPC_ADDR",
        "token": "CRAWLER_DELIVER_CD2_TOKEN",
        "cloud_name": "CRAWLER_DELIVER_CD2_CLOUD_NAME",
        "cloud_account_id": "CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID",
        "auto_mkdir": "CRAWLER_DELIVER_CD2_AUTO_MKDIR",
        "webhook_secret": "CRAWLER_DELIVER_CD2_WEBHOOK_SECRET",
    }
    assert {name: field.env_key for name, field in cd2.items()} == expected_env_keys

    sensitive = {name for name, field in cd2.items() if field.sensitive}
    assert sensitive == {"password", "token", "webhook_secret"}


def test_crawler_cd2_public_config_round_trip_masks_secrets() -> None:
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    cd2_fields = set(FIELD_REGISTRY["crawler_cd2"])
    assert cd2_fields <= set(DEFAULT_PUBLIC_CONFIG_FIELDS["crawler_cd2"])

    settings = SimpleNamespace(
        CRAWLER_DELIVER_CD2_ENABLED=True,
        CRAWLER_SAVE_PATH_CD2="/media/cd2",
        CRAWLER_DELIVER_CD2_MODE="cloudapi",
        CRAWLER_DELIVER_CD2_BASE_URL="http://cd2.local",
        CRAWLER_DELIVER_CD2_TOKEN="super-secret-token",
        CRAWLER_DELIVER_CD2_PASSWORD="super-secret-pass",
        CRAWLER_DELIVER_CD2_WEBHOOK_SECRET="super-secret-hook",
        CRAWLER_DELIVER_CD2_AUTO_MKDIR=True,
    )
    config = AdminConfigEnvCodec().build_public_config(settings)["crawler_cd2"]

    assert config["enabled"] is True
    assert config["save_path"] == "/media/cd2"
    assert config["base_url"] == "http://cd2.local"
    assert config["auto_mkdir"] is True
    # 敏感字段在默认投影里必须被掩码
    assert "super-secret-token" not in str(config["token"])
    assert "super-secret-pass" not in str(config["password"])
    assert "super-secret-hook" not in str(config["webhook_secret"])


def test_cloud115_rapid_frontend_registry_removed_with_legacy_static() -> None:
    """SPA 迁移完成后, 旧 static/admin_config/ 已删除; 前端契约由 Vue 组件保证。"""
    assert not Path("static/admin_config/src/utils/fieldRegistry.js").exists()


# 登记的 default 只在 settings 里取不到值时用来显示；和 Settings 的默认值不一致时，页面会显示一个实际并不生效的值。
# FORWARD_BRIDGE_ALLOW_NO_TOKEN 在 Settings 里是 None（未设置），forward_bridge 把未设置当作不允许，登记成 False 才和实际一致。
_DEFAULT_EXEMPT = {"FORWARD_BRIDGE_ALLOW_NO_TOKEN"}


def _normalize_default(value: object) -> object:
    if value is None or value == "" or value == () or value == []:
        return None
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


def test_registry_defaults_match_settings_defaults() -> None:
    from pydantic_core import PydanticUndefined

    from settings.all import Settings

    mismatches = []
    for section, fields in FIELD_REGISTRY.items():
        for name, field in fields.items():
            if field.env_key in _DEFAULT_EXEMPT:
                continue
            info = Settings.model_fields.get(field.env_key)
            assert info is not None, f"{section}.{name} 登记的 {field.env_key} 不是 Settings 字段"
            settings_default = info.default_factory() if info.default_factory is not None else info.default
            if settings_default is PydanticUndefined:
                settings_default = None
            if _normalize_default(settings_default) != _normalize_default(field.default):
                mismatches.append((section, name, field.env_key, field.default, settings_default))

    assert mismatches == []


def test_emby_wait_interval_is_registered_and_publicly_projected() -> None:
    # 横图回查的间隔原来只能改 .env；配置页的时间线按它画刻度，必须能在页面上看到和修改。
    from services.admin_config.env_codec import AdminConfigEnvCodec
    from services.admin_config.schema import DEFAULT_PUBLIC_CONFIG_FIELDS

    field = FIELD_REGISTRY["settings"]["emby_wait_image_interval"]
    assert field.env_key == "EMBY_WAIT_FOR_IMAGE_INTERVAL"
    assert field.default == 3
    assert field.restart_required is False
    assert "emby_wait_image_interval" in DEFAULT_PUBLIC_CONFIG_FIELDS["settings"]

    config = AdminConfigEnvCodec().build_public_config(SimpleNamespace(EMBY_WAIT_FOR_IMAGE_INTERVAL=5))
    assert config["settings"]["emby_wait_image_interval"] == 5
