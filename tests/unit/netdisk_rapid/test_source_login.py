from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from services.netdisk_rapid.credentials import RapidCredentialStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginChallenge, LoginPollResult
from services.netdisk_rapid.login.service import SourceLoginService
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeAdapter:
    """Scripted adapter: 只验证框架行为，不碰任何网盘协议。"""

    provider_id = "aliyun"
    method = "qr"
    label = "阿里云盘 App 扫码"
    owned_fields = ("refresh_token", "access_token", "user_id", "drive_id")

    def __init__(self, results: list[LoginPollResult | Exception] | None = None) -> None:
        self.results = list(results or [])
        self.poll_calls = 0
        self.started_with: list[httpx.AsyncClient] = []

    async def start(self, client: httpx.AsyncClient) -> LoginChallenge:
        self.started_with.append(client)
        return LoginChallenge(qr_content="https://passport.example.invalid/qr?ck=1", state={"ck": "secret-ck"}, ttl_seconds=120)

    async def poll(self, client: httpx.AsyncClient, state: dict) -> LoginPollResult:
        del client
        assert state["ck"] == "secret-ck"
        self.poll_calls += 1
        result = self.results.pop(0) if self.results else LoginPollResult("pending")
        if isinstance(result, Exception):
            raise result
        return result


class _ClientRecorder:
    def __init__(self) -> None:
        self.clients: list[httpx.AsyncClient] = []

    def __call__(self) -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(500)))
        self.clients.append(client)
        return client


def _service(adapter: FakeAdapter, **kwargs) -> tuple[SourceLoginService, RapidCredentialStore, _Clock, _ClientRecorder]:
    credentials = RapidCredentialStore(AsyncInMemoryNetdiskRapidStore())
    clock = _Clock()
    clients = _ClientRecorder()
    service = SourceLoginService(credentials, adapters=[adapter], clock=clock, client_factory=clients, **kwargs)
    return service, credentials, clock, clients


async def test_methods_are_listed_per_provider_without_internal_state() -> None:
    service, *_ = _service(FakeAdapter())
    assert service.methods("aliyun") == [{"method": "qr", "label": "阿里云盘 App 扫码"}]
    assert service.methods("quark") == []


async def test_start_renders_qr_server_side_and_never_returns_adapter_state() -> None:
    service, _, _, _ = _service(FakeAdapter())
    view = await service.start("aliyun", "qr")
    assert view["status"] == "pending"
    assert view["provider_id"] == "aliyun"
    assert view["qr_image"].startswith("data:image/svg+xml;base64,")
    svg = base64.b64decode(view["qr_image"].split(",", 1)[1]).decode("utf-8")
    assert "<svg" in svg
    assert len(view["session_id"]) >= 24
    assert "secret-ck" not in repr(view)
    assert "passport.example.invalid" not in repr(view)


async def test_polls_are_throttled_and_report_scanned() -> None:
    adapter = FakeAdapter([LoginPollResult("scanned", message="已扫码，请在手机上确认")])
    service, _, clock, _ = _service(adapter)
    session_id = (await service.start("aliyun", "qr"))["session_id"]

    first = await service.poll(session_id)
    again = await service.poll(session_id)
    assert adapter.poll_calls == 1
    assert first["status"] == again["status"] == "scanned"
    assert first["message"] == "已扫码，请在手机上确认"
    assert "qr_image" not in first

    clock.advance(2)
    await service.poll(session_id)
    assert adapter.poll_calls == 2


