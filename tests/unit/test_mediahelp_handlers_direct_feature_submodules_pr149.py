from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/mediahelp/handlers.py"
PACKAGE_NAMES = (
    "tg_bot",
    "tg_bot.features",
    "tg_bot.features.mediahelp",
    "tg_bot.features.account",
    "tg_bot.features.cloud115",
    "tg_bot.features.share",
    "tg_bot.common",
    "core",
    "forward_bridge",
    "integrations",
    "settings",
    "ports",
)


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs) -> ModuleType:
    module = ModuleType(name)
    for attr, value in attrs.items():
        setattr(module, attr, value)
    return module


async def _noop_async(*args, **kwargs):
    return None


def _async_result(tag: str):
    async def _impl(*args, **kwargs):
        return (tag, args, kwargs)

    return _impl


def _sync_result(tag: str):
    return lambda *args, **kwargs: (tag, args, kwargs)


def _build_package_modules() -> dict[str, ModuleType]:
    return {name: _make_package(name) for name in PACKAGE_NAMES}


def _build_support_modules() -> dict[str, ModuleType]:
    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda _name: SimpleNamespace(
                warn=lambda *args, **kwargs: None,
                detail=lambda *args, **kwargs: None,
                fail=lambda *args, **kwargs: None,
                warn_once=lambda *args, **kwargs: None,
            ),
        ),
        "forward_bridge.http_client": _make_module(
            "forward_bridge.http_client",
            have_token=lambda: True,
            mh_execute_subscription=_noop_async,
            mh_request_text=_noop_async,
        ),
        "forward_bridge.subscriptions": _make_module(
            "forward_bridge.subscriptions",
            SUB_CACHE={},
            build_subscribe_payload=lambda **kwargs: SimpleNamespace(**kwargs),
            create_mediahelp_sub_task=_noop_async,
            refresh_sub_cache=_noop_async,
        ),
        "integrations.tmdb_match": _make_module(
            "integrations.tmdb_match",
            fetch_tmdb_detail=_noop_async,
            search_candidates_via_tmdb=_noop_async,
        ),
        "ports.tg_bot_api": _make_module(
            "ports.tg_bot_api",
            tg_answer_callback=_noop_async,
            tg_edit_message_kb=_noop_async,
            tg_send_message=_noop_async,
        ),
        "settings.timeouts": _make_module(
            "settings.timeouts",
            TimeoutCategory=SimpleNamespace(MH_API="mh_api"),
            get_timeout=lambda _category: 5,
        ),
        "tg_bot.common.menu": _make_module(
            "tg_bot.common.menu",
            _MENU_CB_PREFIX="live:",
            _send_help_view=_noop_async,
            _send_link_menu=_noop_async,
            _send_lixian_menu=_noop_async,
            _send_main_menu=_noop_async,
        ),
        "tg_bot.common.pick_ui": _make_module(
            "tg_bot.common.pick_ui",
            build_pick_keyboard=lambda *args, **kwargs: {"inline_keyboard": []},
            format_candidate_line=lambda *args, **kwargs: "candidate",
        ),
        "tg_bot.storage": _make_module(
            "tg_bot.storage",
            create_pending_choice=lambda *args, **kwargs: "token",
            init_db=lambda *args, **kwargs: None,
            toggle_lixian_dir_pick_mode=lambda *args, **kwargs: "ask",
        ),
    }


def _attach_stale_package_modules(packages: dict[str, ModuleType]) -> None:
    stale_async = _async_result("stale")
    packages["tg_bot.common"].menu = _make_module("stale_menu", _MENU_CB_PREFIX="stale:")
    packages["tg_bot.features.account"].handlers = _make_module(
        "stale_account_handlers",
        send_account_panel=stale_async,
    )
    packages["tg_bot.features.account"].views = _make_module(
        "stale_account_views",
        mediahelp_need_config_or_relogin_msg=_sync_result("stale"),
    )
    packages["tg_bot.features.cloud115"].commands = _make_module(
        "stale_cloud115_commands",
        _handle_cmd_queue=stale_async,
    )
    packages["tg_bot.features.cloud115"].dir_browser = _make_module(
        "stale_cloud115_dir_browser",
        _start_dir_browser=stale_async,
    )
    packages["tg_bot.features.cloud115"].qr_login = _make_module(
        "stale_cloud115_qr_login",
        handle_cloud115_qrcode_login=stale_async,
    )
    packages["tg_bot.features.cloud115"].service = _make_module("stale_cloud115_service")
    packages["tg_bot.features.cloud115"].persistence = _make_module(
        "stale_cloud115_persistence",
        persist_cloud115_dir_async=stale_async,
    )
    packages["tg_bot.features.share"].views = _make_module(
        "stale_share_views",
        render_link_help_view=stale_async,
    )


