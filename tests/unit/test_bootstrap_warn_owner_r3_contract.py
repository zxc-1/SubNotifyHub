from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import bootstrap.bootstrap_wiring as bootstrap_wiring

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP_WIRING_PATH = ROOT / "bootstrap/bootstrap_wiring.py"


class _WarnRecorder:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg, *args, key=None, **kwargs) -> None:
        self.events.append(
            {
                "msg": msg,
                "args": args,
                "key": key,
                "kwargs": kwargs,
            }
        )

    def detail(self, *_args, **_kwargs) -> None:
        return None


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
    assert isinstance(degraded, dict)
    assert degraded["source"] == expected_site
    assert degraded["reason"] == expected_reason
    assert degraded["recovered_by"] == "bootstrap.bootstrap_wiring.warn_once"
    assert degraded["impact_scope"] == "bootstrap_wiring"
    assert degraded.get("detail", "") == ""
    json.dumps(event["kwargs"], ensure_ascii=False)


def test_bootstrap_warn_sources_route_warn_once_through_owner_helper() -> None:
    source = BOOTSTRAP_WIRING_PATH.read_text(encoding="utf-8")

    assert "def _warn_bootstrap(" in source
    assert "def _ignored_warning(" not in source
    assert source.count("logger.warn_once(") == 1


def test_admin_credentials_rollback_warn_uses_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(bootstrap_wiring, "logger", recorder)
    monkeypatch.setattr(Path, "unlink", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("unlink failed")))

    bootstrap_wiring._remove_admin_credentials_file_best_effort(SimpleNamespace(ADMIN_PASSWORD_FILE="/tmp/admin.json"))

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="bootstrap:admin_credentials_rollback_failed",
        expected_site="bootstrap._remove_admin_credentials_file_best_effort.unlink_credentials",
        expected_reason="admin_credentials_rollback_failed",
    )
    assert recorder.events[0]["kwargs"]["exc_info"] is True


def test_deduper_state_bind_warn_uses_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(bootstrap_wiring, "logger", recorder)

    class _State:
        def __setattr__(self, name: str, value: Any) -> None:
            if name == "deduper":
                raise AttributeError("state bind failed")
            object.__setattr__(self, name, value)

    bootstrap_wiring.init_deduper(
        app=SimpleNamespace(state=_State()),
        settings=SimpleNamespace(DEDUP_TTL_SECONDS=60, DEDUP_MAX_SIZE=10, DEDUP_PERSISTENT=False),
    )

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="bootstrap:deduper_state_bind_failed",
        expected_site="bootstrap.init_deduper.bind_state",
        expected_reason="deduper_state_bind_failed",
    )


def test_on_sent_best_effort_warns_use_post_send_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(bootstrap_wiring, "logger", recorder)

    class _History:
        def append(self, _content: Any) -> None:
            raise RuntimeError("history failed")

    def _push_notify() -> None:
        raise RuntimeError("counter failed")

    on_sent = bootstrap_wiring.build_on_sent(
        app=SimpleNamespace(),
        recent_store=SimpleNamespace(push=lambda *_args, **_kwargs: None),
        history=_History(),  # type: ignore[arg-type]
        push_notify=_push_notify,
    )

    asyncio.run(on_sent(SimpleNamespace(media_type="trailer", event="test", item_id="", series_id="", item_path="")))

    assert len(recorder.events) == 2
    _assert_warn_event(
        recorder.events[0],
        expected_key="bootstrap:on_sent_history_append_failed",
        expected_site="bootstrap.build_on_sent.append_history",
        expected_reason="on_sent_history_append_failed",
    )
    _assert_warn_event(
        recorder.events[1],
        expected_key="bootstrap:on_sent_push_notify_failed",
        expected_site="bootstrap.build_on_sent.push_notify",
        expected_reason="on_sent_push_notify_failed",
    )


def test_handler_plugin_registry_warn_uses_owner_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _WarnRecorder()
    monkeypatch.setattr(bootstrap_wiring, "logger", recorder)

    import notifier.service.dispatch as dispatch_module

    monkeypatch.setattr(
        dispatch_module,
        "register_plugin_parsers_and_handlers",
        lambda _app: (_ for _ in ()).throw(RuntimeError("registry failed")),
    )

    bootstrap_wiring.build_handler(app=SimpleNamespace(), push_attempt=lambda: None)

    assert len(recorder.events) == 1
    _assert_warn_event(
        recorder.events[0],
        expected_key="bootstrap:handler_plugin_registry_failed",
        expected_site="bootstrap.build_handler.register_plugin_parsers_and_handlers",
        expected_reason="handler_plugin_registry_failed",
    )
