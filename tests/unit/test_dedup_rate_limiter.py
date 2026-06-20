from __future__ import annotations

import pytest

from services.dedup.utils import rate_limiter as rate_limiter_module
from services.dedup.utils.rate_limiter import RateLimiter, RateLimiterConfig


@pytest.mark.asyncio
async def test_rate_limiter_waited_acquire_resets_refill_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0.0
    sleeps: list[float] = []

    def _monotonic() -> float:
        return now

    async def _sleep(duration: float) -> None:
        nonlocal now
        sleeps.append(duration)
        now += duration

    monkeypatch.setattr(rate_limiter_module.time, "monotonic", _monotonic)
    monkeypatch.setattr(rate_limiter_module.asyncio, "sleep", _sleep)

    limiter = RateLimiter(RateLimiterConfig(max_concurrent=10, rate_limit_per_second=1.0, burst_size=1))

    assert await limiter.acquire() is True
    limiter.release()

    assert await limiter.acquire() is True
    limiter.release()

    assert await limiter.acquire() is True
    limiter.release()

    assert sleeps == pytest.approx([1.0, 1.0])
