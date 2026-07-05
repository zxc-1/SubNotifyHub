from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import tg_bot.app.dispatch_message as dispatch_message
import tg_bot.app.message_pending_rule_flow as pending_rule_flow

ROOT = Path(__file__).resolve().parents[2]
DISPATCH_MESSAGE_PATH = ROOT / "tg_bot/app/dispatch_message.py"


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn_once", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def warn(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append({"level": "warn", "msg": msg, "args": args, "key": key, "kwargs": kwargs})

    def step(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def ok(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("tg_bot.app.dispatch_message.")
    return f"{owner}:{reason}"


def _owner_key(site: str, reason: str) -> str:
    return f"tg_bot.app.dispatch_message:{_owner_reason(site, reason)}"


def _assert_warn_event(event: dict[str, Any], *, expected_site: str, expected_reason: str, policy: str) -> None:
    expected_owner_reason = _owner_reason(expected_site, expected_reason)
    assert event["key"] == _owner_key(expected_site, expected_reason)
    assert event["kwargs"]["site"] == expected_site
    assert event["kwargs"]["reason"] == expected_owner_reason
    assert event["kwargs"]["exception_policy"] == policy
    degraded = event["kwargs"]["degraded"]
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_owner_reason
    assert degraded["recovered_by"] == "tg_bot.app.dispatch_message.warn_once"
    assert degraded["impact_scope"] == "tg_message_entry"
    json.dumps(event["kwargs"], ensure_ascii=False)


async def _noop_async(*_args: Any, **_kwargs: Any) -> None:
    return None


def _broad_exception_owners() -> set[str]:
    tree = ast.parse(DISPATCH_MESSAGE_PATH.read_text(encoding="utf-8"))
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    owners: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if not (isinstance(node.type, ast.Name) and node.type.id == "Exception"):
            continue
        current: ast.AST = node
        while current in parents:
            current = parents[current]
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
                owners.add(current.name)
                break
    return owners


def test_dispatch_message_exception_policy_declares_allowed_broad_boundaries() -> None:
    source = DISPATCH_MESSAGE_PATH.read_text(encoding="utf-8")

    assert "def _warn_dispatch_message(" in source
    assert "build_degraded_context(" in source
    assert "EXCEPTION_POLICY" in source
    assert "用户拒绝=fail-fast-control-flow" in source
    assert "helper live import=degrade-with-log" in source
    assert "UI 回刷=best-effort" in source
    assert "payload dispatch=fail-fast" in source
    assert _broad_exception_owners() <= {
        "_download_tg_file_bytes",
        "_decode_text_bytes",
        "_parsed_to_legacy_dict",
        "_load_pending_rule_modules_or_none",
        "_render_pending_rule_panel_best_effort",
        "_handle_pending_rule_input",
        "_handle_crawler_plan_draft_input",
        "dispatch_message_payload",
        "process_message_update",
    }


def test_dispatch_message_warn_helper_enables_exc_info_when_exc_is_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dispatch_message, "biz", recorder)

    dispatch_message._warn_dispatch_message(
        "⚠️ dispatch helper failed。建议：检查 traceback。",
        site="tg_bot.app.dispatch_message.process_message_update.emit_message_audit_logs",
        reason="message_audit_failed",
        exception_policy="best-effort",
        exc=RuntimeError("audit failed"),
    )

    assert recorder.events[0]["kwargs"]["exc_info"] is True


@pytest.mark.asyncio
async def test_download_tg_file_failure_redacts_bot_token_in_logged_url(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    token = "123456:SECRET_TOKEN_VALUE"
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(dispatch_message, "get_url", lambda _category: "https://api.telegram.test")

    async def fake_tg_call_json(_method: str, *, json_payload: dict[str, Any]) -> dict[str, Any]:
        assert json_payload == {"file_id": "file-id"}
        return {"ok": True, "result": {"file_path": "documents/file.txt"}}

    class _FailingClient:
        async def get(self, url: str) -> Any:
            assert token in url
            raise RuntimeError("download failed")

    async def fake_get_http_client() -> _FailingClient:
        return _FailingClient()

    monkeypatch.setattr("ports.tg_bot_api.tg_call_json", fake_tg_call_json)
    monkeypatch.setattr("core.http.get_http_client", fake_get_http_client)

    result = await dispatch_message._download_tg_file_bytes(
        file_id="file-id",
        settings=SimpleNamespace(TG_BOT_TOKEN=token),
    )

    assert result is None
    assert recorder.events
    logged_values = json.dumps(recorder.events[-1]["kwargs"], ensure_ascii=False)
    assert token not in logged_values
    assert "SECRET_TOKEN_VALUE" not in logged_values


def test_parsed_to_legacy_dict_fallback_warns_when_to_legacy_dict_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dispatch_message, "biz", recorder)

    class _Parsed:
        kind = "text"
        text = "hello"

        def to_legacy_dict(self) -> dict[str, Any]:
            raise RuntimeError("legacy conversion failed")

    result = dispatch_message._parsed_to_legacy_dict(_Parsed())

    assert result == {"kind": "text", "text": "hello"}
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.app.dispatch_message._parsed_to_legacy_dict.to_legacy_dict",
        expected_reason="parsed_to_legacy_failed",
        policy="degrade-with-log",
    )


