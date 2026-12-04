from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from tg_bot.common import pick_ui
from tg_bot.features.share import callbacks


class _GuardContext:
    def __init__(self, ok: bool = True) -> None:
        self._ok = ok

    async def __aenter__(self) -> bool:
        return self._ok

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


class _GuardFactory:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.calls: list[tuple[str, float]] = []

    def guard(self, key: str, ttl_sec: float) -> _GuardContext:
        self.calls.append((key, ttl_sec))
        return _GuardContext(self.ok)


class _FakeTask:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class _FakeProgress:
    def __init__(self) -> None:
        self.steps: list[tuple[int, int, str, bool | None]] = []
        self.infos: list[str] = []
        self.done_fails: list[str] = []
        self.set_with_kb_calls: list[tuple[str, dict[str, Any] | None, int]] = []
        self.finish_calls: list[tuple[str, dict[str, Any] | None, bool]] = []
        self.heartbeat_task = _FakeTask()
        self.heartbeat_stop = asyncio.Event()
        self.heartbeat_hint = ""

    async def step(self, idx: int, total: int, desc: str, *, ok: bool | None = None, throttle_ms: int = 900) -> None:
        self.steps.append((idx, total, desc, ok))

    async def info(self, desc: str) -> None:
        self.infos.append(desc)

    async def done_fail(self, desc: str) -> None:
        self.done_fails.append(desc)

    async def set_with_kb(self, body: str, reply_markup: dict[str, Any] | None, *, throttle_ms: int = 900) -> None:
        self.set_with_kb_calls.append((body, reply_markup, throttle_ms))

    async def finish_with_kb(self, body: str, reply_markup: dict[str, Any] | None, *, keep_title: bool = True) -> int:
        self.finish_calls.append((body, reply_markup, keep_title))
        return 11

    def start_heartbeat(self, *, interval_sec: float = 4.0, hint: str = "仍在处理中…") -> tuple[_FakeTask, asyncio.Event]:
        self.heartbeat_hint = hint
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
async def test_process_pick_callback_rejects_invalid_callback_data(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple[str, str]] = []
    edits: list[tuple[int, int, str, dict[str, Any] | None]] = []

    async def fake_answer(cbid: str, text: str) -> None:
        answers.append((cbid, text))

    async def fake_edit(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        edits.append((chat_id, message_id, text, reply_markup))

    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", fake_answer, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", fake_edit, raising=False)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}broken"))

    assert answers == [("cb-1", "参数错误")]
    assert edits == [(42, 11, "❌ 参数错误：回调数据无效（已记录日志）", {"inline_keyboard": []})]


@pytest.mark.asyncio
async def test_process_pick_callback_cancel_rejects_unauthorized_user(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list[str] = []
    guard = _GuardFactory()

    async def fake_edit(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        edits.append(text)

    monkeypatch.setattr(callbacks, "CALLBACK_GUARD", guard)
    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "get_pending_choice", lambda tok: {"chat_id": 42, "user_id": 99}, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", fake_edit, raising=False)
    answers: list[tuple[str, str, tuple[Any, ...]]] = []

    async def fake_answer(cbid: str, text: str, *args: Any) -> None:
        answers.append((cbid, text, args))

    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", fake_answer, raising=False)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:x"))

    # 取消和提交共用一把锁；别人点的只弹窗，不改发起人的候选消息
    assert guard.calls == [("sharepick:42:11:tok", 30.0)]
    assert edits == []
    assert answers == [("cb-1", "无权限：只有发起人能选择", (True,))]


