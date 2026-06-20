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
    assert bundle["cookies"] == []
    assert bundle["user_agent"] is None
    assert bundle["storage_state"] is None
    assert bundle["site_state"] is None
    assert bundle["page_referer"] is None
    assert bundle["diagnostics"] == {
        "last_final_url": None,
        "last_status": None,
        "challenge_kind": None,
        "last_attempt_mode": None,
    }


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


def test_session_manager_rotates_when_browser_launch_config_changes() -> None:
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

    base_state = {
        "profile_fingerprint": "fp-a",
        "profile_dir": "/tmp/profile-a",
        "locale": "zh-CN",
        "timezone": "Asia/Shanghai",
        "proxy": "http://proxy-a",
        "user_agent": "UA-A",
        "viewport": "1366x768",
        "stealth_backend": "cloakbrowser",
        "browser_type": "chromium",
    }
    first = manager.get(
        "main",
        "stealth",
        factory("first"),
        backend_name="cloakbrowser",
        state={**base_state, "stealth_profile": {"browser_channel": "stable", "headless": True}},
    )
    second = manager.get(
        "main",
        "stealth",
        factory("second"),
        backend_name="cloakbrowser",
        state={**base_state, "stealth_profile": {"browser_channel": "beta", "headless": False}},
    )

    assert second is not first
    assert created == ["first", "second"]
    assert closed == ["first"]
    assert second.last_transition == "rotated"
    assert second.rotation_reason == "stealth_profile"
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


def test_session_manager_exports_http_cookie_jar_in_state_bundle() -> None:
    manager = SessionManager()
    ctx = manager.get(
        "main",
        "http",
        state={
            "cookie_jar": {"cf_clearance": "token", "sid": "cookie-2"},
            "site_state": {"safeid": "abc123"},
            "page_referer": "https://sehuatang.org/thread-1001-1-1.html",
            "last_final_url": "https://sehuatang.org/thread-1001-1-1.html",
            "last_status": 200,
            "last_attempt_mode": "http",
        },
    )
    ctx.mark_success()

    bundle = manager.export_state_bundle("main")

    assert bundle is not None
    assert bundle["cookies"] == [
        {"name": "cf_clearance", "value": "token"},
        {"name": "sid", "value": "cookie-2"},
    ]
    assert bundle["site_state"] == {"safeid": "abc123"}
    assert bundle["page_referer"] == "https://sehuatang.org/thread-1001-1-1.html"
    assert bundle["diagnostics"] == {
        "last_final_url": "https://sehuatang.org/thread-1001-1-1.html",
        "last_status": 200,
        "challenge_kind": None,
        "last_attempt_mode": "http",
    }


def test_session_manager_record_page_success_resolves_async_browser_state() -> None:
    manager = SessionManager()

    class FakeContext:
        async def cookies(self):
            return [{"name": "async_cookie", "value": "ok"}]

        async def storage_state(self):
            return {"origins": ["async"]}

    class FakePage:
        async def evaluate(self, script):
            assert "navigator.userAgent" in script
            return "UA/async"

    def factory():
        return {"context": FakeContext(), "page": FakePage()}, None

    ctx = manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={
            "site_state": {"safeid": "async-safe"},
            "last_final_url": "https://example.test/success",
            "last_status": 200,
            "last_attempt_mode": "stealth",
        },
    )
    ctx.mark_success()

    manager.record_page_success(ctx)
    bundle = manager.export_state_bundle("main", backend_name="cloakbrowser")

    assert bundle is not None
    assert bundle["cookies"] == [{"name": "async_cookie", "value": "ok"}]
    assert bundle["user_agent"] == "UA/async"
    assert bundle["storage_state"] == {"origins": ["async"]}
    assert bundle["site_state"] == {"safeid": "async-safe"}


