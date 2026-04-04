"""Crawler feature for Telegram Bot.

Provides interactive access to the Admin crawler subsystem:
- Search items
- Quick deliver (115 / CD2)
- Trigger run-once crawl

This feature is intentionally lightweight and relies on the same SQLite backend
used by the crawler/admin pages.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

from tg_bot.app.feature_registry import CallbackRegistry, CommandRegistry

if TYPE_CHECKING:
    from tg_bot.callbacks import prefixes as _prefixes
    from tg_bot.features.crawler import handlers as _handlers

    handle_cmd_cdeliver = _handlers.handle_cmd_cdeliver
    handle_cmd_crawler = _handlers.handle_cmd_crawler
    handle_cmd_crun = _handlers.handle_cmd_crun
    handle_cmd_csearch = _handlers.handle_cmd_csearch
    process_crawler_callback = _handlers.process_crawler_callback
    CB_PREFIX = _prefixes.CBPrefix.CRAWLER


def _prefixes_module():
    return import_module("tg_bot.callbacks.prefixes")


def _cb_prefix():
    return _prefixes_module().CBPrefix.CRAWLER


def _handlers_module():
    return import_module("tg_bot.features.crawler.handlers")


async def handle_cmd_cdeliver(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _handlers_module().handle_cmd_cdeliver(chat_id, user_id, chat_type, text)


async def handle_cmd_crawler(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _handlers_module().handle_cmd_crawler(chat_id, user_id, chat_type, text)


async def handle_cmd_crun(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _handlers_module().handle_cmd_crun(chat_id, user_id, chat_type, text)


async def handle_cmd_csearch(chat_id: int, user_id: int, chat_type: str, text: str) -> None:
    return await _handlers_module().handle_cmd_csearch(chat_id, user_id, chat_type, text)


async def process_crawler_callback(cb) -> None:
    return await _handlers_module().process_crawler_callback(cb)


__all__ = [
    "CB_PREFIX",
    "handle_cmd_cdeliver",
    "handle_cmd_crawler",
    "handle_cmd_crun",
    "handle_cmd_csearch",
    "process_crawler_callback",
]


def __getattr__(name: str):
    if name == "CB_PREFIX":
        return _cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def register_callbacks(reg: CallbackRegistry) -> None:
    # Register callback routes under the crawler prefix.
    reg.add_prefix(_cb_prefix(), process_crawler_callback, name="crawler")


def register_commands(
    reg: CommandRegistry,
    *,
    chat_id: int,
    user_id: int,
    chat_type: str,
    args: list[str],
    arg_text: str,
) -> None:
    # CommandRegistry expects zero-arg callables (already closed over context).
    reg.add(["crawler"], lambda: handle_cmd_crawler(chat_id, user_id, chat_type, arg_text))
    reg.add(["csearch"], lambda: handle_cmd_csearch(chat_id, user_id, chat_type, arg_text))
    reg.add(["cdeliver"], lambda: handle_cmd_cdeliver(chat_id, user_id, chat_type, arg_text))
    reg.add(["crun"], lambda: handle_cmd_crun(chat_id, user_id, chat_type, arg_text))
