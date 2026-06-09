"""Unit tests for AdminConfigEnvCodec reveal_secrets mode.

**Feature: config-secret-migration**

Tests for:
- read_field_value(reveal_secrets=True) returns plaintext for sensitive fields
- read_field_value default (reveal_secrets=False) keeps masking behavior
- build_public_config(reveal_secrets=True) propagates plaintext through projection
"""

from types import SimpleNamespace

from services.admin_config.env_codec import AdminConfigEnvCodec


def _settings(**kw):
    base = {
        "EMBY_API_KEY": "abcdefghijklmnop",  # >8 chars -> would mask to abcd****mnop
        "TG_BOT_TOKEN": "1234567890:secrettoken",
        "EMBY_BASE_URL": "http://emby.local:8096",
    }
    base.update(kw)
    return SimpleNamespace(**base)


class TestReadFieldValueReveal:
    def test_default_masks_sensitive(self):
        codec = AdminConfigEnvCodec()
        val = codec.read_field_value(_settings(), section="settings", field_name="emby_api_key")
        assert "*" in str(val)
        assert val != "abcdefghijklmnop"

    def test_reveal_returns_plaintext(self):
        codec = AdminConfigEnvCodec()
        val = codec.read_field_value(_settings(), section="settings", field_name="emby_api_key", reveal_secrets=True)
        assert val == "abcdefghijklmnop"

    def test_reveal_does_not_affect_nonsensitive(self):
        codec = AdminConfigEnvCodec()
        val = codec.read_field_value(_settings(), section="settings", field_name="emby_base_url", reveal_secrets=True)
        assert val == "http://emby.local:8096"


class TestBuildPublicConfigReveal:
    def test_reveal_propagates_plaintext(self):
        codec = AdminConfigEnvCodec()
        projection = {"settings": ("emby_base_url", "emby_api_key"), "telegram": ("bot_token",)}
        cfg = codec.build_public_config(_settings(), projection_fields=projection, reveal_secrets=True)
        assert cfg["settings"]["emby_api_key"] == "abcdefghijklmnop"
        assert cfg["telegram"]["bot_token"] == "1234567890:secrettoken"

    def test_default_masks_in_projection(self):
        codec = AdminConfigEnvCodec()
        projection = {"settings": ("emby_base_url", "emby_api_key")}
        cfg = codec.build_public_config(_settings(), projection_fields=projection)
        assert "*" in str(cfg["settings"]["emby_api_key"])