def test_session_manager_exports_state_bundle_with_stable_top_level_keys() -> None:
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

    ctx = manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={
            "page_referer": "https://sehuatang.org/thread-1001-1-1.html",
            "last_final_url": "https://sehuatang.org/thread-1001-1-1.html",
            "last_status": 200,
            "last_attempt_mode": "stealth",
        },
    )
    ctx.mark_success()

    bundle = manager.export_state_bundle("main", backend_name="cloakbrowser")

    assert bundle is not None
    assert set(bundle.keys()) == {"cookies", "user_agent", "storage_state", "site_state", "page_referer", "diagnostics"}
    assert bundle["diagnostics"] == {
        "last_final_url": "https://sehuatang.org/thread-1001-1-1.html",
        "last_status": 200,
        "challenge_kind": None,
        "last_attempt_mode": "stealth",
    }


def test_session_manager_exports_only_last_successful_page_attempt_as_canonical_bundle() -> None:
    manager = SessionManager()

    class FakeContext:
        def cookies(self):
            return [{"name": "stealth_cookie", "value": "stealth"}]

        def storage_state(self):
            return {"origins": ["stealth"]}

    class FakePage:
        def evaluate(self, script):
            assert "navigator.userAgent" in script
            return "UA/stealth"

    def factory():
        return {"context": FakeContext(), "page": FakePage()}, None

    stealth_ctx = manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={
            "page_referer": "https://sehuatang.org/thread-stealth-older.html",
            "last_final_url": "https://sehuatang.org/thread-stealth-older.html",
            "last_status": 200,
            "last_attempt_mode": "stealth",
        },
    )
    stealth_ctx.last_success_at = datetime.now(timezone.utc) - timedelta(minutes=1)

    http_ctx = manager.get(
        "main",
        "http",
        state={
            "cookie_jar": {"http_cookie": "http"},
            "page_referer": "https://sehuatang.org/thread-http-newer.html",
            "last_final_url": "https://sehuatang.org/thread-http-newer.html",
            "last_status": 200,
            "last_attempt_mode": "http",
        },
    )
    http_ctx.last_success_at = datetime.now(timezone.utc)

    bundle = manager.export_state_bundle("main", backend_name="cloakbrowser")

    assert bundle is not None
    assert bundle["cookies"] == [{"name": "http_cookie", "value": "http"}]
    assert bundle["page_referer"] == "https://sehuatang.org/thread-http-newer.html"
    assert bundle["user_agent"] is None
    assert bundle["storage_state"] is None


def test_session_manager_keeps_last_attempt_diagnostics_separate_from_canonical_bundle() -> None:
    manager = SessionManager()
    http_ctx = manager.get(
        "main",
        "http",
        state={
            "cookie_jar": {"cf_clearance": "token"},
            "page_referer": "https://sehuatang.org/thread-success.html",
            "last_final_url": "https://sehuatang.org/thread-success.html",
            "last_status": 200,
            "last_attempt_mode": "http",
            "_attempt_seq": 1,
        },
    )
    http_ctx.last_success_at = datetime.now(timezone.utc) - timedelta(minutes=2)

    class FakeContext:
        def cookies(self):
            return [{"name": "stale_cookie", "value": "stale"}]

        def storage_state(self):
            return {"origins": ["challenge"]}

    class FakePage:
        def evaluate(self, script):
            assert "navigator.userAgent" in script
            return "UA/challenge"

    def factory():
        return {"context": FakeContext(), "page": FakePage()}, None

    stealth_ctx = manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={
            "last_final_url": "https://sehuatang.org/challenge",
            "last_status": 403,
            "challenge_kind": "sehuatang_safe_gate",
            "last_attempt_mode": "stealth",
            "_attempt_seq": 2,
        },
    )

    bundle = manager.export_state_bundle("main", backend_name="cloakbrowser")

    assert bundle is not None
    assert bundle["cookies"] == [{"name": "cf_clearance", "value": "token"}]
    assert bundle["page_referer"] == "https://sehuatang.org/thread-success.html"
    assert bundle["diagnostics"] == {
        "last_final_url": "https://sehuatang.org/challenge",
        "last_status": 403,
        "challenge_kind": "sehuatang_safe_gate",
        "last_attempt_mode": "stealth",
    }
    assert stealth_ctx.last_success_at is None