async def test_authorized_writes_credentials_server_side_and_clears_stale_owned_fields() -> None:
    adapter = FakeAdapter([LoginPollResult("authorized", values={"refresh_token": "new-refresh", "user_id": "u-1", "drive_id": "d-1"})])
    service, credentials, _, clients = _service(adapter)
    await credentials.configure_source("aliyun", {"access_token": "stale-access", "temp_dir_id": "user-dir"})
    session_id = (await service.start("aliyun", "qr"))["session_id"]

    view = await service.poll(session_id)
    assert view["status"] == "authorized"
    assert view["configured"] is True
    assert "new-refresh" not in repr(view)
    async with credentials.lease("aliyun") as material:
        assert dict(material.values) == {"refresh_token": "new-refresh", "user_id": "u-1", "drive_id": "d-1", "temp_dir_id": "user-dir"}
    assert clients.clients[0].is_closed
    # 终态之后不再请求上游，状态保持
    assert (await service.poll(session_id))["status"] == "authorized"
    assert adapter.poll_calls == 1


async def test_expiry_cancel_and_unknown_sessions() -> None:
    service, _, clock, clients = _service(FakeAdapter())
    session_id = (await service.start("aliyun", "qr"))["session_id"]
    clock.advance(121)
    assert (await service.poll(session_id))["status"] == "expired"
    assert clients.clients[0].is_closed

    other = (await service.start("aliyun", "qr"))["session_id"]
    await service.cancel(other)
    assert clients.clients[1].is_closed
    for missing in (other, "no-such-session"):
        with pytest.raises(NetdiskRapidError) as error:
            await service.poll(missing)
        assert error.value.code == "LOGIN_SESSION_NOT_FOUND"

    with pytest.raises(NetdiskRapidError) as error:
        await service.start("quark", "qr")
    assert error.value.code == "LOGIN_METHOD_UNSUPPORTED"


async def test_transient_poll_errors_keep_waiting_then_fail_without_upstream_detail() -> None:
    boom = NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "upstream said token=abc")
    adapter = FakeAdapter([boom, boom, boom])
    service, _, clock, clients = _service(adapter)
    session_id = (await service.start("aliyun", "qr"))["session_id"]
    for _ in range(2):
        assert (await service.poll(session_id))["status"] == "pending"
        clock.advance(2)
    failed = await service.poll(session_id)
    assert failed["status"] == "failed"
    assert "abc" not in repr(failed)
    assert failed["message"]
    assert clients.clients[0].is_closed


async def test_capacity_evicts_and_closes_oldest_session() -> None:
    service, _, clock, clients = _service(FakeAdapter(), max_sessions=2)
    first = (await service.start("aliyun", "qr"))["session_id"]
    clock.advance(1)
    await service.start("aliyun", "qr")
    clock.advance(1)
    await service.start("aliyun", "qr")
    assert clients.clients[0].is_closed
    with pytest.raises(NetdiskRapidError) as error:
        await service.poll(first)
    assert error.value.code == "LOGIN_SESSION_NOT_FOUND"


async def test_adapter_owned_fields_must_be_source_fields() -> None:
    class BadAdapter(FakeAdapter):
        owned_fields = ("refresh_token", "password")

    with pytest.raises(ValueError):
        SourceLoginService(RapidCredentialStore(AsyncInMemoryNetdiskRapidStore()), adapters=[BadAdapter()])


async def test_cancel_during_in_flight_poll_defers_close_and_discards_late_authorization() -> None:
    # 长轮询来源（百度 unicast）一次 poll 会挂起数十秒；期间取消不能关掉在用的 client，迟到的授权也不能写凭据。
    class GatedAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.entered = asyncio.Event()
            self.release = asyncio.Event()

        async def poll(self, client: httpx.AsyncClient, state: dict) -> LoginPollResult:
            del client, state
            self.entered.set()
            await self.release.wait()
            return LoginPollResult("authorized", values={"refresh_token": "late-refresh"})

    adapter = GatedAdapter()
    service, credentials, _, clients = _service(adapter)
    session_id = (await service.start("aliyun", "qr"))["session_id"]
    in_flight = asyncio.create_task(service.poll(session_id))
    await adapter.entered.wait()

    await service.cancel(session_id)
    assert not clients.clients[0].is_closed

    adapter.release.set()
    view = await in_flight
    assert view["status"] == "cancelled"
    assert view["configured"] is False
    assert clients.clients[0].is_closed
    assert await credentials.get_provider_default("aliyun") is None