@pytest.mark.asyncio
async def test_process_pick_callback_renders_correction_choices(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list[tuple[str, dict[str, Any] | None]] = []

    async def fake_edit(chat_id: int, message_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        edits.append((text, reply_markup))

    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(
        callbacks._deps(),
        "get_pending_choice",
        lambda tok: {
            "chat_id": 42,
            "user_id": 7,
            "candidates": [{"title": "Foo"}, {"title": "Bar"}],
        },
        raising=False,
    )
    monkeypatch.setattr(callbacks, "format_candidate_line", lambda idx, cand: f"{idx}. {cand['title']}")
    monkeypatch.setattr(callbacks, "build_pick_keyboard", lambda tok, cands: {"inline_keyboard": [[{"text": "pick"}]]})
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", fake_edit, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", lambda cbid, text: asyncio.sleep(0), raising=False)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:e"))

    assert edits == [
        (
            "✏️ 纠错：请选择正确条目（会更新绑定，并用于下次自动识别）\n0. Foo\n1. Bar",
            {"inline_keyboard": [[{"text": "pick"}]]},
        )
    ]


@pytest.mark.asyncio
async def test_process_pick_callback_commit_enqueues_background_job(monkeypatch: pytest.MonkeyPatch) -> None:
    deleted_tokens: list[str] = []
    spawned: dict[str, Any] = {}
    progress = _FakeProgress()
    guard = _GuardFactory()

    async def fake_spawn(coro, **kwargs):  # type: ignore[no-untyped-def]
        spawned["kwargs"] = kwargs
        spawned["coro"] = coro
        coro.close()

    async def fake_answer(cbid: str, text: str) -> None:
        return None

    async def fake_ensure(*, chat_id: int, message_id: int | None, job_id: str, title: str, initial: str) -> _FakeProgress:
        spawned["ensure"] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "job_id": job_id,
            "title": title,
            "initial": initial,
        }
        return progress

    monkeypatch.setattr(callbacks, "CALLBACK_GUARD", guard)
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
    monkeypatch.setattr(callbacks._deps(), "delete_pending_choice", lambda tok: deleted_tokens.append(tok), raising=False)
    monkeypatch.setattr(callbacks, "spawn_bg_task", fake_spawn)
    monkeypatch.setattr(callbacks, "_new_job_id", lambda: "job123")
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", fake_answer, raising=False)
    monkeypatch.setattr(callbacks.TgProgressMessage, "ensure", staticmethod(fake_ensure))

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:0"))

    assert deleted_tokens == ["tok"]
    assert progress.steps == [(1, 5, "已收到选择，开始处理", True)]
    assert spawned["kwargs"]["name"] == "tg_share_pick_commit:job123"
    assert spawned["kwargs"]["tmdb_id"] == 1001
    assert guard.calls == [("sharepick:42:11:tok", 60.0)]


@pytest.mark.asyncio
async def test_process_pick_callback_commit_shows_visible_feedback_when_pending_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    # H8: pending 缺失（过期/已处理）时不再静默清键盘，而是编辑出可见提示 + 清空键盘，
    # 让用户知道该选择已失效，而非点了没反应的死路。
    edits: list[tuple[int, int, str, Any]] = []
    guard = _GuardFactory()

    async def fake_edit(chat_id: int, message_id: int, text: str, reply_markup: Any = None) -> None:
        edits.append((chat_id, message_id, text, reply_markup))

    monkeypatch.setattr(callbacks, "CALLBACK_GUARD", guard)
    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "get_pending_choice", lambda tok: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", fake_edit, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", lambda cbid, text: asyncio.sleep(0), raising=False)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:0"))

    assert len(edits) == 1
    chat_id, message_id, text, reply_markup = edits[0]
    assert (chat_id, message_id) == (42, 11)
    assert "过期" in text or "已处理" in text
    assert reply_markup == {"inline_keyboard": []}


