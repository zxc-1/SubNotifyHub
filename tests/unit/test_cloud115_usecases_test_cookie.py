from __future__ import annotations

import asyncio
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
