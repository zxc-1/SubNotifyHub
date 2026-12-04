from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import tg_bot.features.http_other.http_other_usecase as http_other_usecase

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/http_other/http_other_usecase.py"


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append(
            {
                "level": "warn_once",
                "msg": msg,
                "args": args,
                "key": key,
                "kwargs": kwargs,
            }
        )

    def warn(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append(
            {
                "level": "warn",
                "msg": msg,
                "args": args,
                "key": key,
                "kwargs": kwargs,
            }
        )

    def detail(self, *_args, **_kwargs) -> None:
        return None


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("http_other.usecase.")
    return f"{owner}:{reason}"


def _owner_key(site: str, reason: str) -> str:
    return f"http_other.usecase:{_owner_reason(site, reason)}"


def _assert_warn_event(
    event: dict[str, Any],
    *,
    expected_key: str,
    expected_site: str,
    expected_reason: str,
) -> None:
    expected_owner_reason = _owner_reason(expected_site, expected_reason)
    assert event["key"] == expected_key
    assert event["kwargs"]["site"] == expected_site
    assert event["kwargs"]["reason"] == expected_owner_reason
    degraded = event["kwargs"]["degraded"]
    assert isinstance(degraded, dict)
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_owner_reason
    assert degraded["recovered_by"] == "http_other.usecase.warn_once"
    assert degraded["impact_scope"] == "http_other"
    assert degraded.get("detail", "") == ""
    json.dumps(event["kwargs"], ensure_ascii=False)


async def _noop_async(*_args: Any, **_kwargs: Any) -> None:
    return None


def test_http_other_warn_sources_route_through_owner_helper() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "def _warn_http_other(" in source
    assert source.count("biz.warn_once(") == 1
    assert source.count("biz.warn(") <= 1
    assert "非关键异常已忽略" not in source


def test_http_other_degraded_context_import_is_lazy_for_fake_module_exec() -> None:
    source_before_logger = USECASE_PATH.read_text(encoding="utf-8").split("biz = get_biz_logger(__name__)", maxsplit=1)[0]

    assert "from core.exceptions import build_degraded_context" not in source_before_logger


def test_http_other_warn_key_and_reason_include_site_to_avoid_dedup_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(http_other_usecase, "biz", recorder)

    http_other_usecase._warn_http_other(
        "⚠️ first edit fallback：已回退为发送新消息。建议：检查消息编辑权限。",
        site="http_other.usecase.process_http_other_callback.back.edit_message",
        reason="edit_message_fallback",
    )
    http_other_usecase._warn_http_other(
        "⚠️ second edit fallback：已回退为发送新消息。建议：检查消息编辑权限。",
        site="http_other.usecase._render_preview.edit_message",
        reason="edit_message_fallback",
    )

    assert [event["key"] for event in recorder.events] == [
        _owner_key("http_other.usecase.process_http_other_callback.back.edit_message", "edit_message_fallback"),
        _owner_key("http_other.usecase._render_preview.edit_message", "edit_message_fallback"),
    ]
    assert len({event["key"] for event in recorder.events}) == 2
    assert len({event["kwargs"]["reason"] for event in recorder.events}) == 2


def test_http_other_warn_helper_enables_exc_info_when_exc_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(http_other_usecase, "biz", recorder)

    http_other_usecase._warn_http_other(
        "⚠️ HTTP other helper failed。建议：检查 traceback。",
        site="http_other.usecase._cleanup_h_sessions.cleanup",
        reason="session_cleanup_failed",
        exc=RuntimeError("cleanup failed"),
    )

    assert recorder.events[0]["kwargs"]["exc_info"] is True


@pytest.mark.asyncio
async def test_http_other_summary_session_data_is_json_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class _SessionManager:
        def create(self, *_args: Any, data: dict[str, Any], **_kwargs: Any) -> str:
            json.dumps(data, ensure_ascii=False)
            captured["data"] = data
            return "tok-json"

        def get_item(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    monkeypatch.setattr(http_other_usecase, "_cleanup_h_sessions", lambda: None)
    monkeypatch.setattr(http_other_usecase, "SESSION_MANAGER", _SessionManager())
    monkeypatch.setattr(http_other_usecase, "classify_url", lambda *_args, **_kwargs: ("recent", True))
    monkeypatch.setattr(http_other_usecase, "build_summary_text", lambda *_args, **_kwargs: "summary")
    monkeypatch.setattr(http_other_usecase, "build_summary_keyboard", lambda *_args, **_kwargs: {"inline_keyboard": []})

    async def _send_message_ret(*_args: Any, **_kwargs: Any) -> int:
        return 0

    monkeypatch.setattr(http_other_usecase, "tg_send_message_ret", _send_message_ret)

    await http_other_usecase.send_http_other_summary(
        chat_id=10,
        user_id=30,
        share_urls=[],
        http_other_urls=["https://example.com/a"],
        http_other_ctx={"https://example.com/a": "recent"},
    )

    assert captured["data"]["sel"] == [0]


def test_session_cleanup_warn_uses_session_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(http_other_usecase, "biz", recorder)
    monkeypatch.setattr(
        http_other_usecase,
        "SESSION_MANAGER",
        SimpleNamespace(cleanup=lambda: (_ for _ in ()).throw(RuntimeError("cleanup failed"))),
    )

    http_other_usecase._cleanup_h_sessions()

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("http_other.usecase._cleanup_h_sessions.cleanup", "session_cleanup_failed"),
        expected_site="http_other.usecase._cleanup_h_sessions.cleanup",
        expected_reason="session_cleanup_failed",
    )


@pytest.mark.asyncio
async def test_close_callback_clear_keyboard_warn_uses_callback_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(http_other_usecase, "biz", recorder)
    monkeypatch.setattr(http_other_usecase, "_http_other_cb_prefix", lambda: "http_other:")

    async def _require_callback(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"urls": [], "groups": [], "sel": set(), "share_urls": []}

    monkeypatch.setattr(
        http_other_usecase,
        "SESSION_MANAGER",
        SimpleNamespace(require_callback=_require_callback, pop=lambda *_args, **_kwargs: None),
    )
    monkeypatch.setattr(http_other_usecase, "tg_answer_callback", _noop_async)

    async def _clear_keyboard_boom(*_args: Any, **_kwargs: Any) -> None:
        raise ValueError("edit failed")

    monkeypatch.setattr(http_other_usecase, "tg_edit_message_clear_kb", _clear_keyboard_boom)

    await http_other_usecase.process_http_other_callback(
        {
            "data": "http_other:close:tok",
            "id": "cb",
            "message": {"chat": {"id": 10}, "message_id": 20},
            "from": {"id": 30},
        }
    )

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("http_other.usecase.process_http_other_callback.close.clear_keyboard", "clear_keyboard_failed"),
        expected_site="http_other.usecase.process_http_other_callback.close.clear_keyboard",
        expected_reason="clear_keyboard_failed",
    )


