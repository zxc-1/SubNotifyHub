from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SHARE_PATH = ROOT / "tg_bot/app/handlers_share.py"
CLOUD115_PATH = ROOT / "tg_bot/app/handlers_cloud115.py"
MISC_PATH = ROOT / "tg_bot/app/handlers_misc.py"


def _load_handlers_share_with_fake_feature(monkeypatch) -> ModuleType:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_send_message = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    urls_module = ModuleType("settings.urls")
    urls_module.get_115_share_url = lambda sc, code: f"https://115.com/s/{sc}?password={code}"

    share_module = ModuleType("tg_bot.features.share")
    share_module.handle_share_without_tmdb = _noop_async
    share_module.handle_share_link = _noop_async

    pending_module = ModuleType("tg_bot.app.pending_share_pwd")
    pending_module._pending_clear_async = _noop_async
    pending_module._pending_pop_if_valid_async = _noop_async
    pending_module._pending_set_async = _noop_async

    handlers_share = ModuleType("tg_bot.app.handlers_share")
    handlers_share.__file__ = str(SHARE_PATH)
    handlers_share.__package__ = "tg_bot.app"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.features": features_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "settings": settings_pkg,
        "core.logging": logging_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "settings.urls": urls_module,
        "tg_bot.features.share": share_module,
        "tg_bot.app.pending_share_pwd": pending_module,
        "tg_bot.app.handlers_share": handlers_share,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(SHARE_PATH.read_text(encoding="utf-8"), str(SHARE_PATH), "exec"), handlers_share.__dict__)
    return handlers_share


def _load_handlers_cloud115_with_fake_feature(monkeypatch) -> ModuleType:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage = ModuleType("tg_bot.storage")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        CLOUD115_OFFLINE_FLOW_TIMEOUT=60.0,
        TG_BUDGET_OFFLINE_MAX_SEC=60.0,
        TG_BUDGET_TOTAL_SEC=20.0,
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_delete_message = _noop_async
    tg_bot_api_module.tg_edit_message = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = type(
        "FakeOutMessage",
        (),
        {"plain": staticmethod(lambda text: SimpleNamespace(text=text, reply_markup=None))},
    )

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(find_active_by_owner=lambda *args, **kwargs: None)

    cloud115_module = ModuleType("tg_bot.features.cloud115")
    cloud115_module.handle_cloud115_qrcode_login = _noop_async
    cloud115_module.handle_cloud115_offline = _noop_async
    cloud115_module.start_offdir_picker = _noop_async

    tg_bot_storage.get_lixian_dir_pick_mode = lambda _user_id: "direct"

    handlers_cloud115 = ModuleType("tg_bot.app.handlers_cloud115")
    handlers_cloud115.__file__ = str(CLOUD115_PATH)
    handlers_cloud115.__package__ = "tg_bot.app"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.features": features_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "tg_bot.storage": tg_bot_storage,
        "core.logging": logging_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.features.cloud115": cloud115_module,
        "tg_bot.app.handlers_cloud115": handlers_cloud115,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(CLOUD115_PATH.read_text(encoding="utf-8"), str(CLOUD115_PATH), "exec"), handlers_cloud115.__dict__)
    return handlers_cloud115


def _load_handlers_misc_with_fake_feature(monkeypatch) -> ModuleType:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]

    http_other_module = ModuleType("tg_bot.features.http_other")

    async def _noop_async(*args, **kwargs):
        return None

    http_other_module.send_http_other_summary = _noop_async

    handlers_misc = ModuleType("tg_bot.app.handlers_misc")
    handlers_misc.__file__ = str(MISC_PATH)
    handlers_misc.__package__ = "tg_bot.app"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.http_other": http_other_module,
        "tg_bot.app.handlers_misc": handlers_misc,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MISC_PATH.read_text(encoding="utf-8"), str(MISC_PATH), "exec"), handlers_misc.__dict__)
    return handlers_misc


def test_handlers_share_uses_live_share_feature_module(monkeypatch) -> None:
    handlers_share = _load_handlers_share_with_fake_feature(monkeypatch)
    calls: list[tuple[tuple, dict]] = []

    share_v2 = ModuleType("tg_bot.features.share")

    async def _handle_share_without_tmdb(*args, **kwargs):
        calls.append((args, kwargs))

    share_v2.handle_share_without_tmdb = _handle_share_without_tmdb
    share_v2.handle_share_link = _handle_share_without_tmdb
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.share", share_v2)

    asyncio.run(
        handlers_share.run_share_urls(
            chat_id=1,
            user_id=2,
            share_urls=["https://115.com/s/abc?password=def"],
            tmdb_id=None,
            season=None,
            hint_text="hint",
            hint_text_raw="hint raw",
        )
    )

    assert calls == [
        (
            (),
            {
                "chat_id": 1,
                "user_id": 2,
                "share_url": "https://115.com/s/abc?password=def",
                "hint_text": "hint",
                "hint_text_raw": "hint raw",
                "season_hint": None,
                "edit_message_id": None,
                "share_submit_gateway": None,
            },
        )
    ]


def test_handlers_cloud115_uses_live_cloud115_feature_module(monkeypatch) -> None:
    handlers_cloud115 = _load_handlers_cloud115_with_fake_feature(monkeypatch)
    calls: list[tuple[tuple, dict]] = []

    cloud115_v2 = ModuleType("tg_bot.features.cloud115")

    async def _handle_qr(*args, **kwargs):
        calls.append((args, kwargs))

    cloud115_v2.handle_cloud115_qrcode_login = _handle_qr
    cloud115_v2.handle_cloud115_offline = _handle_qr
    cloud115_v2.start_offdir_picker = _handle_qr
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.cloud115", cloud115_v2)

    asyncio.run(handlers_cloud115.handle_cloud115_qrcode_login(chat_id=7, user_id=8))

    assert calls == [
        (
            (7, 8),
            {},
        )
    ]


def test_handlers_misc_uses_live_http_other_feature_module(monkeypatch) -> None:
    handlers_misc = _load_handlers_misc_with_fake_feature(monkeypatch)
    calls: list[tuple[tuple, dict]] = []

    http_other_v2 = ModuleType("tg_bot.features.http_other")

    async def _send_summary(*args, **kwargs):
        calls.append((args, kwargs))

    http_other_v2.send_http_other_summary = _send_summary
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other", http_other_v2)

    asyncio.run(
        handlers_misc.handle_http_other_summary(
            chat_id=9,
            user_id=10,
            share_urls=["s1"],
            http_other_urls=["u1"],
            http_other_ctx={"u1": {}},
            tmdb_id=11,
            season=1,
            hint_text="h",
            wp_path_id=12,
        )
    )

    assert calls == [
        (
            (),
            {
                "chat_id": 9,
                "user_id": 10,
                "share_urls": ["s1"],
                "http_other_urls": ["u1"],
                "http_other_ctx": {"u1": {}},
                "tmdb_id": 11,
                "season": 1,
                "hint_text": "h",
                "wp_path_id": 12,
            },
        )
    ]


def test_app_feature_handlers_sources_do_not_keep_static_feature_package_imports() -> None:
    share_source = SHARE_PATH.read_text(encoding="utf-8")
    cloud115_source = CLOUD115_PATH.read_text(encoding="utf-8")
    misc_source = MISC_PATH.read_text(encoding="utf-8")

    assert "from ..features import share as sh" not in share_source
    assert "from ..features import cloud115 as c115" not in cloud115_source
    assert "from ..features import http_other as hof" not in misc_source
