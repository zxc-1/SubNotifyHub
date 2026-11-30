from __future__ import annotations

import logging

import httpx
import pytest

from core.http.retry import async_request_with_retry, async_request_with_retry_json


class _FakeResponse:
    def __init__(self, *, status_code: int = 200, text: str = "ok", content: bytes = b"ok") -> None:
        self.status_code = status_code
        self.headers: dict[str, str] = {}
        self.text = text
        self.content = content
        self.closed = False

    def json(self) -> object:
        raise ValueError("bad json")

    async def aclose(self) -> None:
        self.closed = True


class _FakeClient:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.calls = 0

    async def request(self, *_args, **_kwargs) -> _FakeResponse:  # type: ignore[no-untyped-def]
        self.calls += 1
        return self.response


@pytest.mark.asyncio
async def test_async_request_with_retry_json_returns_none_for_bad_json() -> None:
    response = _FakeResponse(text="not-json")
    client = _FakeClient(response)

    status_code, data, snip = await async_request_with_retry_json(client, "GET", "https://example.invalid/api", text_snip_len=8)

    assert status_code == 200
    assert data is None
    assert snip == "not-json"
    assert response.closed is True


@pytest.mark.asyncio
async def test_async_request_with_retry_zero_attempts_still_sends_once() -> None:
    response = _FakeResponse(text="ok")
    client = _FakeClient(response)

    result = await async_request_with_retry(client, "GET", "https://example.invalid/api", max_attempts=0)

    assert result is response
    assert client.calls == 1


class _SequenceClient:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls = 0

    async def request(self, *_args, **_kwargs) -> _FakeResponse:  # type: ignore[no-untyped-def]
        self.calls += 1
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_async_request_with_retry_default_config_is_resolved_at_call_time(monkeypatch: pytest.MonkeyPatch) -> None:
    import core.http.retry as retry_mod
    from settings.retries import RetryConfig

    monkeypatch.setattr(retry_mod, "get_retry_config", lambda _category: RetryConfig.create(1, 0.0, 0.0))
    first = _FakeResponse(status_code=500, text="temporary")
    second = _FakeResponse(status_code=200, text="ok")
    client = _SequenceClient([first, second])

    result = await retry_mod.async_request_with_retry(client, "GET", "https://example.invalid/api")

    assert result is first
    assert client.calls == 1
    assert first.closed is False


@pytest.mark.asyncio
async def test_async_request_with_retry_json_reads_default_retry_config_at_call_time(monkeypatch) -> None:
    from types import SimpleNamespace

    from core.http import retry as retry_module

    response = _FakeResponse(status_code=500, text="retry")
    client = _FakeClient(response)

    monkeypatch.setattr(
        retry_module,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=2, backoff=(0.0, 0.0)),
    )

    async def fake_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(retry_module.asyncio, "sleep", fake_sleep)

    await retry_module.async_request_with_retry_json(client, "GET", "https://example.invalid/retry")

    assert client.calls == 2


@pytest.mark.asyncio
async def test_async_request_with_retry_caps_delay_by_backoff_max(monkeypatch) -> None:
    from types import SimpleNamespace

    from core.http import retry as retry_module

    response = _FakeResponse(status_code=500, text="retry")
    client = _FakeClient(response)
    delays: list[float] = []

    monkeypatch.setattr(
        retry_module,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=4, backoff=(0.0, 10.0), backoff_max=12.0),
    )

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(retry_module.asyncio, "sleep", fake_sleep)

    await retry_module.async_request_with_retry(client, "GET", "https://example.invalid/retry")

    assert client.calls == 4
    assert delays == [10.0, 12.0]


@pytest.mark.asyncio
async def test_async_request_with_retry_caps_delay_when_backoff_and_attempts_are_explicit(monkeypatch) -> None:
    from types import SimpleNamespace

    from core.http import retry as retry_module

    response = _FakeResponse(status_code=500, text="retry")
    client = _FakeClient(response)
    delays: list[float] = []

    monkeypatch.setattr(
        retry_module,
        "get_retry_config",
        lambda _category: SimpleNamespace(max_retries=9, backoff=(0.0, 99.0), backoff_max=12.0),
    )

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(retry_module.asyncio, "sleep", fake_sleep)

    await retry_module.async_request_with_retry(
        client,
        "GET",
        "https://example.invalid/retry",
        max_attempts=4,
        backoff=(0.0, 10.0),
    )

    assert client.calls == 4
    assert delays == [10.0, 12.0]


class _RaisingClient:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc
        self.calls = 0

    async def request(self, *_args, **_kwargs) -> _FakeResponse:  # type: ignore[no-untyped-def]
        self.calls += 1
        raise self.exc


def _retry_problem_logs(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING and "HTTP 请求" in r.getMessage()]


@pytest.fixture
def no_retry_wait(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    from core.http import retry as retry_module

    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(retry_module.asyncio, "sleep", fake_sleep)
    return delays


QUIET_CASES = pytest.mark.parametrize(("quiet", "expect_logs"), [(False, True), (True, False)], ids=["default", "quiet"])


@pytest.mark.asyncio
@QUIET_CASES
async def test_async_request_with_retry_quiet_retries_statuses_the_same_without_warnings(
    no_retry_wait: list[float], caplog: pytest.LogCaptureFixture, quiet: bool, expect_logs: bool
) -> None:
    caplog.set_level(logging.INFO)
    client = _FakeClient(_FakeResponse(status_code=503, text="busy"))

    result = await async_request_with_retry(client, "GET", "https://example.invalid/api", max_attempts=3, backoff=(0.0, 1.0), quiet=quiet)

    # quiet 只管日志：重试次数、退避、返回的最终响应都不变
    assert result.status_code == 503
    assert client.calls == 3
    assert no_retry_wait == [1.0]
    assert bool(_retry_problem_logs(caplog)) is expect_logs


@pytest.mark.asyncio
@QUIET_CASES
async def test_async_request_with_retry_quiet_still_raises_after_network_retries(
    no_retry_wait: list[float], caplog: pytest.LogCaptureFixture, quiet: bool, expect_logs: bool
) -> None:
    caplog.set_level(logging.INFO)
    client = _RaisingClient(httpx.ReadTimeout("timed out"))

    with pytest.raises(httpx.ReadTimeout):
        await async_request_with_retry(client, "GET", "https://example.invalid/api", max_attempts=3, backoff=(0.0, 1.0), quiet=quiet)

    assert client.calls == 3
    assert bool(_retry_problem_logs(caplog)) is expect_logs


@pytest.mark.asyncio
@QUIET_CASES
async def test_async_request_with_retry_quiet_does_not_log_non_retryable_failure(
    no_retry_wait: list[float], caplog: pytest.LogCaptureFixture, quiet: bool, expect_logs: bool
) -> None:
    caplog.set_level(logging.INFO)
    client = _RaisingClient(httpx.ProxyError("proxy refused"))

    with pytest.raises(httpx.ProxyError):
        await async_request_with_retry(client, "GET", "https://example.invalid/api", max_attempts=3, quiet=quiet)

    assert client.calls == 1
    assert bool(_retry_problem_logs(caplog)) is expect_logs


@pytest.mark.asyncio
async def test_async_request_with_retry_json_passes_quiet_through(no_retry_wait: list[float], caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    client = _FakeClient(_FakeResponse(status_code=503, text="busy"))

    status_code, _data, _snip = await async_request_with_retry_json(
        client, "GET", "https://example.invalid/api", max_attempts=2, backoff=(0.0, 0.0), quiet=True
    )

    assert status_code == 503
    assert client.calls == 2
    assert _retry_problem_logs(caplog) == []
