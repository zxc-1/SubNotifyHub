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


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _build_package_modules(usecase: ModuleType) -> dict[str, ModuleType]:
    def _settings_bool(value, *, default: bool = False):  # type: ignore[no-untyped-def]
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off", ""}:
                return False
            return bool(default)
        if value is None:
            return bool(default)
        return bool(value)

    return {
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.http_other": _make_package("tg_bot.features.http_other"),
        "tg_bot.features.cloud115": _make_package("tg_bot.features.cloud115"),
        "tg_bot.features.share": _make_package("tg_bot.features.share"),
        "core": _make_package("core"),
        "ports": _make_package("ports"),
        "tg_bot.callbacks": _make_package("tg_bot.callbacks"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.common.settings_flags": _make_module("tg_bot.common.settings_flags", settings_bool=_settings_bool),
        "tg_bot.storage.tables": _make_package("tg_bot.storage.tables"),
        "tg_bot.features.http_other.http_other_usecase": usecase,
    }


def _build_core_modules(create_task_calls: list[dict[str, object]]) -> dict[str, ModuleType]:
    def _create_task_logged(coro, **kwargs):
        create_task_calls.append({"coro": coro, **kwargs})
        coro.close()

    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda _name: SimpleNamespace(
                warn_once=lambda *args, **kwargs: None,
                detail=lambda *args, **kwargs: None,
                info=lambda *args, **kwargs: None,
                warn=lambda *args, **kwargs: None,
            ),
        ),
        "core.task_registry": _make_module(
            "core.task_registry",
            create_task_logged=_create_task_logged,
        ),
    }


def _build_tg_bot_api_modules(
    answers: list[str],
    edit_clear_calls: list[tuple[int, int, str]],
    edit_kb_calls: list[dict[str, object]],
    sent_messages: list[dict[str, object]],
):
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

    modules = {
        "ports.tg_bot_api": _make_module(
            "ports.tg_bot_api",
            tg_answer_callback=_answer_callback,
            tg_clear_keyboard=_noop_async,
            tg_edit_message_clear_kb=_edit_message_clear_kb,
            tg_edit_message_kb=_edit_message_kb,
            tg_send_message=_send_message,
            tg_send_message_ret=_noop_async,
        ),
        "tg_bot.common.session_manager": _make_module(
            "tg_bot.common.session_manager",
            SESSION_MANAGER=SimpleNamespace(
                require_callback=_noop_async,
                pop=lambda *_a, **_k: None,
            ),
        ),
        "tg_bot.common.callback_guard": _make_module(
            "tg_bot.common.callback_guard",
            CALLBACK_GUARD=SimpleNamespace(guard=lambda *args, **kwargs: _GuardContext()),
        ),
        "tg_bot.features.cloud115.offdir_picker": _make_module(
            "tg_bot.features.cloud115.offdir_picker",
            start_offdir_picker=_noop_async,
        ),
        "tg_bot.features.cloud115.service": _make_module(
            "tg_bot.features.cloud115.service",
            handle_cloud115_offline=_noop_async,
        ),
        "tg_bot.features.share.resolve_no_tmdb": _make_module(
            "tg_bot.features.share.resolve_no_tmdb",
            handle_share_without_tmdb=_noop_async,
        ),
        "tg_bot.features.share.service": _make_module(
            "tg_bot.features.share.service",
            handle_share_link=_noop_async,
        ),
    }
    return modules, _noop_async


