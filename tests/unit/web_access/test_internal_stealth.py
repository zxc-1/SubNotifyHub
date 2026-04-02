from __future__ import annotations

from web_access.internal_stealth import apply_internal_stealth_defaults


def test_internal_stealth_defaults_add_browser_like_headers_and_profile_dir(monkeypatch) -> None:
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    monkeypatch.setenv("TZ", "Asia/Shanghai")

    config, headers, strategies = apply_internal_stealth_defaults(
        "cloakbrowser",
        "x1080x-main",
        {},
        {"X-Test": "1"},
    )

    assert len(strategies) == 6
    assert headers["Accept-Language"].startswith("zh-CN")
    assert headers["DNT"] == "1"
    assert headers["Upgrade-Insecure-Requests"] == "1"
    assert config["timezone_id"] == "Asia/Shanghai"
    assert config["persistent_context"] is True
    assert "user_data_dir" in config
