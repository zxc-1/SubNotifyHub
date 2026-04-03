from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .all import Settings

_SETTINGS_LAST_GOOD: Settings | None = None
_SETTINGS_LOAD_ERRORS: list[str] = []
_SETTINGS_SAFE_MODE: bool = False


def get_settings_last_good() -> Settings | None:
    return _SETTINGS_LAST_GOOD


def set_settings_last_good(settings: Settings | None) -> None:
    global _SETTINGS_LAST_GOOD
    _SETTINGS_LAST_GOOD = settings


def get_settings_load_errors() -> list[str]:
    return list(_SETTINGS_LOAD_ERRORS)


def set_settings_load_errors(errors: list[str]) -> None:
    global _SETTINGS_LOAD_ERRORS
    _SETTINGS_LOAD_ERRORS = list(errors)


def in_safe_mode() -> bool:
    return bool(_SETTINGS_SAFE_MODE)


def set_safe_mode(flag: bool) -> None:
    global _SETTINGS_SAFE_MODE
    _SETTINGS_SAFE_MODE = bool(flag)
