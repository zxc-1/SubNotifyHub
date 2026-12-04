from __future__ import annotations

from types import ModuleType, SimpleNamespace

from services.forward.usecases import ForwardUsecase


def test_forward_usecase_parses_allow_no_token_false_string(monkeypatch):
    settings = SimpleNamespace(
        FORWARD_BRIDGE_ENABLED=True,
        FORWARD_BRIDGE_SUB_CACHE_TTL=600,
        FORWARD_BRIDGE_DEBUG=False,
        ENABLE_SEASON_FILTER=False,
        FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=False,
        FORWARD_BRIDGE_TOKEN="",
        FORWARD_BRIDGE_ALLOW_NO_TOKEN="false",
        MEDIAHELP_BASE="http://mediahelp.local",
        MEDIAHELP_LOGIN_USERNAME="demo",
        MEDIAHELP_LOGIN_PASSWORD="secret",
    )
    monkeypatch.setattr("services.forward.usecases.get_settings", lambda: settings)

    http_client = ModuleType("forward_bridge.http_client")
    http_client.have_token = lambda: False
    sub_cache = ModuleType("forward_bridge.sub_cache")
    sub_cache.get_cached_count = lambda: 0

    monkeypatch.setitem(__import__("sys").modules, "forward_bridge.http_client", http_client)
    monkeypatch.setitem(__import__("sys").modules, "forward_bridge.sub_cache", sub_cache)

    usecase = ForwardUsecase()

    config = usecase.get_config()
    status = usecase.get_status()

    assert config.allow_no_token is False
    assert status.bridge_ok is False


def test_forward_usecase_preserves_zero_sub_cache_ttl(monkeypatch):
    settings = SimpleNamespace(
        FORWARD_BRIDGE_ENABLED=True,
        FORWARD_BRIDGE_SUB_CACHE_TTL=0,
        FORWARD_BRIDGE_DEBUG=False,
        ENABLE_SEASON_FILTER=False,
        FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=False,
        FORWARD_BRIDGE_TOKEN="",
        FORWARD_BRIDGE_ALLOW_NO_TOKEN=True,
        MEDIAHELP_BASE="http://mediahelp.local",
        MEDIAHELP_LOGIN_USERNAME="admin",
        MEDIAHELP_LOGIN_PASSWORD="password",
    )
    monkeypatch.setattr("services.forward.usecases.get_settings", lambda: settings)

    http_client = ModuleType("forward_bridge.http_client")
    http_client.have_token = lambda: False
    sub_cache = ModuleType("forward_bridge.sub_cache")
    sub_cache.get_cached_count = lambda: 0

    monkeypatch.setitem(__import__("sys").modules, "forward_bridge.http_client", http_client)
    monkeypatch.setitem(__import__("sys").modules, "forward_bridge.sub_cache", sub_cache)

    usecase = ForwardUsecase()

    config = usecase.get_config()

    assert config.sub_cache_ttl == 0


def test_forward_usecase_parses_false_string_bool_fields(monkeypatch):
    settings = SimpleNamespace(
        FORWARD_BRIDGE_ENABLED="false",
        FORWARD_BRIDGE_SUB_CACHE_TTL=600,
        FORWARD_BRIDGE_DEBUG="false",
        ENABLE_SEASON_FILTER="false",
        FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY="false",
        FORWARD_BRIDGE_TOKEN="",
        FORWARD_BRIDGE_ALLOW_NO_TOKEN=True,
        MEDIAHELP_BASE="http://mediahelp.local",
        MEDIAHELP_LOGIN_USERNAME="admin",
        MEDIAHELP_LOGIN_PASSWORD="password",
    )
    monkeypatch.setattr("services.forward.usecases.get_settings", lambda: settings)

    config = ForwardUsecase().get_config()

    assert config.enabled is False
    assert config.debug is False
    assert config.season_filter is False
    assert config.allow_public_notify is False


def test_forward_config_does_not_carry_the_mediahelp_password(monkeypatch):
    # 没有调用方用这个配置里的密码；连部分遮挡（首尾各 4 位）都不该带
    import dataclasses

    settings = SimpleNamespace(MEDIAHELP_BASE="http://mediahelp.local", MEDIAHELP_LOGIN_USERNAME="admin", MEDIAHELP_LOGIN_PASSWORD="Zq7x-not-shown-Kp9w")
    monkeypatch.setattr("services.forward.usecases.get_settings", lambda: settings)

    config = ForwardUsecase().get_config()

    assert not [f.name for f in dataclasses.fields(config) if "password" in f.name]
    assert "Zq7x" not in repr(config) and "Kp9w" not in repr(config)