@pytest.mark.asyncio
async def test_user_rejection_is_control_flow_without_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    sent: list[str] = []

    async def _send_message(_chat_id: int, text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(dispatch_message, "tg_send_message", _send_message)

    allowed = await dispatch_message.authorize_message_user(
        chat_id=10,
        user_id=88,
        chat_type="private",
        settings=SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77"),
    )

    assert allowed is False
    assert sent and "未授权" in sent[0]
    assert recorder.events == []


@pytest.mark.asyncio
async def test_ui_refresh_failure_warns_as_best_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dispatch_message, "biz", recorder)

    class _HotlistUiPages:
        async def render_rules_panel_in_message(self, **_kwargs: Any) -> None:
            raise RuntimeError("render failed")

    await pending_rule_flow.render_pending_rule_panel_best_effort(
        hotlist_ui_pages=_HotlistUiPages(),
        context={
            "chat_id": 10,
            "user_id": 20,
            "chat_type": "private",
            "list_key": "weekly",
            "list_url": "https://example.com/list",
            "message_id": 30,
            "token": "tok",
        },
        page="main",
        warn=dispatch_message._warn_dispatch_message,
    )

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.app.dispatch_message._render_pending_rule_panel_best_effort.render_rules_panel",
        expected_reason="pending_rule_panel_refresh_failed",
        policy="best-effort",
    )


