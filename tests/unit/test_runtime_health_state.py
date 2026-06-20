from __future__ import annotations

from settings.all import Settings
from settings.runtime import set_settings
from settings.runtime_health import (
    get_settings_load_errors,
    in_safe_mode,
    record_settings_build_failure,
    record_settings_build_success,
)


def test_set_settings_with_valid_settings_clears_stale_safe_mode() -> None:
    baseline = Settings(_env_file=None)  # type: ignore[call-arg]
    record_settings_build_failure(["broken_env"])

    try:
        assert in_safe_mode() is True

        set_settings(Settings(_env_file=None, LOG_LEVEL="DEBUG"))  # type: ignore[call-arg]

        assert in_safe_mode() is False
        assert get_settings_load_errors() == []
    finally:
        set_settings(None)
        record_settings_build_success(baseline)
