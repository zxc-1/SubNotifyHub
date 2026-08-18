from __future__ import annotations

import pytest


def test_cookie_without_explicit_switch_enables_115_delivery() -> None:
    from services.crawler.delivery_availability import resolve_115_delivery_enabled

    assert resolve_115_delivery_enabled(explicit_value=None, cookie_configured=True) is True


def test_explicit_zero_disables_115_even_when_cookie_exists() -> None:
    from services.crawler.delivery_availability import resolve_115_delivery_enabled

    assert resolve_115_delivery_enabled(explicit_value="0", cookie_configured=True) is False


def test_explicit_one_without_cookie_does_not_claim_115_is_ready() -> None:
    from services.crawler.delivery_availability import resolve_115_delivery_enabled

    assert resolve_115_delivery_enabled(explicit_value="1", cookie_configured=False) is False


def test_default_provider_falls_back_to_enabled_provider() -> None:
    from services.crawler.delivery_availability import resolve_default_provider

    config = {
        "deliver_defaults": {"target": "115"},
        "deliver_115": {"enabled": False},
        "deliver_cd2": {"enabled": True},
    }

    assert resolve_default_provider(config) == "cd2"


def test_default_provider_is_none_when_no_provider_is_enabled() -> None:
    from services.crawler.delivery_availability import resolve_default_provider

    config = {
        "deliver_defaults": {"target": "115"},
        "deliver_115": {"enabled": False},
        "deliver_cd2": {"enabled": False},
    }

    assert resolve_default_provider(config) is None


def test_load_crawler_config_uses_same_effective_115_state(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config

    monkeypatch.setattr(crawler_config, "read_115_delivery_state", lambda: (None, True))
    monkeypatch.setattr(crawler_config, "read_override_file", lambda: {})

    cfg = crawler_config.load_crawler_config()

    assert cfg.deliver_115_enabled is True
