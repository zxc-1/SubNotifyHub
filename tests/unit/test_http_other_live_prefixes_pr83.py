from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CONST_PATH = ROOT / "tg_bot/features/http_other/http_other_const.py"
UI_PATH = ROOT / "tg_bot/features/http_other/http_other_ui.py"
USECASE_PATH = ROOT / "tg_bot/features/http_other/http_other_usecase.py"


def test_http_other_const_follows_live_prefix_module(monkeypatch) -> None:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]

    const_module = ModuleType("tg_bot.features.http_other.http_other_const")
    const_module.__file__ = str(CONST_PATH)
    const_module.__package__ = "tg_bot.features.http_other"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other:")

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", prefixes_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_const", const_module)

    exec(compile(CONST_PATH.read_text(encoding="utf-8"), str(CONST_PATH), "exec"), const_module.__dict__)

    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other_new:")

    assert const_module.HTTP_OTHER_CB_PREFIX == "http_other_new:"


def test_http_other_const_source_does_not_freeze_prefix() -> None:
    source = CONST_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "HTTP_OTHER_CB_PREFIX = CBPrefix.HTTP_OTHER" not in source


def test_http_other_ui_keyboards_follow_live_const_prefix(monkeypatch) -> None:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]

    const_module = ModuleType("tg_bot.features.http_other.http_other_const")
    const_module.HTTP_OTHER_CB_PREFIX = "http_other:"

    parse_module = ModuleType("tg_bot.features.http_other.http_other_parse")
    parse_module.build_plan_text = lambda *args, **kwargs: ("plan", args, kwargs)

    ui = ModuleType("tg_bot.features.http_other.http_other_ui")
    ui.__file__ = str(UI_PATH)
    ui.__package__ = "tg_bot.features.http_other"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_const", const_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_parse", parse_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.http_other_ui", ui)

    exec(compile(UI_PATH.read_text(encoding="utf-8"), str(UI_PATH), "exec"), ui.__dict__)

    const_module.HTTP_OTHER_CB_PREFIX = "http_other_new:"

    summary = ui.build_summary_keyboard("tok", share_n=1, h_n=2)
    preview = ui.build_preview_keyboard("tok", page=0, total_pages=1, items=[0], sel={0})
    plan = ui.build_plan_keyboard("tok")

    assert summary["inline_keyboard"][0][0]["callback_data"].startswith("http_other_new:")
    assert preview["inline_keyboard"][0][0]["callback_data"].startswith("http_other_new:")
    assert plan["inline_keyboard"][0][0]["callback_data"].startswith("http_other_new:")


def test_http_other_ui_source_does_not_freeze_const_prefix() -> None:
    source = UI_PATH.read_text(encoding="utf-8")

    assert "from .http_other_const import HTTP_OTHER_CB_PREFIX" not in source
    assert "from . import http_other_const" not in source
    assert 'import_module("tg_bot.features.http_other.http_other_const")' in source


def _load_http_other_usecase_with_fake_prefix_modules(monkeypatch):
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

    answers: list[str] = []

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(_cbid, text, *args, **kwargs):
        del args, kwargs
        answers.append(text)

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_clear_keyboard = _noop_async
    tg_bot_api_module.tg_edit_message_clear_kb = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other:", JOB="job:")

    require_calls: list[dict[str, object]] = []

    async def _require_callback(scope, token, **kwargs):
        require_calls.append({"scope": scope, "token": token, **kwargs})
        return None

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(require_callback=_require_callback, pop=lambda *_a, **_k: None)

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = SimpleNamespace()

    storage_module = ModuleType("tg_bot.storage")
    storage_module.__path__ = []  # type: ignore[attr-defined]
    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "fixed"

    storage_tables_pkg.jobs = SimpleNamespace()

    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    offdir_picker.start_offdir_picker = _noop_async
    cloud115_service = ModuleType("tg_bot.features.cloud115.service")
    cloud115_service.handle_cloud115_offline = _noop_async
    share_resolve = ModuleType("tg_bot.features.share.resolve_no_tmdb")
    share_resolve.handle_share_without_tmdb = _noop_async
    share_service = ModuleType("tg_bot.features.share.service")
    share_service.handle_share_link = _noop_async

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
    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.http_other": http_other_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.share": share_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "core.logging": logging_module,
        "core.task_registry": task_registry_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.storage": storage_module,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "tg_bot.features.cloud115.service": cloud115_service,
        "tg_bot.features.share.resolve_no_tmdb": share_resolve,
        "tg_bot.features.share.service": share_service,
        "tg_bot.features.http_other.http_other_parse": parse_module,
        "tg_bot.features.http_other.http_other_ui": ui_module,
        "tg_bot.features.http_other.http_other_usecase": usecase,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, prefixes_module, require_calls, answers


def test_http_other_usecase_prefix_exports_and_gate_follow_live_prefix_module(monkeypatch) -> None:
    usecase, prefixes_module, require_calls, answers = _load_http_other_usecase_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other_new:", JOB="job:")

    assert usecase._HTTP_OTHER_CB_PREFIX == "http_other_new:"
    assert usecase.HTTP_OTHER_CB_PREFIX == "http_other_new:"

    asyncio.run(
        usecase.process_http_other_callback(
            {
                "data": "http_other:noop:tok-old",
                "id": "cb-old",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )
    asyncio.run(
        usecase.process_http_other_callback(
            {
                "data": "http_other_new:noop:tok-new",
                "id": "cb-new",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )

    assert answers[0] == "已忽略"
    assert require_calls[-1]["token"] == "tok-new"


def test_http_other_usecase_source_does_not_freeze_http_other_prefix() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "_HTTP_OTHER_CB_PREFIX = CBPrefix.HTTP_OTHER" not in source
    assert "HTTP_OTHER_CB_PREFIX = _HTTP_OTHER_CB_PREFIX" not in source
