from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from web_access.sessions import SessionManager


def test_session_manager_can_export_state_bundle_for_browser_dict_client() -> None:
    manager = SessionManager()

    class FakeContext:
        def cookies(self):
            return [{"name": "cf_clearance", "value": "abc"}]

        def storage_state(self):
            return {"origins": []}

    class FakePage:
        def evaluate(self, script):
            assert "navigator.userAgent" in script
            return "UA/1.0"

    def factory():
        return {"context": FakeContext(), "page": FakePage()}, None

    manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={"locale": "en-US", "timezone": "UTC"},
    )
    bundle = manager.export_state_bundle("main", backend_name="cloakbrowser")

    assert bundle is not None
    assert bundle["cookies"][0]["name"] == "cf_clearance"
    assert bundle["user_agent"] == "UA/1.0"
    assert bundle["locale"] == "en-US"
    assert bundle["storage_state"] == {"origins": []}


def test_session_manager_rotates_session_when_identity_fingerprint_changes() -> None:
    manager = SessionManager()
    created: list[str] = []
    closed: list[str] = []

    def factory(label: str):
        def _build():
            created.append(label)

            def _close():
                closed.append(label)
                return None

            return {"label": label}, _close

        return _build

    first = manager.get(
        "main",
        "stealth",
        factory("first"),
        backend_name="cloakbrowser",
        state={
            "profile_fingerprint": "fp-a",
            "profile_dir": "/tmp/profile-a",
            "locale": "zh-CN",
            "timezone": "Asia/Shanghai",
            "proxy": "http://proxy-a",
            "user_agent": "UA-A",
            "viewport": "1366x768",
            "stealth_backend": "cloakbrowser",
        },
    )
    second = manager.get(
        "main",
        "stealth",
        factory("second"),
        backend_name="cloakbrowser",
        state={
            "profile_fingerprint": "fp-b",
            "profile_dir": "/tmp/profile-b",
            "locale": "zh-CN",
            "timezone": "Asia/Shanghai",
            "proxy": "http://proxy-a",
            "user_agent": "UA-A",
            "viewport": "1366x768",
            "stealth_backend": "cloakbrowser",
        },
    )

    assert first is not second
    assert created == ["first", "second"]
    assert closed == ["first"]
    assert second.last_transition == "rotated"
    assert second.rotation_reason == "profile_fingerprint"
    assert second.reused is False


def test_session_manager_hot_refreshes_timeout_without_rotating_session() -> None:
    manager = SessionManager()
    refreshed: list[str] = []

    class _RefreshableClient:
        def refresh_runtime_config(self, *, timeout_s: int):
            refreshed.append(str(timeout_s))
            return None

    def factory():
        return _RefreshableClient(), None

    first = manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={
            "profile_fingerprint": "fp-a",
            "profile_dir": "/tmp/profile-a",
            "locale": "zh-CN",
            "timezone": "Asia/Shanghai",
            "proxy": "http://proxy-a",
            "user_agent": "UA-A",
            "viewport": "1366x768",
            "timeout_s": 20,
        },
    )
    second = manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={
            "profile_fingerprint": "fp-a",
            "profile_dir": "/tmp/profile-a",
            "locale": "zh-CN",
            "timezone": "Asia/Shanghai",
            "proxy": "http://proxy-a",
            "user_agent": "UA-A",
            "viewport": "1366x768",
            "timeout_s": 45,
        },
    )

    assert second is first
    assert refreshed == ["45"]
    assert second.last_transition == "refreshed"
    assert second.reused is True
    assert second.state["timeout_s"] == 45


def test_session_manager_marks_expired_context_as_rotated() -> None:
    manager = SessionManager()

    first = manager.get("main", "stealth", backend_name="cloakbrowser", state={"profile_fingerprint": "fp-a"})
    first.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    second = manager.get("main", "stealth", backend_name="cloakbrowser", state={"profile_fingerprint": "fp-a"})

    assert second is not first
    assert second.last_transition == "rotated"
    assert second.rotation_reason == "expired"


@pytest.mark.asyncio
async def test_session_manager_close_all_ignores_benign_driver_disconnect_close_error() -> None:
    manager = SessionManager()

    async def _close() -> None:
        raise RuntimeError("BrowserContext.close: Connection closed while reading from the driver")

    def factory():
        return {"label": "main"}, _close

    manager.get("main", "stealth", factory, backend_name="cloakbrowser")

    await manager.close_all()

    assert manager.list_sessions() == []


@pytest.mark.asyncio
async def test_session_manager_wait_for_release_ignores_benign_driver_disconnect_close_error() -> None:
    manager = SessionManager()

    async def _close() -> None:
        await asyncio.sleep(0)
        raise RuntimeError("BrowserContext.close: Connection closed while reading from the driver")

    def factory():
        return {"label": "main"}, _close

    manager.get("main", "stealth", factory, backend_name="cloakbrowser")

    manager.destroy("main", backend_name="cloakbrowser", mode="stealth")
    await manager.wait_for_release("main", "stealth", backend_name="cloakbrowser")

    assert manager.list_sessions() == []
