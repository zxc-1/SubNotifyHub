from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
JOB_CALLBACKS_PATH = ROOT / "tg_bot/common/job_callbacks.py"


def _load_job_callbacks_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_pkg = ModuleType("tg_bot.storage")
    storage_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
    )

    answers: list[str] = []
    edits: list[dict[str, object]] = []

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(_cbid, text, *args, **kwargs):
        del args, kwargs
        answers.append(text)

    async def _edit_message_kb(chat_id, message_id, text, reply_markup=None, *args, **kwargs):
        del args, kwargs
        edits.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_edit_message_kb = _edit_message_kb

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(JOB="job:")

    cancel_requests: list[str] = []
    jobs_module = ModuleType("tg_bot.storage.tables.jobs")
    jobs_module.get_job = lambda job_id: {"job_id": job_id, "chat_id": 1, "user_id": 7}
    jobs_module.request_cancel = lambda job_id: cancel_requests.append(job_id)

    module = ModuleType("tg_bot.common.job_callbacks")
    module.__file__ = str(JOB_CALLBACKS_PATH)
    module.__package__ = "tg_bot.common"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.storage.tables.jobs": jobs_module,
        "tg_bot.common.job_callbacks": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(JOB_CALLBACKS_PATH.read_text(encoding="utf-8"), str(JOB_CALLBACKS_PATH), "exec"), module.__dict__)
    return module, prefixes_module, answers, edits, cancel_requests


def test_job_callbacks_export_follows_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module, _answers, _edits, _cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(JOB="job_new:")

    assert module.JOB_PREFIX == "job_new:"


def test_job_callbacks_gate_follows_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(JOB="job_new:")

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:old-1",
                "id": "cb-old",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 2, "text": "old"},
            }
        )
    )
    asyncio.run(
        module.on_job_callback(
            {
                "data": "job_new:cancel:new-1",
                "id": "cb-new",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 2, "text": "new"},
            }
        )
    )

    assert cancel_requests == ["new-1"]
    assert answers == ["已请求取消，稍后生效"]
    assert edits[-1]["text"] == "new\n\n⏳ 取消请求已提交…"


def test_job_callbacks_rejects_foreign_user_cancel(monkeypatch) -> None:
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    module.jobs_tbl.get_job = lambda job_id: {"job_id": job_id, "chat_id": 100, "user_id": 1}

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:job-1",
                "id": "cb-foreign",
                "from": {"id": 2},
                "message": {"chat": {"id": 100}, "message_id": 5, "text": "job"},
            }
        )
    )

    assert cancel_requests == []
    assert answers == ["无权取消该任务"]
    assert edits == []


def test_job_callbacks_rejects_cancel_when_job_missing_owner_fields(monkeypatch) -> None:
    """Fail-closed: a job without owner (chat_id/user_id) must not be cancelable by anyone."""
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    module.jobs_tbl.get_job = lambda job_id: {"job_id": job_id, "chat_id": 0, "user_id": 0}

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:orphan-1",
                "id": "cb-orphan",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 9, "text": "job"},
            }
        )
    )

    assert cancel_requests == []
    assert answers == ["无权取消该任务"]
    assert edits == []


def test_job_callbacks_rejects_cancel_when_job_missing_user_id(monkeypatch) -> None:
    """Fail-closed: partial owner (chat only, no user) must also be rejected."""
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    module.jobs_tbl.get_job = lambda job_id: {"job_id": job_id, "chat_id": 1, "user_id": 0}

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:orphan-2",
                "id": "cb-orphan2",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 9, "text": "job"},
            }
        )
    )

    assert cancel_requests == []
    assert answers == ["无权取消该任务"]
    assert edits == []


def test_job_callbacks_allows_cancel_when_owner_matches(monkeypatch) -> None:
    """Full owner match (chat_id + user_id) is still allowed."""
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    module.jobs_tbl.get_job = lambda job_id: {"job_id": job_id, "chat_id": 1, "user_id": 7}

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:owned-1",
                "id": "cb-owned",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 9, "text": "job"},
            }
        )
    )

    assert cancel_requests == ["owned-1"]
    assert answers == ["已请求取消，稍后生效"]


def test_job_callbacks_lookup_failure_returns_retryable_error(monkeypatch) -> None:
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)

    def _fail_get_job(_job_id):
        raise RuntimeError("db locked")

    module.jobs_tbl.get_job = _fail_get_job

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:job-lookup-fail",
                "id": "cb-lookup-fail",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 6, "text": "job"},
            }
        )
    )

    assert cancel_requests == []
    assert answers == ["取消失败，请稍后重试"]
    assert edits == []


def test_job_callbacks_cancel_write_failure_does_not_report_success_or_clear_keyboard(monkeypatch) -> None:
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)

    def _fail_request_cancel(job_id):
        cancel_requests.append(job_id)
        raise RuntimeError("db locked")

    module.jobs_tbl.request_cancel = _fail_request_cancel

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:job-2",
                "id": "cb-cancel-fail",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 6, "text": "job"},
            }
        )
    )

    assert cancel_requests == ["job-2"]
    assert answers == ["取消失败，请稍后重试"]
    assert edits == []


def test_job_callbacks_source_does_not_freeze_prefix() -> None:
    source = JOB_CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "JOB_PREFIX = CBPrefix.JOB" not in source
