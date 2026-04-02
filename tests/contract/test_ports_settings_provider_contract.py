from __future__ import annotations

from ports import settings_provider


def test_settings_provider_task_bound_precedence():
    called = {"a": 0, "b": 0}

    def a():
        called["a"] += 1
        return "A"

    def b():
        called["b"] += 1
        return "B"

    settings_provider.set_settings_provider(b)
    token = settings_provider.bind_settings_provider(a)
    try:
        assert settings_provider.get_settings() == "A"
    finally:
        settings_provider.reset_settings_provider(token)

    assert settings_provider.get_settings() == "B"