def _build_live_feature_modules() -> dict[str, ModuleType]:
    return {
        "tg_bot.features.account.handlers": _make_module(
            "tg_bot.features.account.handlers",
            send_account_panel=_async_result("account-panel-v2"),
        ),
        "tg_bot.features.account.views": _make_module(
            "tg_bot.features.account.views",
            mediahelp_need_config_or_relogin_msg=_sync_result("account-msg-v2"),
        ),
        "tg_bot.features.cloud115.commands": _make_module(
            "tg_bot.features.cloud115.commands",
            _handle_cmd_queue=_async_result("queue-v2"),
        ),
        "tg_bot.features.cloud115.dir_browser": _make_module(
            "tg_bot.features.cloud115.dir_browser",
            _start_dir_browser=_async_result("dir-v2"),
        ),
        "tg_bot.features.cloud115.qr_login": _make_module(
            "tg_bot.features.cloud115.qr_login",
            handle_cloud115_qrcode_login=_async_result("qr-v2"),
        ),
        "tg_bot.features.cloud115.service": _make_module("tg_bot.features.cloud115.service"),
        "tg_bot.features.cloud115.persistence": _make_module(
            "tg_bot.features.cloud115.persistence",
            persist_cloud115_dir_async=_async_result("persist-v2"),
        ),
        "tg_bot.features.share.views": _make_module(
            "tg_bot.features.share.views",
            render_link_help_view=_async_result("share-view-v2"),
        ),
        "tg_bot.features.mediahelp.ui": _make_module(
            "tg_bot.features.mediahelp.ui",
            _fmt_season_brief=lambda *_args, **_kwargs: "",
        ),
    }


def _make_handlers_module() -> ModuleType:
    handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.mediahelp"
    return handlers


def _install_handler_test_modules(monkeypatch, handlers: ModuleType) -> None:
    packages = _build_package_modules()
    registry = {
        **packages,
        **_build_support_modules(),
        **_build_live_feature_modules(),
        "tg_bot.features.mediahelp.handlers": handlers,
    }
    for name, module in registry.items():
        monkeypatch.setitem(sys.modules, name, module)
    _attach_stale_package_modules(packages)


def _assert_live_submodule_bindings(handlers: ModuleType) -> None:
    assert handlers._menu_cb_prefix() == "live:"
    assert asyncio.run(handlers.send_account_panel(chat_id=1)) == ("account-panel-v2", (), {"chat_id": 1})
    assert handlers.mediahelp_need_config_or_relogin_msg() == ("account-msg-v2", (), {})
    assert asyncio.run(handlers._handle_cmd_queue(chat_id=2)) == ("queue-v2", (), {"chat_id": 2})
    assert asyncio.run(handlers._start_dir_browser(chat_id=3, user_id=4)) == ("dir-v2", (), {"chat_id": 3, "user_id": 4})
    assert asyncio.run(handlers.handle_cloud115_qrcode_login(chat_id=5, user_id=6)) == ("qr-v2", (), {"chat_id": 5, "user_id": 6})
    assert asyncio.run(handlers.persist_cloud115_dir_async("0", "默认目录")) == ("persist-v2", ("0", "默认目录"), {})
    assert asyncio.run(handlers.render_link_help_view(chat_id=7, user_id=8, message_id=9, act="bind_help")) == (
        "share-view-v2",
        (),
        {"chat_id": 7, "user_id": 8, "message_id": 9, "act": "bind_help"},
    )


def test_mediahelp_handlers_use_direct_feature_submodules(monkeypatch) -> None:
    handlers = _make_handlers_module()
    _install_handler_test_modules(monkeypatch, handlers)
    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)
    _assert_live_submodule_bindings(handlers)


def test_mediahelp_handlers_source_uses_direct_feature_submodules() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from ...common import menu" not in source
    assert "from .. import account" not in source
    assert "from ..cloud115 import commands" not in source
    assert "from ..cloud115 import dir_browser" not in source
    assert "from ..cloud115 import qr_login" not in source
    assert "from ..cloud115 import service" not in source
    assert "from ..share import views" not in source
    assert 'import_module("tg_bot.common.menu")' in source
    assert 'import_module("tg_bot.features.account.handlers")' in source
    assert 'import_module("tg_bot.features.account.views")' in source
    assert 'import_module("tg_bot.features.cloud115.commands")' in source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in source
    assert 'import_module("tg_bot.features.cloud115.qr_login")' in source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert 'import_module("tg_bot.features.share.views")' in source