@pytest.mark.asyncio
async def test_process_pick_callback_delegates_to_route_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    ctx = SimpleNamespace(action="x")

    async def fake_parse(cb):  # type: ignore[no-untyped-def]
        calls.append("parse")
        assert cb["data"] == f"{pick_ui.CB_PREFIX}tok:x"
        return ctx

    async def fake_route(route_ctx, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("route")
        assert route_ctx is ctx
        assert set(kwargs) == {"cancel_action", "correction_action", "commit_action"}

    monkeypatch.setattr(callbacks, "parse_and_authorize_callback", fake_parse)
    monkeypatch.setattr(callbacks, "route_pick_callback", fake_route, raising=False)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:x"))

    assert calls == ["parse", "route"]


def test_build_share_entry_trace_exposes_submit_owner_and_fallback() -> None:
    trace = callbacks.build_share_entry_trace(tmdb_id=None)

    assert trace == {
        "route": "share_entry",
        "submit_owner": "share_submit_workflow",
        "fallback_reply_code": "share_no_tmdb_fallback",
        "steps": ["route", "submit", "fallback"],
    }


def test_build_share_entry_trace_omits_fallback_when_tmdb_id_exists() -> None:
    trace = callbacks.build_share_entry_trace(tmdb_id=2024)

    assert trace == {
        "route": "share_entry",
        "submit_owner": "share_submit_workflow",
        "fallback_reply_code": None,
        "steps": ["route", "submit"],
    }


def test_callbacks_owner_reads_live_cb_prefix_from_pick_ui(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pick_ui, "CB_PREFIX", "owner-live:", raising=False)

    cb = _make_callback("owner-live:tok:x")
    assert cb["data"].startswith(pick_ui.CB_PREFIX)


@pytest.mark.asyncio
async def test_parse_and_authorize_callback_delegates_invalid_response_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_response(**kwargs):  # type: ignore[no-untyped-def]
        calls.append("respond")
        assert kwargs["callback_id"] == "cb-1"
        assert kwargs["chat_id"] == 42
        assert kwargs["message_id"] == 11
        assert kwargs["data"] == f"{pick_ui.CB_PREFIX}broken"

    monkeypatch.setattr(callbacks, "respond_invalid_callback_data", fake_response, raising=False)

    result = await callbacks.parse_and_authorize_callback(_make_callback(f"{pick_ui.CB_PREFIX}broken"))

    assert result is None
    assert calls == ["respond"]


@pytest.mark.asyncio
async def test_share_pick_commit_job_quick_sub_success_cleans_up_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _FakeProgress()
    budget_task = _FakeTask()

    async def fake_build_subscribe_payload(**kwargs):  # type: ignore[no-untyped-def]
        return SimpleNamespace(name="Foo")

    async def fake_create_mediahelp_sub_task(payload):  # type: ignore[no-untyped-def]
        return True, None

    def fake_create_task(coro, *, name: str | None = None):  # type: ignore[no-untyped-def]
        coro.close()
        return budget_task

    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks.asyncio, "create_task", fake_create_task)
    monkeypatch.setattr(
        callbacks._deps(),
        "get_settings",
        lambda: SimpleNamespace(
            CLOUD115_COOKIE="",
            TG_BUDGET_TOTAL_SEC=5.0,
            TG_BUDGET_SHARE115_FAST_SEC=0.1,
            TG_BUDGET_SHARE115_DEEP_SEC=0.1,
            TG_BUDGET_TMDB_DETAIL_SEC=0.1,
            MEDIAHELP_TOKEN="token",
        ),
        raising=False,
    )
    monkeypatch.setattr(callbacks._deps(), "build_subscribe_payload", fake_build_subscribe_payload, raising=False)
    monkeypatch.setattr(callbacks._deps(), "create_mediahelp_sub_task", fake_create_mediahelp_sub_task, raising=False)
    monkeypatch.setattr(callbacks._deps(), "have_token", lambda: False, raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_mapping", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_title_mapping", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_series_mapping", lambda **kwargs: None, raising=False)

    await callbacks._share_pick_commit_job(
        pm=progress,
        chat_id=42,
        message_id=11,
        user_id=7,
        item_snapshot={},
        candidate={"title": "Foo", "media_type": "movie", "year": 2024},
        tmdb_id=1001,
        share_url="quick_sub:foo",
        share_code="",
        receive_code="",
        season=None,
        job_id="job123",
        share_code_hash="hash123",
    )

    # 结果作为最终回执写一次（之后心跳不再改它），不挂「⏳ 处理中」标题
    assert progress.set_with_kb_calls == []
    assert len(progress.finish_calls) == 1
    assert progress.finish_calls[0][0].startswith("✅ 已创建订阅")
    assert progress.finish_calls[0][1:] == ({"inline_keyboard": []}, False)
    assert progress.heartbeat_stop.is_set()
    assert progress.heartbeat_task.cancelled is True
    assert budget_task.cancelled is True


@pytest.mark.asyncio
async def test_scan_share_best_candidate_uses_live_share115_client_from_dependency_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    class _LiveClient:
        def __init__(self, *, cookie: str) -> None:
            seen.append(f"init:{cookie}")
            self.cookie = cookie

        async def __aenter__(self):
            seen.append("enter")
            return self

        async def __aexit__(self, exc_type, exc, tb) -> bool:
            del exc_type, exc, tb
            seen.append("exit")
            return False

    async def fake_resolve(client, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"resolve:{client.cookie}:{kwargs['share_code']}")
        return {"ok": True, "best_file_id": "file-1"}

    monkeypatch.setattr(callbacks._deps(), "share115_client_cls", lambda: _LiveClient, raising=False)
    monkeypatch.setattr(callbacks._deps(), "resolve_best_video_for_share", fake_resolve, raising=False)

    ctx = callbacks.SharePickCommitContext(
        pm=_FakeProgress(),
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
    state = callbacks.SharePickJobState(
        settings=SimpleNamespace(CLOUD115_COOKIE="cookie-live"),
        budget_fast=0.1,
        budget_deep=0.1,
    )

    best = await callbacks._scan_share_best_candidate(ctx, state)

    assert best == {"ok": True, "best_file_id": "file-1"}
    assert seen == ["init:cookie-live", "enter", "resolve:cookie-live:sc001", "exit"]


@pytest.mark.asyncio
async def test_handle_correction_action_delegates_to_render_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    ctx = callbacks.SharePickCallbackContext(
        callback_id="cb-1",
        raw_data=f"{pick_ui.CB_PREFIX}tok:e",
        token="tok",
        action="e",
        chat_id=42,
        user_id=7,
        message_id=11,
    )

    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(
        callbacks._deps(),
        "get_pending_choice",
        lambda tok: {
            "chat_id": 42,
            "user_id": 7,
            "candidates": [{"title": "Foo"}, {"title": "Bar"}],
        },
        raising=False,
    )

    async def fake_render(route_ctx, item, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("render")
        assert route_ctx is ctx
        assert item["candidates"][0]["title"] == "Foo"
        assert set(kwargs) == {"build_text", "build_keyboard", "edit_message", "send_message"}

    monkeypatch.setattr(callbacks, "render_correction_choices", fake_render, raising=False)

    await callbacks.handle_correction_action(ctx)

    assert calls == ["render"]


@pytest.mark.asyncio
async def test_handle_cancel_action_delegates_to_action_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    ctx = callbacks.SharePickCallbackContext(
        callback_id="cb-1",
        raw_data=f"{pick_ui.CB_PREFIX}tok:x",
        token="tok",
        action="x",
        chat_id=42,
        user_id=7,
        message_id=11,
    )

    async def fake_run(route_ctx, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("cancel")
        assert route_ctx is ctx
        assert set(kwargs) == {
            "with_pending_choice",
            "delete_pending_choice",
            "edit_message",
        }

    monkeypatch.setattr(callbacks, "run_cancel_action", fake_run, raising=False)

    await callbacks.handle_cancel_action(ctx)

    assert calls == ["cancel"]


@pytest.mark.asyncio
async def test_handle_correction_action_delegates_to_action_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    ctx = callbacks.SharePickCallbackContext(
        callback_id="cb-1",
        raw_data=f"{pick_ui.CB_PREFIX}tok:e",
        token="tok",
        action="e",
        chat_id=42,
        user_id=7,
        message_id=11,
    )

    async def fake_run(route_ctx, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("correction")
        assert route_ctx is ctx
        assert set(kwargs) == {
            "with_pending_choice",
            "render_correction_choices",
            "build_text",
            "build_keyboard",
            "edit_message",
            "send_message",
        }

    monkeypatch.setattr(callbacks, "run_correction_action", fake_run, raising=False)

    await callbacks.handle_correction_action(ctx)

    assert calls == ["correction"]


@pytest.mark.asyncio
async def test_handle_commit_action_delegates_to_action_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    ctx = callbacks.SharePickCallbackContext(
        callback_id="cb-1",
        raw_data=f"{pick_ui.CB_PREFIX}tok:0",
        token="tok",
        action="0",
        chat_id=42,
        user_id=7,
        message_id=11,
    )

    async def fake_run(route_ctx, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("commit")
        assert route_ctx is ctx
        assert set(kwargs) == {
            "with_pending_choice",
            "prepare_commit_context",
            "spawn_commit_job",
            "handle_invalid_index",
        }

    monkeypatch.setattr(callbacks, "run_commit_action", fake_run, raising=False)

    await callbacks.handle_commit_action(ctx)

    assert calls == ["commit"]


@pytest.mark.asyncio
async def test_handle_cmd_map_delegates_to_command_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_run(chat_id, args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("map")
        assert chat_id == 42
        assert args == "demo"
        assert set(kwargs) == {"logger"}

    monkeypatch.setattr(callbacks._deps(), "run_map_command", fake_run, raising=False)
    monkeypatch.setattr(
        callbacks,
        "run_map_command",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("owner 不应绕过 _DEPS.run_map_command")),
        raising=False,
    )

    await callbacks.handle_cmd_map(42, "demo")

    assert calls == ["map"]


@pytest.mark.asyncio
async def test_handle_cmd_unbind_delegates_to_command_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_run(chat_id, args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("unbind")
        assert chat_id == 42
        assert args == "demo"
        assert set(kwargs) == {"logger"}

    monkeypatch.setattr(callbacks._deps(), "run_unbind_command", fake_run, raising=False)
    monkeypatch.setattr(
        callbacks,
        "run_unbind_command",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("owner 不应绕过 _DEPS.run_unbind_command")),
        raising=False,
    )

    await callbacks.handle_cmd_unbind(42, "demo")

    assert calls == ["unbind"]


@pytest.mark.asyncio
async def test_share_pick_commit_job_reports_visible_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _FakeProgress()

    async def fake_handle_share_link(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("boom")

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
    monkeypatch.setattr(callbacks._deps(), "upsert_mapping", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_title_mapping", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_series_mapping", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "handle_share_link", fake_handle_share_link, raising=False)
    monkeypatch.setattr(
        callbacks,
        "upsert_mapping",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("owner 不应绕过 _DEPS.upsert_mapping")),
        raising=False,
    )
    monkeypatch.setattr(
        callbacks,
        "upsert_title_mapping",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("owner 不应绕过 _DEPS.upsert_title_mapping")),
        raising=False,
    )
    monkeypatch.setattr(
        callbacks,
        "upsert_series_mapping",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("owner 不应绕过 _DEPS.upsert_series_mapping")),
        raising=False,
    )
    monkeypatch.setattr(
        callbacks,
        "handle_share_link",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("owner 不应绕过 _DEPS.handle_share_link")),
        raising=False,
    )

    await callbacks._share_pick_commit_job(
        pm=progress,
        chat_id=42,
        message_id=11,
        user_id=7,
        item_snapshot={},
        candidate={"title": "Foo", "media_type": "movie", "year": 2024},
        tmdb_id=1001,
        share_url="https://115.com/s/demo",
        share_code="",
        receive_code="",
        season=None,
        job_id="job123",
        share_code_hash="hash123",
    )

    assert progress.done_fails
    assert progress.done_fails[-1].startswith("处理失败：boom")
    assert progress.heartbeat_stop.is_set()
    assert progress.heartbeat_task.cancelled is True


@pytest.mark.asyncio
async def test_share_pick_commit_job_delegates_to_stage_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _FakeProgress()
    calls: list[str] = []

    def fake_prepare(ctx, state):  # type: ignore[no-untyped-def]
        calls.append("prepare")
        assert ctx.job_id == "job123"
        state.settings = SimpleNamespace()

    async def fake_runner(ctx, state, **kwargs):  # type: ignore[no-untyped-def]
        calls.append("runner")
        assert ctx.job_id == "job123"
        assert set(kwargs) == {
            "scan_share_and_compute_signature",
            "fetch_tmdb_detail_stage",
            "persist_mapping_stage",
            "subscribe_and_finalize_stage",
        }

    def fake_cleanup(state):  # type: ignore[no-untyped-def]
        calls.append("cleanup")

    monkeypatch.setattr(callbacks, "prepare_progress_runtime", fake_prepare)
    monkeypatch.setattr(callbacks, "run_share_pick_commit_pipeline", fake_runner, raising=False)
    monkeypatch.setattr(callbacks, "cleanup_share_pick_runtime", fake_cleanup)

    await callbacks._share_pick_commit_job(
        pm=progress,
        chat_id=42,
        message_id=11,
        user_id=7,
        item_snapshot={},
        candidate={"title": "Foo", "media_type": "movie", "year": 2024},
        tmdb_id=1001,
        share_url="https://115.com/s/demo",
        share_code="sc123",
        receive_code="rc123",
        season=1,
        job_id="job123",
        share_code_hash="hash123",
    )

    assert calls == ["prepare", "runner", "cleanup"]


@pytest.mark.asyncio
async def test_persist_mapping_stage_keeps_zero_year_fallback_for_manual_pick(monkeypatch: pytest.MonkeyPatch) -> None:
    observed: dict[str, list[dict[str, Any]]] = {"share": [], "title": [], "series": []}

    async def _run_to_thread_capture(func, /, *args, **kwargs):  # type: ignore[no-untyped-def]
        return func(*args, **kwargs)

    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread_capture)
    monkeypatch.setattr(callbacks._deps(), "upsert_mapping", lambda **kwargs: observed["share"].append(kwargs), raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_title_mapping", lambda **kwargs: observed["title"].append(kwargs), raising=False)
    monkeypatch.setattr(callbacks._deps(), "upsert_series_mapping", lambda **kwargs: observed["series"].append(kwargs), raising=False)
    monkeypatch.setattr(
        callbacks._deps(),
        "make_title_fingerprint",
        lambda title, year, media_type, season: f"{title}|{year}|{media_type}|{season}",
        raising=False,
    )
    monkeypatch.setattr(callbacks._deps(), "make_series_fingerprints", lambda title, year: [f"{title}|{year}"], raising=False)

    ctx = callbacks.SharePickCommitContext(
        pm=_FakeProgress(),
        chat_id=42,
        message_id=11,
        user_id=7,
        item_snapshot={"evidence_title": "Foo"},
        candidate={"title": "Foo", "media_type": "tv", "year": "N/A"},
        tmdb_id=1001,
        share_url="https://115.com/s/demo",
        share_code="sc001",
        receive_code="rc001",
        season=1,
        job_id="job123",
        share_code_hash="hash123",
    )
    state = callbacks.SharePickJobState(
        season_i=1,
        evidence_media_type="tv",
        det_zh=None,
        det_en=None,
    )

    await callbacks.persist_mapping_stage(ctx, state)

    assert observed["share"] and observed["share"][0]["year"] == 0
    assert observed["share"][0]["evidence_year"] == 0
    assert observed["title"] and observed["title"][0]["year"] == 0
    assert observed["title"][0]["fp"] == "Foo|0|tv|1"
    assert observed["series"] and observed["series"][0]["year"] == 0
