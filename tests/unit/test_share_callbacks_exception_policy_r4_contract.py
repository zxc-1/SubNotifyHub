from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from tg_bot.common import pick_ui
from tg_bot.features.share import callbacks


class _GuardContext:
    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _GuardFactory:
    def guard(self, key: str, ttl_sec: float) -> _GuardContext:
        return _GuardContext()


class _FakeProgress:
    def __init__(self) -> None:
        self.steps: list[tuple[int, int, str, bool | None]] = []
        self.done_fails: list[str] = []
        self.heartbeat_stop = asyncio.Event()
        self.heartbeat_task = SimpleNamespace(cancel=lambda: None)
        self.set_with_kb_calls: list[tuple[str, dict[str, Any] | None, int]] = []

    async def step(self, idx: int, total: int, desc: str, *, ok: bool | None = None, throttle_ms: int = 900) -> None:
        self.steps.append((idx, total, desc, ok))

    async def info(self, _desc: str) -> None:
        return None

    async def done_fail(self, desc: str) -> None:
        self.done_fails.append(desc)

    async def set_with_kb(self, body: str, reply_markup: dict[str, Any] | None, *, throttle_ms: int = 900) -> None:
        self.set_with_kb_calls.append((body, reply_markup, throttle_ms))

    def start_heartbeat(self, *, interval_sec: float = 4.0, hint: str = "仍在处理中…") -> tuple[Any, asyncio.Event]:
        return self.heartbeat_task, self.heartbeat_stop


async def _run_to_thread(func, /, *args, **kwargs):  # type: ignore[no-untyped-def]
    return func(*args, **kwargs)


def _make_callback(data: str, *, user_id: int = 7) -> dict[str, Any]:
    return {
        "id": "cb-1",
        "data": data,
        "from": {"id": user_id},
        "message": {
            "message_id": 11,
            "chat": {"id": 42},
        },
    }


@pytest.mark.asyncio
async def test_ack_failure_is_best_effort_and_still_routes_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list[tuple[int, int, str]] = []
    seen_answers: list[tuple[str, str]] = []

    async def _answer(callback_id: str, text: str) -> None:
        seen_answers.append((callback_id, text))
        raise RuntimeError("tg ack down")

    async def _edit(chat_id: int, message_id: int, text: str, **_kwargs: object) -> None:
        edits.append((chat_id, message_id, text))

    monkeypatch.setattr(callbacks, "CALLBACK_GUARD", _GuardFactory())
    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "get_pending_choice", lambda tok: {"chat_id": 42, "user_id": 7}, raising=False)
    monkeypatch.setattr(callbacks._deps(), "delete_pending_choice", lambda tok: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", _answer, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", _edit, raising=False)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:x"))

    # M2: cancel 为瞬时操作，早 ACK 改为静默停 spinner（空文案）。
    # 即便 ACK 抛错（best-effort），cancel 仍需走通并把消息编辑成「已取消」。
    assert seen_answers == [("cb-1", "")]
    assert edits == [(42, 11, "❌ 已取消")]


@pytest.mark.asyncio
async def test_spawn_failure_marks_progress_failed_instead_of_silent_success(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _FakeProgress()

    async def _ensure(*, chat_id: int, message_id: int | None, job_id: str, title: str, initial: str) -> _FakeProgress:
        return progress

    async def _spawn_bg_task(coro, **_kwargs):  # type: ignore[no-untyped-def]
        coro.close()
        raise RuntimeError("event loop closed")

    monkeypatch.setattr(callbacks, "CALLBACK_GUARD", _GuardFactory())
    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(
        callbacks._deps(),
        "get_pending_choice",
        lambda tok: {
            "chat_id": 42,
            "user_id": 7,
            "share_url": "https://115.com/s/demo",
            "share_code": "sc123",
            "receive_code": "rc123",
            "season": 1,
            "candidates": [{"tmdb_id": 1001, "title": "Foo", "media_type": "tv", "year": 2024}],
        },
        raising=False,
    )
    monkeypatch.setattr(callbacks._deps(), "delete_pending_choice", lambda tok: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", lambda cbid, text: asyncio.sleep(0), raising=False)
    monkeypatch.setattr(callbacks.TgProgressMessage, "ensure", staticmethod(_ensure))
    monkeypatch.setattr(callbacks, "spawn_bg_task", _spawn_bg_task)
    monkeypatch.setattr(callbacks, "_new_job_id", lambda: "job123")

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:0"))

    assert progress.done_fails
    assert progress.done_fails[-1].startswith("后台任务启动失败：event loop closed")


@pytest.mark.asyncio
async def test_primary_share_mapping_failure_aborts_pipeline_with_visible_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _FakeProgress()

    def _upsert_mapping(**_kwargs: Any) -> None:
        raise RuntimeError("sqlite locked")

    async def _handle_share_link(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("主绑定失败后不应继续创建订阅")

    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(
        callbacks._deps(),
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_COOKIE="",
            TG_BUDGET_TOTAL_SEC=0.0,
            TG_BUDGET_SHARE115_FAST_SEC=0.1,
            TG_BUDGET_SHARE115_DEEP_SEC=0.1,
            TG_BUDGET_TMDB_DETAIL_SEC=0.1,
            MEDIAHELP_TOKEN="",
        ),
        raising=False,
    )
    monkeypatch.setattr(callbacks._deps(), "upsert_mapping", _upsert_mapping, raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_title_mapping", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_series_mapping", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "handle_share_link", _handle_share_link, raising=False)

    await callbacks._share_pick_commit_job(
        pm=progress,
        chat_id=42,
        message_id=11,
        user_id=7,
        item_snapshot={},
        candidate={"title": "Foo", "media_type": "movie", "year": 2024},
        tmdb_id=1001,
        share_url="https://115.com/s/demo",
        share_code="sc001",
        receive_code="rc001",
        season=None,
        job_id="job123",
        share_code_hash="hash123",
    )

    assert progress.done_fails
    assert progress.done_fails[-1].startswith("处理失败：sqlite locked")
