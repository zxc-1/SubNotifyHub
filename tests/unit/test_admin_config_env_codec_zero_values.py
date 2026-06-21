from types import SimpleNamespace

from services.admin_config.env_codec import AdminConfigEnvCodec


def test_admin_config_env_codec_preserves_zero_int_fields() -> None:
    codec = AdminConfigEnvCodec()
    settings = SimpleNamespace(DEDUP_TTL_SECONDS=0, NOTIFIER_RETRY_BACKOFF_BASE=0.0)

    config = codec.build_public_config(
        settings,
        projection_fields={
            "notifier": ("notifier_backoff_base", "dedup_ttl"),
            "settings": (),
        },
    )

    assert config["notifier"]["notifier_backoff_base"] == 0.0
    assert config["notifier"]["dedup_ttl"] == 0


def test_admin_config_env_codec_preserves_zero_string_fields() -> None:
    codec = AdminConfigEnvCodec()
    settings = SimpleNamespace(TG_BOT_MODE=0)

    config = codec.build_public_config(
        settings,
        projection_fields={
            "telegram": ("bot_mode",),
        },
    )

    assert config["telegram"]["bot_mode"] == "0"
