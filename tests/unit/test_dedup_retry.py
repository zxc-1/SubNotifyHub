from __future__ import annotations

import importlib

import pytest

retry_module = importlib.import_module("services.dedup.utils.retry")
retry = retry_module.retry


@pytest.mark.asyncio
async def test_retry_decorator_empty_retryable_exceptions_disables_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    sleeps: list[float] = []

    async def _sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(retry_module.asyncio, "sleep", _sleep)

    @retry(max_retries=3, base_delay=0.0, retryable_exceptions=set())
    async def _always_fail() -> None:
        nonlocal calls
        calls += 1
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        await _always_fail()

    assert calls == 1
    assert sleeps == []