def test_session_manager_preserves_canonical_page_state_after_recent_failed_attempt() -> None:
    manager = SessionManager()

    class FakeContext:
        def cookies(self):
            return [{"name": "stealth_cookie", "value": "success"}]

        def storage_state(self):
            return {"origins": ["success"]}

    class FakePage:
        def evaluate(self, script):
            assert "navigator.userAgent" in script
            return "UA/success"

    def factory():
        return {"context": FakeContext(), "page": FakePage()}, None

    success_ctx = manager.get(
        "main",
        "stealth",
        factory,
        backend_name="cloakbrowser",
        state={
            "site_state": {"safeid": "success-safe"},
            "page_referer": "https://sehuatang.org/thread-success.html",
            "last_final_url": "https://sehuatang.org/thread-success.html",
            "last_status": 200,
            "last_attempt_mode": "stealth",
            "_attempt_seq": 1,
        },
    )
    success_ctx.last_success_at = datetime.now(timezone.utc) - timedelta(minutes=1)

    failed_ctx = manager.get(
        "main",
        "http",
        state={
            "cookie_jar": {"http_cookie": "failed"},
            "last_final_url": "https://sehuatang.org/member.php?mod=logging&action=login",
            "last_status": 403,
            "challenge_kind": "cf_challenge",
            "last_attempt_mode": "http",
            "_attempt_seq": 2,
        },
    )

    bundle = manager.export_state_bundle("main", backend_name="cloakbrowser")

    assert bundle is not None
    assert bundle["cookies"] == [{"name": "stealth_cookie", "value": "success"}]
    assert bundle["user_agent"] == "UA/success"
    assert bundle["storage_state"] == {"origins": ["success"]}
    assert bundle["site_state"] == {"safeid": "success-safe"}
    assert bundle["page_referer"] == "https://sehuatang.org/thread-success.html"
    assert bundle["diagnostics"] == {
        "last_final_url": "https://sehuatang.org/member.php?mod=logging&action=login",
        "last_status": 403,
        "challenge_kind": "cf_challenge",
        "last_attempt_mode": "http",
    }
    assert failed_ctx.last_success_at is None


def test_session_manager_list_sessions_serializes_datetime_state_values() -> None:
    manager = SessionManager()
    ctx = manager.get(
        "main",
        "http",
        state={
            "cookie_jar": {"cf_clearance": "token"},
        },
    )
    attempt_ts = datetime.now(timezone.utc)
    ctx.state["_last_attempted_at"] = attempt_ts

    rows = manager.list_sessions()

    assert len(rows) == 1
    assert rows[0]["state"]["_last_attempted_at"] == attempt_ts.isoformat()


@pytest.mark.asyncio
async def test_session_manager_get_async_awaits_async_runtime_refresh_before_returning() -> None:
    manager = SessionManager()
    refreshed: list[int] = []

    class _AsyncRefreshableClient:
        async def refresh_runtime_config(self, *, timeout_s: int):
            await asyncio.sleep(0)
            refreshed.append(timeout_s)

    def factory():
        return _AsyncRefreshableClient(), None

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
    second = await manager.get_async(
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
    assert refreshed == [45]
    assert second.last_transition == "refreshed"
    assert second.reused is True


@pytest.mark.asyncio
async def test_session_manager_does_not_mark_refreshed_when_runtime_refresh_fails() -> None:
    manager = SessionManager()

    class _FailingRefreshClient:
        async def refresh_runtime_config(self, *, timeout_s: int):
            del timeout_s
            await asyncio.sleep(0)
            raise RuntimeError("refresh failed")

    def factory():
        return _FailingRefreshClient(), None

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
    second = await manager.get_async(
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
    assert second.last_transition != "refreshed"
    assert second.state["timeout_s"] == 20
