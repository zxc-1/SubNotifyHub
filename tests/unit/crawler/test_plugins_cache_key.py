from __future__ import annotations

import crawler.plugins as plugin_module


def test_get_plugins_reuses_cache_when_web_access_config_unchanged(monkeypatch) -> None:
    plugin_module._CACHED.clear()
    created: list[tuple[str, str, str]] = []

    def fake_build_plugins(ctx: dict):
        marker = (
            str(ctx.get("web_access_preheat_enabled") or ""),
            str(ctx.get("web_access_preheat_interval_s") or ""),
            str(ctx.get("network_timeout_s") or ""),
        )
        created.append(marker)
        return {"marker": marker}

    monkeypatch.setattr(plugin_module, "build_plugins", fake_build_plugins)
    svc = object()
    ctx = {
        "_crawler_service": svc,
        "web_access_preheat_enabled": True,
        "web_access_preheat_interval_s": 900.0,
        "network_timeout_s": 25.0,
    }

    plugins1 = plugin_module.get_plugins(ctx)
    plugins2 = plugin_module.get_plugins(dict(ctx))

    assert plugins2 is plugins1
    assert len(created) == 1


def test_get_plugins_rebuilds_cache_when_web_access_preheat_config_changed(monkeypatch) -> None:
    plugin_module._CACHED.clear()
    created: list[tuple[str, str, str]] = []

    def fake_build_plugins(ctx: dict):
        marker = (
            str(ctx.get("web_access_preheat_enabled") or ""),
            str(ctx.get("web_access_preheat_interval_s") or ""),
            str(ctx.get("network_timeout_s") or ""),
        )
        created.append(marker)
        return {"marker": marker}

    monkeypatch.setattr(plugin_module, "build_plugins", fake_build_plugins)
    svc = object()
    ctx_v1 = {
        "_crawler_service": svc,
        "web_access_preheat_enabled": True,
        "web_access_preheat_interval_s": 900.0,
        "network_timeout_s": 25.0,
    }
    ctx_v2 = {
        "_crawler_service": svc,
        "web_access_preheat_enabled": True,
        "web_access_preheat_interval_s": 480.0,
        "network_timeout_s": 25.0,
    }

    plugins1 = plugin_module.get_plugins(ctx_v1)
    plugins2 = plugin_module.get_plugins(ctx_v2)

    assert plugins2 is not plugins1
    assert created == [
        ("True", "900.0", "25.0"),
        ("True", "480.0", "25.0"),
    ]


def test_get_plugins_rebuilds_cache_when_circuit_policy_changed(monkeypatch) -> None:
    plugin_module._CACHED.clear()
    created: list[tuple[str, str]] = []

    def fake_build_plugins(ctx: dict):
        marker = (
            str(ctx.get("crawler_circuit_fail_threshold") or ""),
            str(ctx.get("crawler_circuit_cool_down_s") or ""),
        )
        created.append(marker)
        return {"marker": marker}

    monkeypatch.setattr(plugin_module, "build_plugins", fake_build_plugins)
    svc = object()
    ctx_v1 = {
        "_crawler_service": svc,
        "crawler_circuit_fail_threshold": 4,
        "crawler_circuit_cool_down_s": 60.0,
    }
    ctx_v2 = {
        "_crawler_service": svc,
        "crawler_circuit_fail_threshold": 6,
        "crawler_circuit_cool_down_s": 60.0,
    }

    plugins1 = plugin_module.get_plugins(ctx_v1)
    plugins2 = plugin_module.get_plugins(ctx_v2)

    assert plugins2 is not plugins1
    assert created == [("4", "60.0"), ("6", "60.0")]


def test_get_plugins_rebuilds_cache_when_web_access_runtime_timeout_changed(monkeypatch) -> None:
    plugin_module._CACHED.clear()
    created: list[tuple[str, str, str]] = []

    def fake_build_plugins(ctx: dict):
        marker = (
            str(ctx.get("web_access_preheat_enabled") or ""),
            str(ctx.get("web_access_preheat_interval_s") or ""),
            str(ctx.get("network_timeout_s") or ""),
        )
        created.append(marker)
        return {"marker": marker}

    monkeypatch.setattr(plugin_module, "build_plugins", fake_build_plugins)
    svc = object()
    ctx_v1 = {
        "_crawler_service": svc,
        "web_access_preheat_enabled": True,
        "web_access_preheat_interval_s": 900.0,
        "network_timeout_s": 25.0,
    }
    ctx_v2 = {
        "_crawler_service": svc,
        "web_access_preheat_enabled": True,
        "web_access_preheat_interval_s": 900.0,
        "network_timeout_s": 45.0,
    }

    plugins1 = plugin_module.get_plugins(ctx_v1)
    plugins2 = plugin_module.get_plugins(ctx_v2)

    assert plugins2 is not plugins1
    assert created == [
        ("True", "900.0", "25.0"),
        ("True", "900.0", "45.0"),
    ]


def test_get_plugins_rebuilds_cache_when_network_user_agent_changed(monkeypatch) -> None:
    plugin_module._CACHED.clear()
    created: list[str] = []

    def fake_build_plugins(ctx: dict):
        marker = str(ctx.get("network_user_agent") or "")
        created.append(marker)
        return {"marker": marker}

    monkeypatch.setattr(plugin_module, "build_plugins", fake_build_plugins)
    svc = object()
    ctx_v1 = {
        "_crawler_service": svc,
        "network_user_agent": "UA-1",
    }
    ctx_v2 = {
        "_crawler_service": svc,
        "network_user_agent": "UA-2",
    }

    plugins1 = plugin_module.get_plugins(ctx_v1)
    plugins2 = plugin_module.get_plugins(ctx_v2)

    assert plugins2 is not plugins1
    assert created == ["UA-1", "UA-2"]


def test_get_plugins_rebuilds_cache_when_section_map_changed(monkeypatch) -> None:
    plugin_module._CACHED.clear()
    created: list[str] = []

    def fake_build_plugins(ctx: dict):
        marker = str(ctx.get("sehuatang_section_map") or {})
        created.append(marker)
        return {"marker": marker}

    monkeypatch.setattr(plugin_module, "build_plugins", fake_build_plugins)
    svc = object()
    ctx_v1 = {
        "_crawler_service": svc,
        "sehuatang_section_map": {"国产原创": 2},
    }
    ctx_v2 = {
        "_crawler_service": svc,
        "sehuatang_section_map": {"国产原创": 22},
    }

    plugins1 = plugin_module.get_plugins(ctx_v1)
    plugins2 = plugin_module.get_plugins(ctx_v2)

    assert plugins2 is not plugins1
    assert created == [
        "{'国产原创': 2}",
        "{'国产原创': 22}",
    ]
