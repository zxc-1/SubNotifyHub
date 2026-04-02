from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/http_other/http_other_usecase.py"


class _GuardContext:
    async def __aenter__(self):
        return True

    async def __aexit__(self, exc_type, exc, tb):
        del exc_type, exc, tb
        return False


def _load_http_other_usecase_for_job_prefix(monkeypatch):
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

    create_task_calls: list[dict[str, object]] = []
    task_registry_module = ModuleType("core.task_registry")

    def _create_task_logged(coro, **kwargs):
        create_task_calls.append({"coro": coro, **kwargs})
        coro.close()

    task_registry_module.create_task_logged = _create_task_logged

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(TG_JOB_ENABLED=True)

    answers: list[str] = []
    edit_clear_calls: list[tuple[int, int, str]] = []
    edit_kb_calls: list[dict[str, object]] = []
    sent_messages: list[dict[str, object]] = []

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(_cbid, text, *args, **kwargs):
        del args, kwargs
        answers.append(text)

    async def _noop_async(*args, **kwargs):
        return None

    async def _edit_message_clear_kb(chat_id, message_id, text, *args, **kwargs):
        del args, kwargs
        edit_clear_calls.append((chat_id, message_id, text))

    async def _edit_message_kb(chat_id, message_id, text, reply_markup=None, *args, **kwargs):
        del args, kwargs
        edit_kb_calls.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )

    async def _send_message(chat_id, text, reply_markup=None, *args, **kwargs):
        del args, kwargs
        sent_messages.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_clear_keyboard = _noop_async
    tg_bot_api_module.tg_edit_message_clear_kb = _edit_message_clear_kb
    tg_bot_api_module.tg_edit_message_kb = _edit_message_kb
    tg_bot_api_module.tg_send_message = _send_message
    tg_bot_api_module.tg_send_message_ret = _noop_async

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other:", JOB="job:")

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(
        require_callback=_noop_async,
        pop=lambda *_a, **_k: None,
    )

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = SimpleNamespace(guard=lambda *args, **kwargs: _GuardContext())

    storage_module = ModuleType("tg_bot.storage")
    storage_module.__path__ = []  # type: ignore[attr-defined]
    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "fixed"

    create_job_calls: list[dict[str, object]] = []
    jobs_module = SimpleNamespace(
        create_job=lambda **kwargs: create_job_calls.append(kwargs) or "jid-new",
        get_job=lambda _job_id: None,
        update_job=lambda *args, **kwargs: None,
    )
    storage_tables_pkg.jobs = jobs_module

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
    return usecase, prefixes_module, answers, edit_clear_calls, edit_kb_calls, create_job_calls, create_task_calls


def test_http_other_commit_cancel_button_follows_live_job_prefix(monkeypatch) -> None:
    usecase, prefixes_module, answers, edit_clear_calls, edit_kb_calls, create_job_calls, create_task_calls = _load_http_other_usecase_for_job_prefix(
        monkeypatch
    )

    meta = {
        "urls": ["https://example.com/a"],
        "groups": ["rec"],
        "sel": {0},
        "share_urls": [],
        "wp_path_id": None,
    }

    async def _require_callback(*args, **kwargs):
        del args, kwargs
        return meta

    usecase.SESSION_MANAGER.require_callback = _require_callback
    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other_new:", JOB="job_new:")

    asyncio.run(
        usecase.process_http_other_callback(
            {
                "data": "http_other_new:commit:tok-new",
                "id": "cb-new",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )

    assert answers == ["已提交"]
    assert edit_clear_calls[-1] == (1, 2, "📥 ⏳ 已收到 1 条离线任务，正在处理…")
    assert create_job_calls[-1]["job_type"] == "h_offline"
    cancel_btn = edit_kb_calls[-1]["reply_markup"]["inline_keyboard"][0][0]
    assert cancel_btn["callback_data"] == "job_new:cancel:jid-new"
    assert create_task_calls[-1]["name"] == "h_offline_job:jid-new"


def test_http_other_usecase_source_does_not_keep_static_job_prefix() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert 'f"{CBPrefix.JOB}cancel:{jid}"' not in source
