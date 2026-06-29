from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from services.cloud115 import usecases as cloud115_usecases


@pytest.mark.asyncio
async def test_cloud115_usecase_test_cookie_uses_explicit_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            seen["cookie"] = cookie
            seen["timeout"] = timeout

        async def list_downpath(self, force_refresh: bool = False) -> list[Any]:
            seen["force_refresh"] = force_refresh
            return []

        async def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    uc = cloud115_usecases.Cloud115Usecase(request=SimpleNamespace())
    result = await uc.test_cookie(cookie="explicit-cookie")

    assert result["ok"] is True
    assert seen == {
        "cookie": "explicit-cookie",
        "timeout": 12.0,
        "force_refresh": True,
        "closed": True,
    }


@pytest.mark.asyncio
async def test_module_level_test_cookie_still_uses_settings_cookie_for_admin_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            seen["cookie"] = cookie
            seen["timeout"] = timeout

        async def list_downpath(self, force_refresh: bool = False) -> list[Any]:
            seen["force_refresh"] = force_refresh
            return []

        async def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    result = await cloud115_usecases.test_cookie()

    assert result["ok"] is True
    assert seen == {
        "cookie": "env-cookie",
        "timeout": 12.0,
        "force_refresh": True,
        "closed": True,
    }


@pytest.mark.asyncio
async def test_cloud115_usecase_test_cookie_returns_failure_when_probe_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            return None

        async def list_downpath(self, force_refresh: bool = False) -> list[Any]:
            raise RuntimeError("probe boom")

        async def close(self) -> None:
            return None

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    uc = cloud115_usecases.Cloud115Usecase(request=SimpleNamespace())
    result = await uc.test_cookie(cookie="explicit-cookie")

    assert result == {"ok": False, "detail": "probe boom"}


@pytest.mark.asyncio
async def test_cloud115_usecase_test_cookie_returns_failure_when_client_init_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            raise RuntimeError("init boom")

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    uc = cloud115_usecases.Cloud115Usecase(request=SimpleNamespace())
    result = await uc.test_cookie(cookie="explicit-cookie")

    assert result == {"ok": False, "detail": "init boom"}


@pytest.mark.asyncio
async def test_cloud115_usecase_test_cookie_warns_when_close_fails_without_overriding_main_result(monkeypatch: pytest.MonkeyPatch) -> None:
    warn_calls: list[dict[str, Any]] = []

    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            return None

        async def list_downpath(self, force_refresh: bool = False) -> list[Any]:
            return []

        async def close(self) -> None:
            raise RuntimeError("close boom")

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)
    monkeypatch.setattr(
        cloud115_usecases.biz,
        "warn_once",
        lambda message, **kwargs: warn_calls.append({"message": message, **kwargs}),
    )

    uc = cloud115_usecases.Cloud115Usecase(request=SimpleNamespace())
    result = await uc.test_cookie(cookie="explicit-cookie")

    assert result["ok"] is True
    assert warn_calls
    assert "关闭 Cloud115Client 失败" in warn_calls[0]["message"]


@pytest.mark.asyncio
async def test_cloud115_usecase_test_cookie_propagates_cancelled_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            return None

        async def list_downpath(self, force_refresh: bool = False) -> list[Any]:
            raise asyncio.CancelledError()

        async def close(self) -> None:
            return None

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    uc = cloud115_usecases.Cloud115Usecase(request=SimpleNamespace())

    with pytest.raises(asyncio.CancelledError):
        await uc.test_cookie(cookie="explicit-cookie")


