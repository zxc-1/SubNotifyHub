"""TypeHub feature: disambiguation UI when multiple actionable types appear.

Policy (v8):
- Only actionable types count: share / offline / hdhive.
- When >=2 types exist, bot shows a selection card (default: no-op).
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

from core.logging import get_biz_logger

if TYPE_CHECKING:
    from tg_bot.callbacks import prefixes as _prefixes
    from tg_bot.features.type_hub import callbacks as _callbacks

    process_type_hub_callback = _callbacks.process_type_hub_callback
    TYPE_HUB_CB_PREFIX = _prefixes.CBPrefix.TYPE_HUB

biz = get_biz_logger(__name__)


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _callbacks_module():
    return import_module("tg_bot.features.type_hub.callbacks")


def _type_hub_cb_prefix():
    return _prefixes_module().CBPrefix.TYPE_HUB


async def process_type_hub_callback(cb) -> None:
    return await _callbacks_module().process_type_hub_callback(cb)


__all__ = [
    "TYPE_HUB_CB_PREFIX",
    "process_type_hub_callback",
]


def __getattr__(name: str):
    if name == "TYPE_HUB_CB_PREFIX":
        return _type_hub_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def register_callbacks(reg) -> None:
    reg.add_prefix(_type_hub_cb_prefix(), process_type_hub_callback, name="type_hub")