@pytest.mark.asyncio
async def test_pending_rule_live_import_failure_degrades_with_log(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    sent: list[str] = []
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(dispatch_message, "_load_pending_rule_input", lambda **_kwargs: {"list_key": "weekly", "field": "kw_white"})
    monkeypatch.setattr(dispatch_message, "_pending_rule_modules", lambda: (_ for _ in ()).throw(ImportError("rules unavailable")))
    monkeypatch.setattr(dispatch_message, "_delete_pending_rule_input_best_effort", lambda **_kwargs: None)

    async def _send_message(_chat_id: int, text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(dispatch_message, "tg_send_message", _send_message)

    handled = await dispatch_message._handle_pending_rule_input(
        text="demo",
        chat_id=10,
        user_id=20,
        chat_type="private",
    )

    assert handled is True
    assert sent == ["⚠️ 处理失败：请重试（或用 /hotlist_rule 命令设置）"]
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.app.dispatch_message._load_pending_rule_modules_or_none.import_helpers",
        expected_reason="pending_rule_helper_import_failed",
        policy="degrade-with-log",
    )


@pytest.mark.asyncio
async def test_pending_rule_helper_module_initialization_failure_degrades_with_log(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    sent: list[str] = []
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(dispatch_message, "_load_pending_rule_input", lambda **_kwargs: {"list_key": "weekly", "field": "kw_white"})
    monkeypatch.setattr(dispatch_message, "_pending_rule_modules", lambda: (_ for _ in ()).throw(RuntimeError("rules init failed")))
    monkeypatch.setattr(dispatch_message, "_delete_pending_rule_input_best_effort", lambda **_kwargs: None)

    async def _send_message(_chat_id: int, text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(dispatch_message, "tg_send_message", _send_message)

    handled = await dispatch_message._handle_pending_rule_input(
        text="demo",
        chat_id=10,
        user_id=20,
        chat_type="private",
    )

    assert handled is True
    assert sent == ["⚠️ 处理失败：请重试（或用 /hotlist_rule 命令设置）"]
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.app.dispatch_message._load_pending_rule_modules_or_none.import_helpers",
        expected_reason="pending_rule_helper_import_failed",
        policy="degrade-with-log",
    )


@pytest.mark.asyncio
async def test_pending_rule_business_apply_failure_is_fail_fast_without_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(
        dispatch_message,
        "_load_pending_rule_input",
        lambda **_kwargs: {
            "owner_chat_id": 99,
            "list_key": "weekly",
            "field": "kw_white",
            "chat_type": "private",
        },
    )
    monkeypatch.setattr(dispatch_message, "_delete_pending_rule_input_best_effort", lambda **_kwargs: None)
    monkeypatch.setattr(
        dispatch_message,
        "_pending_rule_modules",
        lambda: (
            lambda text: [text],
            lambda filters: dict(filters.get("auto_rules") or {}),
            lambda **_kwargs: {"filters": {"auto_rules": {}}},
            lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("patch failed")),
            lambda list_key: f"https://example.com/{list_key}",
        ),
    )

    with pytest.raises(RuntimeError, match="patch failed"):
        await dispatch_message._handle_pending_rule_input(
            text="demo",
            chat_id=10,
            user_id=20,
            chat_type="private",
        )

    assert recorder.events == []


@pytest.mark.asyncio
async def test_message_audit_failure_is_best_effort_and_dispatch_continues(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    dispatched: list[str] = []
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(dispatch_message, "metrics", SimpleNamespace(inc=lambda *_args, **_kwargs: None))
    monkeypatch.setattr(dispatch_message, "enrich_message_text", lambda **kwargs: kwargs["text"])
    monkeypatch.setattr(dispatch_message, "emit_message_audit_logs", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("audit failed")))
    monkeypatch.setattr(dispatch_message, "authorize_message_user", lambda **_kwargs: _async_return(True))
    monkeypatch.setattr(dispatch_message, "_handle_document_message", lambda **_kwargs: _async_return(False))
    monkeypatch.setattr(dispatch_message, "_handle_pending_rule_input", lambda **_kwargs: _async_return(False))

    async def _dispatch_payload(*, text: str, **_kwargs: Any) -> None:
        dispatched.append(text)

    monkeypatch.setattr(dispatch_message, "dispatch_message_payload", _dispatch_payload)

    await dispatch_message.process_message_update(
        update={"message": {"chat": {"id": 10, "type": "private"}, "from": {"id": 20}, "text": "hello"}},
        ctx=SimpleNamespace(update_id="u-1", settings=SimpleNamespace()),
    )

    assert dispatched == ["hello"]
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_site="tg_bot.app.dispatch_message.process_message_update.emit_message_audit_logs",
        expected_reason="message_audit_failed",
        policy="best-effort",
    )


@pytest.mark.asyncio
async def test_payload_parser_failure_is_fail_fast_without_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(
        dispatch_message,
        "parse_incoming_message",
        lambda _text: (_ for _ in ()).throw(ValueError("parser failed")),
    )

    with pytest.raises(ValueError):
        await dispatch_message.dispatch_message_payload(
            msg={"message_id": 1},
            text="bad payload",
            chat_id=10,
            user_id=20,
            chat_type="private",
            update_id="u-2",
        )

    assert recorder.events == []


@pytest.mark.asyncio
async def test_payload_command_handler_failure_is_fail_fast_without_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(
        dispatch_message,
        "parse_incoming_message",
        lambda _text: {"kind": "cmd", "cmd": "run", "args": [], "arg_text": ""},
    )

    async def _handle_command_boom(**_kwargs: Any) -> None:
        raise RuntimeError("command failed")

    monkeypatch.setattr(dispatch_message, "handle_command", _handle_command_boom)

    with pytest.raises(RuntimeError, match="command failed"):
        await dispatch_message.dispatch_message_payload(
            msg={"message_id": 1},
            text="/run",
            chat_id=10,
            user_id=20,
            chat_type="private",
            update_id="u-3",
        )

    assert recorder.events == []


@pytest.mark.asyncio
async def test_payload_text_handler_failure_is_fail_fast_without_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(dispatch_message, "biz", recorder)
    monkeypatch.setattr(dispatch_message, "parse_incoming_message", lambda _text: {"kind": "text", "text": "hello"})

    async def _handle_text_boom(**_kwargs: Any) -> None:
        raise RuntimeError("text failed")

    monkeypatch.setattr(dispatch_message, "handle_text", _handle_text_boom)

    with pytest.raises(RuntimeError, match="text failed"):
        await dispatch_message.dispatch_message_payload(
            msg={"message_id": 1},
            text="hello",
            chat_id=10,
            user_id=20,
            chat_type="private",
            update_id="u-4",
        )

    assert recorder.events == []


async def _async_return(value: Any) -> Any:
    return value
