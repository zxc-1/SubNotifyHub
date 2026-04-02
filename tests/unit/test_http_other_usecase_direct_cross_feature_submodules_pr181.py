from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/http_other/http_other_usecase.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    async def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale http_other helper::{name}")

    return _boom


def _load_http_other_usecase_with_stale_cross_feature_aliases(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    http_other_pkg = _make_package("tg_bot.features.http_other")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    share_pkg = _make_package("tg_bot.features.share")
    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    common_pkg = _make_package("tg_bot.common")
    storage_pkg = _make_package("tg_bot.storage")
    storage_tables_pkg = _make_package("tg_bot.storage.tables")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
    )

    task_registry_module = ModuleType("core.task_registry")
    task_registry_module.create_task_logged = lambda *args, **kwargs: None

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(TG_JOB_ENABLED=False)

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_api_module.tg_answer_callback = _noop_async
    tg_bot_api_module.tg_clear_keyboard = _noop_async
    tg_bot_api_module.tg_edit_message_clear_kb = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other:", JOB="job:")

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace()

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = SimpleNamespace()

    storage_pkg.get_lixian_dir_pick_mode = lambda _user_id: "fixed"

    storage_tables_pkg.jobs = SimpleNamespace(
        create_job=lambda **kwargs: "",
        get_job=lambda _job_id: None,
        update_job=lambda *args, **kwargs: None,
    )

    parse_module = ModuleType("tg_bot.features.http_other.http_other_parse")
    parse_module.build_preview_text = lambda *args, **kwargs: "preview"
    parse_module.build_summary_text = lambda *args, **kwargs: "summary"
    parse_module.classify_url = lambda *args, **kwargs: ("rec", True)

    ui_module = ModuleType("tg_bot.features.http_other.http_other_ui")
    ui_module.build_plan_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}
    ui_module.build_plan_text = lambda *args, **kwargs: "plan"
    ui_module.build_preview_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}
    ui_module.build_summary_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}

    live_offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    live_cloud115_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    live_share_resolve_no_tmdb = ModuleType("tg_bot.features.share.resolve_no_tmdb")
    live_share_resolve = ModuleType("tg_bot.features.share.resolve")

    async def _offdir_live(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("offdir-live", args, kwargs)

    async def _cloud115_live(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("cloud115-live", args, kwargs)

    async def _share_resolve_no_tmdb_live(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("share-resolve-live", args, kwargs)

    async def _share_resolve_live(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("share-resolve-handle-link-live", args, kwargs)

    live_offdir_picker.start_offdir_picker = _offdir_live
    live_cloud115_offline_submit.handle_cloud115_offline = _cloud115_live
    live_share_resolve_no_tmdb.handle_share_without_tmdb = _share_resolve_no_tmdb_live
    live_share_resolve.handle_share_link = _share_resolve_live

    stale_offdir_picker = ModuleType("stale_offdir_picker")
    stale_offdir_picker.start_offdir_picker = _raise_stale("cloud115.offdir_picker.start_offdir_picker")

    stale_cloud115_service = ModuleType("stale_cloud115_service")
    stale_cloud115_service.handle_cloud115_offline = _raise_stale("cloud115.service.handle_cloud115_offline")

    stale_share_resolve_no_tmdb = ModuleType("stale_share_resolve_no_tmdb")
    stale_share_resolve_no_tmdb.handle_share_without_tmdb = _raise_stale("share.resolve_no_tmdb.handle_share_without_tmdb")

    stale_share_service = ModuleType("stale_share_service")
    stale_share_service.handle_share_link = _raise_stale("share.service.handle_share_link")

    module = ModuleType("tg_bot.features.http_other.http_other_usecase")
    module.__file__ = str(USECASE_PATH)
    module.__package__ = "tg_bot.features.http_other"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.http_other": http_other_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.share": share_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "core.logging": logging_module,
        "core.task_registry": task_registry_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.features.http_other.http_other_parse": parse_module,
        "tg_bot.features.http_other.http_other_ui": ui_module,
        "tg_bot.features.cloud115.offdir_picker": live_offdir_picker,
        "tg_bot.features.cloud115.offline_submit": live_cloud115_offline_submit,
        "tg_bot.features.share.resolve_no_tmdb": live_share_resolve_no_tmdb,
        "tg_bot.features.share.resolve": live_share_resolve,
        "tg_bot.features.share.service": stale_share_service,
        "tg_bot.features.http_other.http_other_usecase": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    cloud115_pkg.offdir_picker = stale_offdir_picker
    cloud115_pkg.service = stale_cloud115_service
    share_pkg.resolve_no_tmdb = stale_share_resolve_no_tmdb
    share_pkg.service = stale_share_service

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), module.__dict__)
    return module


def test_http_other_usecase_uses_direct_live_cross_feature_submodules(monkeypatch) -> None:
    module = _load_http_other_usecase_with_stale_cross_feature_aliases(monkeypatch)

    assert asyncio.run(module.start_offdir_picker(chat_id=1)) == ("offdir-live", (), {"chat_id": 1})
    assert asyncio.run(module.handle_cloud115_offline(chat_id=2)) == ("cloud115-live", (), {"chat_id": 2})
    assert asyncio.run(module.handle_share_without_tmdb(chat_id=3)) == ("share-resolve-live", (), {"chat_id": 3})
    assert asyncio.run(module.handle_share_link(chat_id=4)) == ("share-resolve-handle-link-live", (), {"chat_id": 4})


def test_http_other_usecase_source_uses_direct_cross_feature_submodule_imports() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from ..cloud115 import offdir_picker" not in source
    assert "from ..cloud115 import service" not in source
    assert "from ..share import resolve_no_tmdb" not in source
    assert "from ..share import service" not in source
    assert 'import_module("tg_bot.features.cloud115.offdir_picker")' in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit")' in source
    assert 'import_module("tg_bot.features.share.resolve_no_tmdb")' in source
    assert 'import_module("tg_bot.features.share.resolve")' in source
    assert 'import_module("tg_bot.features.share.service")' not in source