@pytest.mark.asyncio
async def test_share_retry_delegate_warn_uses_share_resolve_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(http_other_usecase, "biz", recorder)
    monkeypatch.setattr(http_other_usecase, "_http_other_cb_prefix", lambda: "http_other:")
    monkeypatch.setattr(http_other_usecase, "tg_answer_callback", _noop_async)

    async def _require_callback(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "urls": [],
            "groups": [],
            "sel": set(),
            "share_urls": ["https://115.com/s/demo"],
            "hint_text": "demo",
            "season": None,
            "tmdb_id": None,
        }

    monkeypatch.setattr(
        http_other_usecase,
        "SESSION_MANAGER",
        SimpleNamespace(require_callback=_require_callback, pop=lambda *_args, **_kwargs: None),
    )

    tasks: list[Any] = []
    monkeypatch.setattr(http_other_usecase, "create_task_logged", lambda coro, **_kwargs: tasks.append(coro))

    async def _share_without_tmdb_boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("share delegate failed")

    monkeypatch.setattr(http_other_usecase, "handle_share_without_tmdb", _share_without_tmdb_boom)

    await http_other_usecase.process_http_other_callback(
        {
            "data": "http_other:share:tok",
            "id": "cb",
            "message": {"chat": {"id": 10}, "message_id": 20},
            "from": {"id": 30},
        }
    )
    await tasks[0]

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tg_bot.features.share.resolve_no_tmdb.handle_share_without_tmdb", "share_resolve_delegate_failed"),
        expected_site="tg_bot.features.share.resolve_no_tmdb.handle_share_without_tmdb",
        expected_reason="share_resolve_delegate_failed",
    )


