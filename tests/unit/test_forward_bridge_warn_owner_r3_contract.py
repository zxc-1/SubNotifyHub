from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

import forward_bridge.state as state_module
from forward_bridge.state import ForwardState

STATE_SOURCE_PATH = Path(state_module.__file__).resolve()


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def _record(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append(
            {
                "msg": msg,
                "args": args,
                "key": key,
                "kwargs": kwargs,
            }
        )

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self._record(msg, *args, key=key, **kwargs)

    def warn(self, msg, *args, key=None, **kwargs) -> None:
        self._record(msg, *args, key=key, **kwargs)


class _BrokenTask:
    def done(self) -> bool:
        return False

    def cancel(self) -> None:
        raise RuntimeError("boom")


def _assert_warn_event(
    event: dict[str, Any],
    *,
    expected_key: str,
    expected_site: str,
    expected_reason: str,
) -> None:
    assert event["key"] == expected_key
    assert event["kwargs"]["site"] == expected_site
    assert event["kwargs"]["reason"] == expected_reason
    degraded = event["kwargs"]["degraded"]
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_reason
    assert degraded["recovered_by"] == "forward_bridge.state.warn_once"
    assert degraded["impact_scope"] == "forward_bridge_state"
    json.dumps({"kv": {"degraded": degraded}}, ensure_ascii=False)


@pytest.mark.parametrize(
    ("method_name", "getter_name", "expected_default", "expected_key", "expected_site", "expected_reason"),
    [
        (
            "_ttl",
            "get_forward_pending_ttl_sec",
            10.0,
            "forward_state:pending_ttl_parse_failed",
            "forward_state._ttl",
            "pending_ttl_parse_failed",
        ),
        (
            "_hb",
            "get_forward_pending_heartbeat_sec",
            2.0,
            "forward_state:pending_heartbeat_parse_failed",
            "forward_state._hb",
            "pending_heartbeat_parse_failed",
        ),
        (
            "_max_age",
            "get_forward_pending_max_age_sec",
            120.0,
            "forward_state:pending_max_age_parse_failed",
            "forward_state._max_age",
            "pending_max_age_parse_failed",
        ),
    ],
)
def test_runtime_config_parse_warns_use_forward_state_owner_fields(
    monkeypatch: pytest.MonkeyPatch,
    method_name: str,
    getter_name: str,
    expected_default: float,
    expected_key: str,
    expected_site: str,
    expected_reason: str,
) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)
    monkeypatch.setattr(state_module, getter_name, lambda: (_ for _ in ()).throw(ValueError("bad config")))

    forward_state = ForwardState()

    assert getattr(forward_state, method_name)() == expected_default
    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key=expected_key,
        expected_site=expected_site,
        expected_reason=expected_reason,
    )


def test_shutdown_warn_uses_payload_build_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)

    forward_state = ForwardState()

    def _boom() -> tuple[dict[str, object], int]:
        raise ValueError("bad payload")

    async def _persist(_payload: dict[str, object], _ttl_sec: int, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(forward_state, "_build_persist_payload_locked", _boom)
    monkeypatch.setattr(forward_state, "_persist_pending_best_effort", _persist)

    asyncio.run(forward_state.shutdown())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="forward_state:shutdown_persist_payload_build_failed",
        expected_site="forward_state.shutdown.build_persist_payload",
        expected_reason="shutdown_persist_payload_build_failed",
    )


def test_shutdown_warn_uses_tick_cancel_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)

    forward_state = ForwardState()
    forward_state._tick_task = _BrokenTask()  # type: ignore[assignment]

    async def _persist(_payload: dict[str, object], _ttl_sec: int, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(forward_state, "_persist_pending_best_effort", _persist)

    asyncio.run(forward_state.shutdown())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="forward_state:shutdown_tick_cancel_failed",
        expected_site="forward_state.shutdown.cancel_tick_task",
        expected_reason="shutdown_tick_cancel_failed",
    )


def test_shutdown_warn_uses_background_task_cancel_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)

    forward_state = ForwardState()
    forward_state._tasks = {forward_state.key(101, None): _BrokenTask()}  # type: ignore[assignment]

    async def _persist(_payload: dict[str, object], _ttl_sec: int, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(forward_state, "_persist_pending_best_effort", _persist)

    asyncio.run(forward_state.shutdown())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="forward_state:shutdown_background_task_cancel_failed",
        expected_site="forward_state.shutdown.cancel_background_task",
        expected_reason="shutdown_background_task_cancel_failed",
    )


def test_shutdown_warn_uses_persist_cleanup_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)

    forward_state = ForwardState()

    class _BrokenStore:
        async def set_json(self, *_args, **_kwargs) -> None:
            raise OSError("disk full")

    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: _BrokenStore())

    asyncio.run(forward_state.shutdown())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="forward_state:shutdown_persist_cleanup_failed",
        expected_site="forward_state.shutdown.persist_cleared_state",
        expected_reason="shutdown_persist_cleanup_failed",
    )


def test_persist_warn_uses_forward_state_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)

    class _BrokenStore:
        async def set_json(self, *_args, **_kwargs) -> None:
            raise OSError("persist failed")

    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: _BrokenStore())

    asyncio.run(ForwardState()._persist_pending_best_effort({"items": []}, 60))

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="forward_state:persist_failed",
        expected_site="forward_state._persist_pending_best_effort",
        expected_reason="persist_failed",
    )


def test_restore_warn_uses_forward_state_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)

    class _BrokenStore:
        async def get_json(self, *_args, **_kwargs) -> Any:
            raise RuntimeError("restore failed")

    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: _BrokenStore())

    asyncio.run(ForwardState()._load_pending_best_effort_async())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="forward_state:restore_failed",
        expected_site="forward_state._load_pending_best_effort_async",
        expected_reason="restore_failed",
    )


def test_restore_item_warn_uses_forward_state_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(state_module, "biz", recorder)

    class _BrokenStore:
        async def get_json(self, *_args, **_kwargs) -> dict[str, Any]:
            return {
                "items": [
                    {
                        "tmdb_id": "oops",
                        "season": None,
                        "kind": "sub",
                        "start_ts": 1.0,
                        "exp_ts": 9999999999.0,
                    }
                ]
            }

    monkeypatch.setattr(state_module, "get_kv_store_async", lambda: _BrokenStore())

    asyncio.run(ForwardState()._load_pending_best_effort_async())

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="forward_state:restore_item_failed",
        expected_site="forward_state._load_pending_best_effort_async.restore_item",
        expected_reason="restore_item_failed",
    )


def test_forward_state_warn_owner_contract_has_no_generic_warn_once_sites() -> None:
    source = STATE_SOURCE_PATH.read_text(encoding="utf-8")

    assert source.count("biz.warn_once(") == 1
    assert 'key="ignored:' not in source
