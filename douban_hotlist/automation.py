"""Global policies for hotlist-created subscriptions: per-round cap, TMDB blacklist and Emby presence.

The blacklist and the Emby check apply to every hotlist creation; the cap only limits automatic polling rounds.
Defaults keep the previous behaviour: no cap and no Emby lookup.

Everything here, the TMDB charts and the round history, sits behind HOTLIST_AUTOMATION_ENABLED (off by default):
while it is off the hotlist behaves as before, without reading the settings file or the automation tables.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from core.data_paths import resolve_file_with_data_fallback
from core.storage.fs import load_json, save_json
from settings.runtime import get_settings

from . import emby_presence, store_automation_ops

BLACKLISTED = "blacklisted"
EMBY_EXISTS = "emby_exists"
EMBY_UNAVAILABLE = "emby_unavailable"
ROUND_LIMIT = "round_limit"
# Outcomes decided before any subscription request; they keep their own reason instead of a backend failure label.
ADMISSION_REASONS = frozenset({BLACKLISTED, EMBY_EXISTS, EMBY_UNAVAILABLE})
DEFAULT_SETTINGS = {"max_create_per_round": 0, "skip_existing_emby": False}
_MAX_CREATE_PER_ROUND = 1000


class AutomationSettingsError(ValueError):
    """The submitted hotlist automation settings are invalid."""


def enabled() -> bool:
    """HOTLIST_AUTOMATION_ENABLED; callers go through automation.enabled() so tests can switch it per case."""
    return bool(getattr(get_settings(), "HOTLIST_AUTOMATION_ENABLED", False))


def _settings_path() -> Path:
    return resolve_file_with_data_fallback("/data/hotlist/automation.json", fallback_name="hotlist/automation.json")[0]


def validate_settings(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict) or set(payload) - set(DEFAULT_SETTINGS):
        raise AutomationSettingsError("只支持 max_create_per_round 和 skip_existing_emby")
    merged = {**DEFAULT_SETTINGS, **payload}
    limit, skip = merged["max_create_per_round"], merged["skip_existing_emby"]
    if type(limit) is not int or not 0 <= limit <= _MAX_CREATE_PER_ROUND:
        raise AutomationSettingsError(f"max_create_per_round 必须是 0–{_MAX_CREATE_PER_ROUND} 的整数，0 表示不限")
    if type(skip) is not bool:
        raise AutomationSettingsError("skip_existing_emby 必须是布尔值")
    return {"max_create_per_round": limit, "skip_existing_emby": skip}


def load_settings() -> dict[str, Any]:
    if not enabled():
        return dict(DEFAULT_SETTINGS)
    path = _settings_path()
    stored = load_json(path, {}) if path.exists() else {}
    try:
        return validate_settings(stored)
    except AutomationSettingsError:
        return dict(DEFAULT_SETTINGS)


def save_settings(payload: Any) -> dict[str, Any]:
    normalized = validate_settings(payload)
    path = _settings_path()
    if not save_json(path, normalized):
        raise OSError(f"无法保存热榜自动订阅设置: {path}")
    return normalized


@dataclass
class RoundBudget:
    """Creation slots shared by one polling pass over every list; 0 means unlimited."""

    limit: int
    used: int = 0
    reserved: int = 0

    def reserve(self) -> bool:
        if self.limit and self.used + self.reserved >= self.limit:
            return False
        self.reserved += 1
        return True

    def release(self, *, used: bool) -> None:
        self.reserved -= 1
        self.used += int(used)


_budget: ContextVar[RoundBudget | None] = ContextVar("hotlist_round_budget", default=None)


@contextmanager
def poll_round() -> Iterator[RoundBudget]:
    current = _budget.get()
    if current is not None:
        yield current
        return
    token = _budget.set(RoundBudget(load_settings()["max_create_per_round"]))
    try:
        yield _budget.get()
    finally:
        _budget.reset(token)


@contextmanager
def creation_slot(*, manual: bool) -> Iterator[Any]:
    """Yield a recorder for submitted creations, or None when this automatic round's cap is used up."""
    budget = None if manual else _budget.get()
    if budget is not None and not budget.reserve():
        yield None
        return
    submitted = []
    try:
        yield submitted.append
    finally:
        if budget is not None:
            budget.release(used=any(submitted))


async def admission(*, tmdb_id: int, media_type: str) -> tuple[bool, str] | None:
    """Decide before contacting the subscription backend; None lets creation proceed."""
    if not enabled():
        return None
    if store_automation_ops.is_blacklisted(media_type=media_type, tmdb_id=tmdb_id):
        return False, BLACKLISTED
    if load_settings()["skip_existing_emby"]:
        present = await emby_presence.exists(media_type=media_type, tmdb_id=tmdb_id)
        if present is None:
            return False, EMBY_UNAVAILABLE
        if present:
            return True, EMBY_EXISTS
    return None


__all__ = [
    "ADMISSION_REASONS",
    "BLACKLISTED",
    "EMBY_EXISTS",
    "EMBY_UNAVAILABLE",
    "ROUND_LIMIT",
    "AutomationSettingsError",
    "admission",
    "creation_slot",
    "enabled",
    "load_settings",
    "poll_round",
    "save_settings",
    "validate_settings",
]
