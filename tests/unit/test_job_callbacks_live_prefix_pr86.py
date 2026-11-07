from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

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

    async def _clear_keyboard(chat_id, message_id, *args, **kwargs):
        del args, kwargs
        edits.append({"chat_id": chat_id, "message_id": message_id, "kind": "clear_keyboard"})

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_edit_message_kb = _edit_message_kb
    tg_bot_api_module.tg_clear_keyboard = _clear_keyboard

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
    assert answers == [module.CANCEL_REQUESTED_TEXT]
    # 提示要说实话：取消只拦得住还没开始的任务，已经开始的会做完（以前写「稍后生效」，用户以为一定能取消掉）
    assert "稍后生效" not in answers[0] and "已经在执行的会做完" in answers[0]
    # 只收起取消按钮，不改正文：任务这时可能已经把这条消息改成最终回执，拿旧快照回写会把回执盖掉
    assert edits == [{"chat_id": 1, "message_id": 2, "kind": "clear_keyboard"}]


@pytest.mark.parametrize("status", ["done", "failed", "cancelled"])
def test_job_callbacks_finished_job_is_not_cancelled_and_receipt_untouched(monkeypatch, status: str) -> None:
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    module.jobs_tbl.get_job = lambda job_id: {"job_id": job_id, "chat_id": 1, "user_id": 7, "status": status}

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:finished-1",
                "id": "cb-finished",
                "from": {"id": 7},
                "message": {"chat": {"id": 1}, "message_id": 2, "text": "✅ 已提交 2 条"},
            }
        )
    )

    assert cancel_requests == []
    assert answers == ["任务已结束，无需取消"]
    assert edits == []


def test_job_callbacks_foreign_user_on_finished_job_gets_no_auth_not_status(monkeypatch) -> None:
    """先校验归属再看状态：别人的任务连「结束没有」都不告诉。"""
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    module.jobs_tbl.get_job = lambda job_id: {"job_id": job_id, "chat_id": 1, "user_id": 7, "status": "done"}

    asyncio.run(
        module.on_job_callback(
            {
                "data": "job:cancel:finished-2",
                "id": "cb-foreign-finished",
                "from": {"id": 8},
                "message": {"chat": {"id": 1}, "message_id": 2, "text": "✅ 已提交 2 条"},
            }
        )
    )

    assert cancel_requests == []
    assert answers == ["无权取消该任务"]
    assert edits == []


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
    assert answers == [module.CANCEL_REQUESTED_TEXT]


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


def _owner_cancel_cb(job_id: str) -> dict:
    return {"data": f"job:cancel:{job_id}", "id": "cb-race", "from": {"id": 7}, "message": {"chat": {"id": 1}, "message_id": 9, "text": "job"}}


@pytest.mark.parametrize("status", ["done", "failed", "cancelled"])
def test_job_callbacks_job_finishing_during_cancel_keeps_receipt_buttons(monkeypatch, status: str) -> None:
    """读任务时还在跑、写完取消标记时已经结束：这条消息已经是最终回执（可能带「复制链接」等按钮），不清它的键盘。"""
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    reads = {"n": 0}

    def _get_job(job_id):
        reads["n"] += 1
        return {"job_id": job_id, "chat_id": 1, "user_id": 7, "status": "running" if reads["n"] == 1 else status}

    module.jobs_tbl.get_job = _get_job

    asyncio.run(module.on_job_callback(_owner_cancel_cb("race-1")))

    assert cancel_requests == ["race-1"]
    assert answers == [module.CANCEL_REQUESTED_TEXT]
    assert edits == []


def test_job_callbacks_recheck_failure_still_clears_keyboard(monkeypatch) -> None:
    """取消标记写进去以后再读任务失败：照旧收起取消按钮（任务多半还没结束）。"""
    module, _prefixes_module, answers, edits, cancel_requests = _load_job_callbacks_with_fake_prefix_modules(monkeypatch)
    reads = {"n": 0}

    def _get_job(job_id):
        reads["n"] += 1
        if reads["n"] > 1:
            raise RuntimeError("database is locked")
        return {"job_id": job_id, "chat_id": 1, "user_id": 7, "status": "running"}

    module.jobs_tbl.get_job = _get_job

    asyncio.run(module.on_job_callback(_owner_cancel_cb("race-2")))

    assert cancel_requests == ["race-2"]
    assert edits == [{"chat_id": 1, "message_id": 9, "kind": "clear_keyboard"}]
