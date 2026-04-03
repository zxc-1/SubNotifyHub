from __future__ import annotations

from .all import Settings

_SETTINGS_LAST_GOOD: Settings | None = None
_SETTINGS_LOAD_ERRORS: list[str] = []
_SETTINGS_SAFE_MODE: bool = False


def get_settings_load_errors() -> list[str]:
    return list(_SETTINGS_LOAD_ERRORS)


def in_safe_mode() -> bool:
    return bool(_SETTINGS_SAFE_MODE)


def get_last_good_settings() -> Settings | None:
    return _SETTINGS_LAST_GOOD


def record_settings_build_success(settings: Settings) -> None:
    global _SETTINGS_LAST_GOOD, _SETTINGS_LOAD_ERRORS, _SETTINGS_SAFE_MODE

    _SETTINGS_LAST_GOOD = settings
    _SETTINGS_LOAD_ERRORS = []
    _SETTINGS_SAFE_MODE = False


def record_settings_build_failure(errors: list[str]) -> None:
    global _SETTINGS_LOAD_ERRORS, _SETTINGS_SAFE_MODE

    _SETTINGS_LOAD_ERRORS = list(errors)
    _SETTINGS_SAFE_MODE = True
