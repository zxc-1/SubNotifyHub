from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/http_other/http_other_usecase.py"


def _load_http_other_usecase_with_fake_cross_feature_modules(
    monkeypatch,
) -> tuple[ModuleType, ModuleType, ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    share_pkg = ModuleType("tg_bot.features.share")
    share_pkg.__path__ = []  # type: ignore[attr-defined]

    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_pkg = ModuleType("tg_bot.storage")
    storage_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]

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

    async def _noop_async(*args, **kwargs):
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

    storage_module = ModuleType("tg_bot.storage")
    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "fixed"

    jobs_module = SimpleNamespace(
        create_job=lambda **kwargs: "",
        get_job=lambda _job_id: None,
        update_job=lambda *args, **kwargs: None,
    )
    storage_tables_pkg.jobs = jobs_module

    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    cloud115_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    share_resolve_no_tmdb = ModuleType("tg_bot.features.share.resolve_no_tmdb")
    share_resolve = ModuleType("tg_bot.features.share.resolve")

    async def _offdir_v1(*args, **kwargs):
        return ("offdir-v1", args, kwargs)

    async def _cloud115_v1(*args, **kwargs):
        return ("cloud115-v1", args, kwargs)

    async def _share_resolve_no_tmdb_v1(*args, **kwargs):
        return ("share-resolve-v1", args, kwargs)

    async def _share_resolve_v1(*args, **kwargs):
        return ("share-resolve-link-v1", args, kwargs)

    offdir_picker.start_offdir_picker = _offdir_v1
    cloud115_offline_submit.handle_cloud115_offline = _cloud115_v1
    share_resolve_no_tmdb.handle_share_without_tmdb = _share_resolve_no_tmdb_v1
    share_resolve.handle_share_link = _share_resolve_v1

    parse_module = ModuleType("tg_bot.features.http_other.http_other_parse")
    parse_module.build_preview_text = lambda *args, **kwargs: "preview"
    parse_module.build_summary_text = lambda *args, **kwargs: "summary"
    parse_module.classify_url = lambda *args, **kwargs: ("rec", True)

    ui_module = ModuleType("tg_bot.features.http_other.http_other_ui")
    ui_module.build_plan_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}
    ui_module.build_plan_text = lambda *args, **kwargs: "plan"
    ui_module.build_preview_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}
    ui_module.build_summary_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}

    usecase = ModuleType("tg_bot.features.http_other.http_other_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.http_other"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share", share_pkg)
    monkeypatch.setitem(sys_modules, "core", core_pkg)
    monkeypatch.setitem(sys_modules, "ports", ports_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks", callbacks_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.storage", storage_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables", storage_tables_pkg)
    monkeypatch.setitem(sys_modules, "core.logging", logging_module)
    monkeypatch.setitem(sys_modules, "core.task_registry", task_registry_module)
    monkeypatch.setitem(sys_modules, "ports.settings_provider", settings_provider_module)
    monkeypatch.setitem(sys_modules, "ports.tg_bot_api", tg_bot_api_module)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", prefixes_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.session_manager", session_manager_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.callback_guard", callback_guard_module)
    monkeypatch.setitem(sys_modules, "tg_bot.storage", storage_module)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables", storage_tables_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offdir_picker", offdir_picker)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit", cloud115_offline_submit)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve_no_tmdb", share_resolve_no_tmdb)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve", share_resolve)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_parse", parse_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_ui", ui_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_usecase", usecase)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, offdir_picker, cloud115_offline_submit, share_resolve_no_tmdb, share_resolve


def test_http_other_usecase_cross_feature_helpers_follow_live_modules(monkeypatch) -> None:
    usecase, offdir_picker, cloud115_offline_submit, share_resolve_no_tmdb, share_resolve = _load_http_other_usecase_with_fake_cross_feature_modules(
        monkeypatch
    )

    async def _offdir_v2(*args, **kwargs):
        return ("offdir-v2", args, kwargs)

    async def _cloud115_v2(*args, **kwargs):
        return ("cloud115-v2", args, kwargs)

    async def _share_resolve_no_tmdb_v2(*args, **kwargs):
        return ("share-resolve-v2", args, kwargs)

    async def _share_resolve_v2(*args, **kwargs):
        return ("share-resolve-link-v2", args, kwargs)

    offdir_picker.start_offdir_picker = _offdir_v2
    cloud115_offline_submit.handle_cloud115_offline = _cloud115_v2
    share_resolve_no_tmdb.handle_share_without_tmdb = _share_resolve_no_tmdb_v2
    share_resolve.handle_share_link = _share_resolve_v2

    assert asyncio.run(usecase.start_offdir_picker(chat_id=1)) == (
        "offdir-v2",
        (),
        {"chat_id": 1},
    )
    assert asyncio.run(usecase.handle_cloud115_offline(chat_id=2)) == (
        "cloud115-v2",
        (),
        {"chat_id": 2},
    )
    assert asyncio.run(usecase.handle_share_without_tmdb(chat_id=3)) == (
        "share-resolve-v2",
        (),
        {"chat_id": 3},
    )
    assert asyncio.run(usecase.handle_share_link(chat_id=4)) == (
        "share-resolve-link-v2",
        (),
        {"chat_id": 4},
    )


def test_http_other_usecase_source_does_not_keep_cross_feature_static_imports() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from ..cloud115.offdir_picker import start_offdir_picker" not in source
    assert "from ..cloud115.offline_submit import handle_cloud115_offline" not in source
    assert "from ..share.resolve_no_tmdb import handle_share_without_tmdb" not in source
    assert "from ..share.service import handle_share_link" not in source
