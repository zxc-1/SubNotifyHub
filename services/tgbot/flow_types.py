from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class TgBotSettingsSaveState:
    request: Any = None
    wants_json: bool = False
    form: Any = None
    env_path: Any = None
    old_env: dict[str, str] = field(default_factory=dict)
    new_env: dict[str, str] = field(default_factory=dict)
    changed_keys: list[str] = field(default_factory=list)
    settings: Any = None
    reload_failed: bool = False
    error_response: Any = None
    response: Any = None
    title: str = ""
    body: str = ""


__all__ = ["TgBotSettingsSaveState"]
