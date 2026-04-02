from __future__ import annotations

import asyncio
from types import SimpleNamespace

from tests.unit.test_app_dispatch_message_live_router_pr101 import (
    MESSAGE_PATH,
    _load_dispatch_message_with_fake_router_modules,
)
from tests.unit.test_app_text_handlers_live_exports_pr98 import (
    MODULE_PATH as TEXT_HANDLERS_PATH,
)
from tests.unit.test_app_text_handlers_live_exports_pr98 import (
    _load_text_handlers_with_fake_modules,
)
from tests.unit.test_app_text_router_live_handlers_pr99 import (
    MODULE_PATH as TEXT_ROUTER_PATH,
)
from tests.unit.test_app_text_router_live_handlers_pr99 import (
    _load_text_router_with_fake_handlers,
)


def test_dispatch_message_uses_direct_command_and_text_router_submodules(monkeypatch) -> None:
    message_module, command_router_module, text_router_module = _load_dispatch_message_with_fake_router_modules(monkeypatch)
    seen: list[str] = []
    app_pkg = __import__("sys").modules["tg_bot.app"]

    async def _stale_command(*args, **kwargs):
        seen.append("stale-command")

    async def _live_command(*args, **kwargs):
        seen.append("live-command")

    async def _stale_text(*args, **kwargs):
        seen.append("stale-text")

    async def _live_text(*args, **kwargs):
        seen.append("live-text")

    app_pkg.command_router = SimpleNamespace(handle_command=_stale_command)
    app_pkg.text_router = SimpleNamespace(handle_text=_stale_text)
    command_router_module.handle_command = _live_command
    text_router_module.handle_text = _live_text

    message_module.parse_incoming_text = lambda text: {"kind": "cmd", "cmd": "/run", "args": [], "arg_text": ""} if text.startswith("/") else {}

    asyncio.run(
        message_module.dispatch_message_payload(
            update_id="u-1",
            msg={"message_id": 1},
            text="/run",
            chat_id=101,
            user_id=202,
            chat_type="private",
        )
    )
    asyncio.run(
        message_module.dispatch_message_payload(
            update_id="u-2",
            msg={"message_id": 2},
            text="hello",
            chat_id=303,
            user_id=404,
            chat_type="private",
        )
    )

    assert seen == ["live-command", "live-text"]


def test_text_router_uses_direct_text_handlers_submodule(monkeypatch) -> None:
    text_router, text_handlers = _load_text_router_with_fake_handlers(monkeypatch)
    seen: list[str] = []
    app_pkg = __import__("sys").modules["tg_bot.app"]

    async def _stale_share(*args, **kwargs):
        seen.append("stale-share")

    async def _live_share(*args, **kwargs):
        seen.append("live-share")

    app_pkg.text_handlers = SimpleNamespace(handle_share=_stale_share)
    text_handlers.handle_share = _live_share

    asyncio.run(text_router.handle_text(chat_id=1, user_id=2, chat_type="private", parsed={"kind": "share"}))

    assert seen == ["live-share"]


def test_text_handlers_uses_direct_router_and_handler_submodules(monkeypatch) -> None:
    text_handlers, modules = _load_text_handlers_with_fake_modules(monkeypatch)
    app_pkg = __import__("sys").modules["tg_bot.app"]

    stale_router = SimpleNamespace(handle_plain_text=object(), handle_url_sets=object())
    stale_share = SimpleNamespace(handle_share=object(), handle_share_need_tmdb=object())
    stale_cloud115 = SimpleNamespace(handle_cloud115_offline=object(), handle_cloud115_qrcode_login=object())

    app_pkg.router = stale_router
    app_pkg.handlers_share = stale_share
    app_pkg.handlers_cloud115 = stale_cloud115

    new_handle_plain_text = object()
    new_handle_url_sets = object()
    new_handle_share = object()
    new_handle_share_need_tmdb = object()
    new_handle_cloud115_offline = object()
    new_handle_cloud115_qrcode_login = object()

    modules["tg_bot.app.router"].handle_plain_text = new_handle_plain_text
    modules["tg_bot.app.router"].handle_url_sets = new_handle_url_sets
    modules["tg_bot.app.handlers_share"].handle_share = new_handle_share
    modules["tg_bot.app.handlers_share"].handle_share_need_tmdb = new_handle_share_need_tmdb
    modules["tg_bot.app.handlers_cloud115"].handle_cloud115_offline = new_handle_cloud115_offline
    modules["tg_bot.app.handlers_cloud115"].handle_cloud115_qrcode_login = new_handle_cloud115_qrcode_login

    assert text_handlers.handle_plain_text is new_handle_plain_text
    assert text_handlers.handle_url_sets is new_handle_url_sets
    assert text_handlers.handle_share is new_handle_share
    assert text_handlers.handle_share_need_tmdb is new_handle_share_need_tmdb
    assert text_handlers.handle_cloud115_offline is new_handle_cloud115_offline
    assert text_handlers.handle_cloud115_qrcode_login is new_handle_cloud115_qrcode_login


def test_text_stack_source_does_not_keep_package_root_submodule_imports() -> None:
    dispatch_message_source = MESSAGE_PATH.read_text(encoding="utf-8")
    text_router_source = TEXT_ROUTER_PATH.read_text(encoding="utf-8")
    text_handlers_source = TEXT_HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from . import command_router" not in dispatch_message_source
    assert "from . import text_router" not in dispatch_message_source
    assert "from . import text_handlers" not in text_router_source
    assert "from . import router" not in text_handlers_source
    assert "from . import handlers_share" not in text_handlers_source
    assert "from . import handlers_cloud115" not in text_handlers_source
