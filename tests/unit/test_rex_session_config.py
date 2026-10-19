from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from services.admin_config.env_codec import AdminConfigEnvCodec
from services.admin_config.field_registry import FIELD_REGISTRY, build_env_key_mapping
from services.admin_config.usecases import AdminConfigUsecase
from settings.all import Settings


def test_rex_session_policy_defaults_are_public_and_match_settings():
    settings = Settings(_env_file=None)
    config = AdminConfigEnvCodec().build_public_config(SimpleNamespace())["forward"]
    assert settings.REX_SESSION_TTL_DAYS == config["rex_session_ttl_days"] == 30
    assert settings.REX_SESSION_AUTO_RENEW is config["rex_session_auto_renew"] is True
    assert FIELD_REGISTRY["forward"]["rex_session_ttl_days"].env_key == "REX_SESSION_TTL_DAYS"
    assert FIELD_REGISTRY["forward"]["rex_session_auto_renew"].env_key == "REX_SESSION_AUTO_RENEW"
    assert FIELD_REGISTRY["forward"]["rex_session_ttl_days"].restart_required is False


@pytest.mark.parametrize("value", [1, 30, 365, "7"])
def test_rex_ttl_accepts_integer_days_in_range(value):
    assert AdminConfigEnvCodec().validate_field_value(section="forward", field_name="rex_session_ttl_days", value=value) is None
    assert Settings(_env_file=None, REX_SESSION_TTL_DAYS=value).REX_SESSION_TTL_DAYS == int(value)


@pytest.mark.parametrize("value", [0, -1, 366, True, 1.5, "", "oops", "²", None])
def test_rex_ttl_rejects_invalid_value_before_persisting(value):
    codec = AdminConfigEnvCodec()
    assert codec.validate_field_value(section="forward", field_name="rex_session_ttl_days", value=value) == "forward.rex_session_ttl_days"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, REX_SESSION_TTL_DAYS=value)


def test_save_mapping_keeps_rex_policy_in_forward_section():
    usecase = AdminConfigUsecase(settings_provider=lambda: SimpleNamespace(), config_key_mapping=build_env_key_mapping())
    changes, changed, unknown = usecase._collect_env_changes(
        payload={"forward": {"rex_session_ttl_days": 7, "rex_session_auto_renew": False}}, old_env={}, user="test-user"
    )
    assert changes == {"REX_SESSION_TTL_DAYS": "7", "REX_SESSION_AUTO_RENEW": "0"}
    assert set(changed) == set(changes)
    assert unknown == []
