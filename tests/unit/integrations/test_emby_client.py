from integrations.emby.client import EmbyConfig


def test_emby_config_blank_values_are_not_configured() -> None:
    assert EmbyConfig(base_url="   ", api_key="k").configured is False
    assert EmbyConfig(base_url="http://emby.local", api_key="   ").configured is False