@pytest.mark.asyncio
async def test_share_retry_continues_after_one_share_delegate_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(http_other_usecase, "biz", recorder)
    monkeypatch.setattr(http_other_usecase, "_http_other_cb_prefix", lambda: "http_other:")
    monkeypatch.setattr(http_other_usecase, "tg_answer_callback", _noop_async)

    async def _require_callback(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {
            "urls": [],
            "groups": [],
            "sel": [],
            "share_urls": ["https://115.com/s/bad", "https://115.com/s/good"],
            "hint_text": "demo",
            "season": None,
            "tmdb_id": None,
        }

    monkeypatch.setattr(
        http_other_usecase,
        "SESSION_MANAGER",
        SimpleNamespace(require_callback=_require_callback, pop=lambda *_args, **_kwargs: None),
    )

    tasks: list[Any] = []
    monkeypatch.setattr(http_other_usecase, "create_task_logged", lambda coro, **_kwargs: tasks.append(coro))
    seen: list[str] = []

    async def _share_without_tmdb(*_args: Any, share_url: str, **_kwargs: Any) -> None:
        seen.append(share_url)
        if share_url.endswith("/bad"):
            raise RuntimeError("share delegate failed")

    monkeypatch.setattr(http_other_usecase, "handle_share_without_tmdb", _share_without_tmdb)

    await http_other_usecase.process_http_other_callback(
        {
            "data": "http_other:share:tok",
            "id": "cb",
            "message": {"chat": {"id": 10}, "message_id": 20},
            "from": {"id": 30},
        }
    )
    await tasks[0]

    assert seen == ["https://115.com/s/bad", "https://115.com/s/good"]
    assert len(recorder.events) == 1


@pytest.mark.asyncio
async def test_offline_job_delegate_warn_uses_cloud115_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(http_other_usecase, "biz", recorder)
    monkeypatch.setattr(http_other_usecase, "tg_edit_message_clear_kb", _noop_async)
    # 失败回执的编辑结果说不准（None）时会改发：这里只验证委托告警，改发用假函数接住，不碰真实 Telegram 接口
    monkeypatch.setattr(http_other_usecase, "tg_send_message_ret", _noop_async)

    job = {
        "chat_id": 10,
        "user_id": 30,
        "payload": {
            "message_id": 20,
            "urls": ["https://example.com/file"],
            "wp_path_id_override": None,
            "ask_each": False,
        },
    }
    monkeypatch.setattr(
        http_other_usecase,
        "jobs_tbl",
        SimpleNamespace(
            get_job=lambda _job_id: job,
            update_job=lambda *_args, **_kwargs: None,
        ),
    )

    async def _offline_delegate_boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("cloud115 delegate failed")

    monkeypatch.setattr(http_other_usecase, "handle_cloud115_offline", _offline_delegate_boom)

    await http_other_usecase._run_h_offline_job("job-1")

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=_owner_key("tg_bot.features.cloud115.offline_submit.handle_cloud115_offline", "cloud115_offline_delegate_failed"),
        expected_site="tg_bot.features.cloud115.offline_submit.handle_cloud115_offline",
        expected_reason="cloud115_offline_delegate_failed",
    )