def _build_feature_modules(
    _noop_async,
    create_job_calls: list[dict[str, object]],
) -> dict[str, ModuleType]:
    storage_tables_pkg = _make_package("tg_bot.storage.tables")
    storage_tables_pkg.jobs = SimpleNamespace(
        create_job=lambda **kwargs: create_job_calls.append(kwargs) or "jid-new",
        get_job=lambda _job_id: None,
        update_job=lambda *args, **kwargs: None,
    )
    return {
        "ports.settings_provider": _make_module(
            "ports.settings_provider",
            get_settings=lambda: SimpleNamespace(TG_JOB_ENABLED=True),
        ),
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(HTTP_OTHER="http_other:", JOB="job:"),
        ),
        "tg_bot.storage": _make_module(
            "tg_bot.storage",
            __path__=[],  # type: ignore[arg-type]
            get_lixian_dir_pick_mode=lambda _user_id: "fixed",
        ),
        "tg_bot.storage.tables": storage_tables_pkg,
        "tg_bot.features.http_other.http_other_parse": _make_module(
            "tg_bot.features.http_other.http_other_parse",
            build_preview_text=lambda *args, **kwargs: "preview",
            build_summary_text=lambda *args, **kwargs: "summary",
            classify_url=lambda *args, **kwargs: ("rec", True),
        ),
        "tg_bot.features.http_other.http_other_ui": _make_module(
            "tg_bot.features.http_other.http_other_ui",
            build_plan_keyboard=lambda *args, **kwargs: {"inline_keyboard": []},
            build_plan_text=lambda *args, **kwargs: "plan",
            build_preview_keyboard=lambda *args, **kwargs: {"inline_keyboard": []},
            build_summary_keyboard=lambda *args, **kwargs: {"inline_keyboard": []},
        ),
    }


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_http_other_usecase_for_job_prefix(monkeypatch):
    answers: list[str] = []
    edit_clear_calls: list[tuple[int, int, str]] = []
    edit_kb_calls: list[dict[str, object]] = []
    sent_messages: list[dict[str, object]] = []
    create_job_calls: list[dict[str, object]] = []
    create_task_calls: list[dict[str, object]] = []
    usecase = _make_module("tg_bot.features.http_other.http_other_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.http_other"

    modules = _build_package_modules(usecase)
    modules.update(_build_core_modules(create_task_calls))
    tg_bot_api_modules, noop_async = _build_tg_bot_api_modules(
        answers,
        edit_clear_calls,
        edit_kb_calls,
        sent_messages,
    )
    modules.update(tg_bot_api_modules)
    modules.update(_build_feature_modules(noop_async, create_job_calls))
    _install_modules(monkeypatch, modules)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, modules["tg_bot.callbacks.prefixes"], answers, edit_clear_calls, edit_kb_calls, create_job_calls, create_task_calls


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


def test_http_other_callback_ignores_stale_prefix_after_live_prefix_switch(monkeypatch) -> None:
    usecase, prefixes_module, answers, edit_clear_calls, edit_kb_calls, create_job_calls, create_task_calls = _load_http_other_usecase_for_job_prefix(
        monkeypatch
    )

    prefixes_module.CBPrefix = SimpleNamespace(HTTP_OTHER="http_other_new:", JOB="job_new:")

    asyncio.run(
        usecase.process_http_other_callback(
            {
                "data": "http_other:commit:tok-old",
                "id": "cb-old",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )

    assert answers == ["已忽略"]
    assert edit_clear_calls == []
    assert edit_kb_calls == []
    assert create_job_calls == []
    assert create_task_calls == []


def test_http_other_commit_treats_false_string_job_flag_as_disabled(monkeypatch) -> None:
    usecase, prefixes_module, answers, edit_clear_calls, edit_kb_calls, create_job_calls, create_task_calls = _load_http_other_usecase_for_job_prefix(
        monkeypatch
    )
    inline_calls: list[dict[str, object]] = []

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

    async def _handle_cloud115_offline(**kwargs):
        inline_calls.append(dict(kwargs))
        return []

    usecase.SESSION_MANAGER.require_callback = _require_callback
    usecase.get_settings = lambda: SimpleNamespace(TG_JOB_ENABLED="false")
    usecase.handle_cloud115_offline = _handle_cloud115_offline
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
    assert inline_calls == [{"chat_id": 1, "urls": ["https://example.com/a"], "wp_path_id_override": None, "user_id": 3}]
    assert edit_kb_calls == []
    assert create_job_calls == []
    assert create_task_calls == []


def test_http_other_usecase_source_does_not_keep_static_job_prefix() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert 'f"{CBPrefix.JOB}cancel:{jid}"' not in source
