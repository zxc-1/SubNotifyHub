"""HDHive feature slice."""

from importlib import import_module
from typing import TYPE_CHECKING

from core.logging import get_biz_logger

if TYPE_CHECKING:
    from tg_bot.callbacks import prefixes as _prefixes
    from tg_bot.features.hdhive import callbacks as _callbacks
    from tg_bot.features.hdhive import handlers as _handlers

    process_hdhive_callback = _callbacks.process_hdhive_callback
    handle_hdhive_link = _handlers.handle_hdhive_link
    handle_hdhive_link_result = _handlers.handle_hdhive_link_result
    is_hdhive_url = _handlers.is_hdhive_url
    HDHIVE_CB_PREFIX = _prefixes.CBPrefix.HDHIVE

biz = get_biz_logger(__name__)


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _hdhive_cb_prefix():
    return _prefixes_module().CBPrefix.HDHIVE


def _callbacks_module():
    return import_module("tg_bot.features.hdhive.callbacks")


def _handlers_module():
    return import_module("tg_bot.features.hdhive.handlers")


async def process_hdhive_callback(cb) -> None:
    return await _callbacks_module().process_hdhive_callback(cb)


async def handle_hdhive_link(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    edit_message_id: int | None = None,
) -> bool:
    return await _handlers_module().handle_hdhive_link(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        url=url,
        edit_message_id=edit_message_id,
    )


async def handle_hdhive_link_result(
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    url: str,
    edit_message_id: int | None = None,
):
    return await _handlers_module().handle_hdhive_link_result(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        url=url,
        edit_message_id=edit_message_id,
    )


def is_hdhive_url(url: str) -> bool:
    return _handlers_module().is_hdhive_url(url)


__all__ = [
    "HDHIVE_CB_PREFIX",
    "process_hdhive_callback",
    "handle_hdhive_link",
    "handle_hdhive_link_result",
    "is_hdhive_url",
]


def __getattr__(name: str):
    if name == "HDHIVE_CB_PREFIX":
        return _hdhive_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def register_callbacks(reg) -> None:
    reg.add_prefix(_hdhive_cb_prefix(), process_hdhive_callback, name="hdhive")


# NOTE:
# v8 routing policy: "先算 type_count 再决定触发哪个处理器".
# To prevent "handler 抢跑" (auto-trigger before user chooses), HDHive is no longer
# registered as a generic url_handler. Router will explicitly invoke
# handle_hdhive_link() when appropriate.
