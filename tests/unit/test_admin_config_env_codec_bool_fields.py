from __future__ import annotations

from types import SimpleNamespace

from services.admin_config.env_codec import AdminConfigEnvCodec


def test_admin_config_env_codec_decodes_string_false_bool_fields() -> None:
    codec = AdminConfigEnvCodec()
    settings = SimpleNamespace(NOTIFIER_SEND_PARALLEL="0", NOTIFIER_SEND_REQUIRE_ALL="false")

    config = codec.build_public_config(
        settings,
        projection_fields={
            "notifier": (
                "notifier_parallel",
                "notifier_require_all",
            )
        },
    )

    assert config["notifier"] == {
        "notifier_parallel": False,
        "notifier_require_all": False,
    }
