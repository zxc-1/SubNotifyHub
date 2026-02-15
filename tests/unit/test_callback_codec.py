import os

import pytest

from settings.runtime import reload_settings, set_settings


@pytest.fixture(autouse=True)
def reset_settings_cache():
    """Reset settings cache before and after each test."""
    # Clear any cached settings
    set_settings(None)
    yield
    # Cleanup after test
    set_settings(None)
    # Remove test env vars
    os.environ.pop("TG_BOT_DB_PATH", None)
    os.environ.pop("TG_CALLBACK_MAX_LEN", None)


def test_callback_pack_no_params_backward_compat(tmp_path):
    os.environ["TG_BOT_DB_PATH"] = str(tmp_path / "tg_bot_test.db")
    # Ensure settings reflect env overrides.
    reload_settings()

    from tg_bot.common.callback_codec import pack, unpack

    s1 = pack("H:", "menu", None)
    s2 = pack("H:", "menu", {})
    assert s1 == "H:menu"
    assert s2 == "H:menu"

    d = unpack(s1)
    assert d.prefix == "H:"
    assert d.op == "menu"
    assert d.params == {}


def test_callback_pack_with_params_and_tokenization(tmp_path):
    os.environ["TG_BOT_DB_PATH"] = str(tmp_path / "tg_bot_test.db")

    # 1) Normal (no tokenization)
    os.environ["TG_CALLBACK_MAX_LEN"] = "64"
    reload_settings()
    from tg_bot.common.callback_codec import pack, unpack

    s = pack("H:", "toggle", {"token": "abc", "idx": "10"})
    assert s == "H:toggle?idx=10&token=abc&v=1"
    d = unpack(s)
    assert d.prefix == "H:"
    assert d.op == "toggle"
    assert d.params.get("token") == "abc"
    assert d.params.get("idx") == "10"
    assert d.params.get("v") == "1"

    # 2) Force tokenization
    os.environ["TG_CALLBACK_MAX_LEN"] = "18"
    reload_settings()
    s2 = pack("H:", "toggle", {"token": "abc", "idx": "10"})
    assert s2.startswith("H:toggle?")
    assert "tok=" in s2

    d2 = unpack(s2)
    assert d2.prefix == "H:"
    assert d2.op == "toggle"
    assert d2.params.get("token") == "abc"
    assert d2.params.get("idx") == "10"
    assert d2.params.get("v") == "1"