@pytest.mark.asyncio
async def test_cloud115_usecase_qrcode_and_downpath_methods_delegate_with_module_signatures(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_qrcode_start(payload: dict[str, Any] | None) -> dict[str, Any]:
        seen["qrcode_start_payload"] = payload
        return {"ok": True, "stage": "start"}

    async def fake_qrcode_poll(qid: str = "", qtoken: str = "") -> dict[str, Any]:
        seen["qrcode_poll"] = {"qid": qid, "qtoken": qtoken}
        return {"ok": True, "stage": "poll"}

    async def fake_list_downpath() -> dict[str, Any]:
        seen["list_downpath"] = True
        return {"ok": True, "items": [{"name": "Downloads", "file_id": "1", "is_selected": True}]}

    monkeypatch.setattr(cloud115_usecases, "qrcode_start", fake_qrcode_start)
    monkeypatch.setattr(cloud115_usecases, "qrcode_poll", fake_qrcode_poll)
    monkeypatch.setattr(cloud115_usecases, "list_downpath", fake_list_downpath)

    uc = cloud115_usecases.Cloud115Usecase(request=SimpleNamespace())

    assert await uc.qrcode_start(payload={"app": "web"}) == {"ok": True, "stage": "start"}
    assert await uc.qrcode_poll(qid="qid-1", qtoken="token-1") == {"ok": True, "stage": "poll"}
    assert await uc.list_downpath() == {"ok": True, "items": [{"name": "Downloads", "file_id": "1", "is_selected": True}]}
    assert seen == {
        "qrcode_start_payload": {"app": "web"},
        "qrcode_poll": {"qid": "qid-1", "qtoken": "token-1"},
        "list_downpath": True,
    }


@pytest.mark.asyncio
async def test_qrcode_poll_tolerates_non_numeric_cached_status(monkeypatch: pytest.MonkeyPatch) -> None:
    token = {"uid": "u1", "time": "t1", "sign": "s1"}
    key = cloud115_usecases._cloud115_qr_key(token)

    async def fake_gc() -> None:
        return None

    async def fake_read_state(read_key: str) -> dict[str, Any]:
        assert read_key == key
        return {"status": "oops", "detail": "cached", "cookie": ""}

    monkeypatch.setattr(cloud115_usecases, "_cloud115_qr_gc_async", fake_gc)
    monkeypatch.setattr(cloud115_usecases, "_cloud115_qr_read_state_async", fake_read_state)
    monkeypatch.setattr(cloud115_usecases, "_cloud115_qr_ensure_poller", lambda *args, **kwargs: None)

    result = await cloud115_usecases.qrcode_poll(qtoken=cloud115_usecases._cloud115_qr_pack_token(token))

    assert result == {"ok": True, "status": 0, "detail": "cached"}


@pytest.mark.asyncio
async def test_qrcode_start_uses_selected_app_for_token_and_qr_image(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, Any]] = []

    class _FakeP115Client:
        @staticmethod
        async def login_qrcode_token(*, app: str, async_: bool) -> dict[str, Any]:
            calls.append(("token", app, async_))
            return {"data": {"uid": "uid-1", "time": "time-1", "sign": "sign-1"}}

        @staticmethod
        async def login_qrcode(uid: str, *, app: str = "web", async_: bool) -> bytes:
            calls.append(("qrcode", uid, app, async_))
            return b"png"

    fake_p115client = SimpleNamespace(P115Client=_FakeP115Client, check_response=lambda response: response)
    monkeypatch.setitem(sys.modules, "p115client", fake_p115client)
    monkeypatch.setattr(cloud115_usecases, "get_settings", lambda: SimpleNamespace(CLOUD115_QR_APP="web"))
    monkeypatch.setattr(cloud115_usecases, "_cloud115_qr_gc", lambda: None)

    async def _write_state(*args, **kwargs) -> None:  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(cloud115_usecases, "_cloud115_qr_write_state_async", _write_state)
    monkeypatch.setattr(cloud115_usecases, "_cloud115_qr_ensure_poller", lambda *args, **kwargs: None)

    import core.storage as storage

    monkeypatch.setattr(storage, "update_env_file", lambda *args, **kwargs: True)

    result = await cloud115_usecases.qrcode_start({"app": "android"})

    assert result["ok"] is True
    assert result["app"] == "android"
    assert calls[:2] == [
        ("token", "android", True),
        ("qrcode", "uid-1", "android", True),
    ]


@pytest.mark.asyncio
async def test_list_downpath_tolerates_dirty_timeout_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            seen["cookie"] = cookie
            seen["timeout"] = timeout

        async def list_downpath(self) -> list[Any]:
            seen["listed"] = True
            return []

        async def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC="oops"),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    result = await cloud115_usecases.list_downpath()

    assert result == {"ok": True, "items": []}
    assert seen == {"cookie": "env-cookie", "timeout": 30.0, "listed": True, "closed": True}
