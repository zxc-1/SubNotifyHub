from __future__ import annotations

from settings.all import Settings
from settings.runtime import bind_settings, reset_settings, set_settings
from settings.timeouts import TimeoutCategory, get_timeout


def test_injected_timeout_settings_take_precedence_over_call_site_default(monkeypatch):
    monkeypatch.delenv("TIMEOUT_HTTP_DEFAULT", raising=False)

    token = bind_settings(Settings(_env_file=None, TIMEOUT_HTTP_DEFAULT=22.0))  # type: ignore[call-arg]
    try:
        assert get_timeout(TimeoutCategory.HTTP_DEFAULT, default=99.0) == 22.0
    finally:
        reset_settings(token)


def test_global_timeout_settings_take_precedence_over_call_site_default(monkeypatch):
    monkeypatch.delenv("TIMEOUT_HTTP_DEFAULT", raising=False)

    try:
        set_settings(Settings(_env_file=None, TIMEOUT_HTTP_DEFAULT=22.0))  # type: ignore[call-arg]

        assert get_timeout(TimeoutCategory.HTTP_DEFAULT, default=99.0) == 22.0
    finally:
        set_settings(None)
