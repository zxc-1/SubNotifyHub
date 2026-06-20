from __future__ import annotations

import asyncio

import pytest

from core.exceptions.runtime_template import (
    SafeContextHandler,
    async_safe_context_template,
    execute_retry_async,
    execute_retry_sync,
    safe_context_template,
)


def _collect_sync_retry_trace() -> list[tuple]:
    trace: list[tuple] = []
    call_count = 0

    def operation() -> str:
        nonlocal call_count
        call_count += 1
        trace.append(("call", call_count))
        raise ValueError("boom")

    def should_retry(exc: Exception, attempt0: int) -> bool:
        trace.append(("should_retry", attempt0, type(exc).__name__))
        return attempt0 < 1

    def get_delay(attempt0: int) -> float:
        trace.append(("get_delay", attempt0))
        return 0.0

    def log_retry(exc: Exception, attempt: int, total_attempts: int, delay: float) -> None:
        trace.append(("log_retry", type(exc).__name__, attempt, total_attempts, delay))

    def on_retry(exc: Exception, attempt0: int) -> None:
        trace.append(("on_retry", type(exc).__name__, attempt0))
        raise RuntimeError("retry callback failed")

    def on_failure(exc: Exception) -> None:
        trace.append(("on_failure", type(exc).__name__))
        raise RuntimeError("failure callback failed")

    def warn_callback_failure(label: str, callback_exc: Exception) -> None:
        trace.append(("warn_callback_failure", label, type(callback_exc).__name__))

    def raise_final_failure(exc: Exception, total_attempts: int) -> Exception:
        trace.append(("raise_final_failure", type(exc).__name__, total_attempts))
        return LookupError(f"final:{type(exc).__name__}:{total_attempts}")

    with pytest.raises(LookupError, match="final:ValueError:2"):
        execute_retry_sync(
            operation,
            max_retries=1,
            should_retry=should_retry,
            get_delay=get_delay,
            log_retry=log_retry,
            warn_callback_failure=warn_callback_failure,
            raise_final_failure=raise_final_failure,
            on_retry=on_retry,
            on_failure=on_failure,
            unexpected_state_factory=lambda: RuntimeError("unexpected"),
        )

    return trace


async def _collect_async_retry_trace() -> list[tuple]:
    trace: list[tuple] = []
    call_count = 0

    async def operation() -> str:
        nonlocal call_count
        call_count += 1
        trace.append(("call", call_count))
        raise ValueError("boom")

    def should_retry(exc: Exception, attempt0: int) -> bool:
        trace.append(("should_retry", attempt0, type(exc).__name__))
        return attempt0 < 1

    def get_delay(attempt0: int) -> float:
        trace.append(("get_delay", attempt0))
        return 0.0

    def log_retry(exc: Exception, attempt: int, total_attempts: int, delay: float) -> None:
        trace.append(("log_retry", type(exc).__name__, attempt, total_attempts, delay))

    def on_retry(exc: Exception, attempt0: int) -> None:
        trace.append(("on_retry", type(exc).__name__, attempt0))
        raise RuntimeError("retry callback failed")

    def on_failure(exc: Exception) -> None:
        trace.append(("on_failure", type(exc).__name__))
        raise RuntimeError("failure callback failed")

    def warn_callback_failure(label: str, callback_exc: Exception) -> None:
        trace.append(("warn_callback_failure", label, type(callback_exc).__name__))

    def raise_final_failure(exc: Exception, total_attempts: int) -> Exception:
        trace.append(("raise_final_failure", type(exc).__name__, total_attempts))
        return LookupError(f"final:{type(exc).__name__}:{total_attempts}")

    with pytest.raises(LookupError, match="final:ValueError:2"):
        await execute_retry_async(
            operation,
            max_retries=1,
            should_retry=should_retry,
            get_delay=get_delay,
            log_retry=log_retry,
            warn_callback_failure=warn_callback_failure,
            raise_final_failure=raise_final_failure,
            on_retry=on_retry,
            on_failure=on_failure,
            unexpected_state_factory=lambda: RuntimeError("unexpected"),
        )

    return trace


def _collect_sync_safe_context_trace() -> list[tuple]:
    trace: list[tuple] = []

    class BrokenSyncResource:
        def close(self) -> None:
            trace.append(("close",))
            raise RuntimeError("close failed")

    def map_value_error(exc: Exception) -> Exception:
        trace.append(("map_exception", type(exc).__name__))
        return LookupError(f"mapped:{type(exc).__name__}")

    def warn_close_failure(close_exc: Exception) -> None:
        trace.append(("warn_close_failure", type(close_exc).__name__))

    with pytest.raises(LookupError, match="mapped:ValueError"):
        with safe_context_template(
            resource=BrokenSyncResource(),
            close_on_error=True,
            close_resource=lambda resource: resource.close(),
            warn_close_failure=warn_close_failure,
            handlers=[
                SafeContextHandler(
                    predicate=lambda exc: isinstance(exc, ValueError),
                    map_exception=map_value_error,
                )
            ],
        ):
            raise ValueError("boom")

    return trace


async def _collect_async_safe_context_trace() -> list[tuple]:
    trace: list[tuple] = []

    class BrokenAsyncResource:
        async def aclose(self) -> None:
            trace.append(("close",))
            raise RuntimeError("close failed")

    async def close_resource(resource: BrokenAsyncResource) -> None:
        await resource.aclose()

    def map_value_error(exc: Exception) -> Exception:
        trace.append(("map_exception", type(exc).__name__))
        return LookupError(f"mapped:{type(exc).__name__}")

    def warn_close_failure(close_exc: Exception) -> None:
        trace.append(("warn_close_failure", type(close_exc).__name__))

    with pytest.raises(LookupError, match="mapped:ValueError"):
        async with async_safe_context_template(
            resource=BrokenAsyncResource(),
            close_on_error=True,
            close_resource=close_resource,
            warn_close_failure=warn_close_failure,
            handlers=[
                SafeContextHandler(
                    predicate=lambda exc: isinstance(exc, ValueError),
                    map_exception=map_value_error,
                )
            ],
        ):
            raise ValueError("boom")

    return trace


def test_safe_context_runtime_template_on_exception_callback_fail_open_sync() -> None:
    trace: list[tuple] = []

    class Resource:
        def close(self) -> None:
            trace.append(("close",))

    def on_exception(exc: Exception) -> None:
        trace.append(("on_exception", type(exc).__name__))
        raise RuntimeError("boom")

    def map_value_error(exc: Exception) -> Exception:
        trace.append(("map_exception", type(exc).__name__))
        return LookupError(f"mapped:{type(exc).__name__}")

    with pytest.raises(LookupError, match="mapped:ValueError"):
        with safe_context_template(
            resource=Resource(),
            close_on_error=True,
            close_resource=lambda resource: resource.close(),
            warn_close_failure=lambda close_exc: trace.append(("warn_close_failure", type(close_exc).__name__)),
            warn_callback_failure=lambda label, callback_exc: trace.append(("warn_callback_failure", label, type(callback_exc).__name__)),
            handlers=[
                SafeContextHandler(
                    predicate=lambda exc: isinstance(exc, ValueError),
                    map_exception=map_value_error,
                    on_exception=on_exception,
                )
            ],
        ):
            raise ValueError("boom")

    assert trace == [
        ("on_exception", "ValueError"),
        ("warn_callback_failure", "on_exception", "RuntimeError"),
        ("close",),
        ("map_exception", "ValueError"),
    ]


@pytest.mark.asyncio
async def test_safe_context_runtime_template_on_exception_callback_fail_open_async() -> None:
    trace: list[tuple] = []

    class Resource:
        async def aclose(self) -> None:
            trace.append(("close",))

    def on_exception(exc: Exception) -> None:
        trace.append(("on_exception", type(exc).__name__))
        raise RuntimeError("boom")

    def map_value_error(exc: Exception) -> Exception:
        trace.append(("map_exception", type(exc).__name__))
        return LookupError(f"mapped:{type(exc).__name__}")

    with pytest.raises(LookupError, match="mapped:ValueError"):
        async with async_safe_context_template(
            resource=Resource(),
            close_on_error=True,
            close_resource=lambda resource: resource.aclose(),
            warn_close_failure=lambda close_exc: trace.append(("warn_close_failure", type(close_exc).__name__)),
            warn_callback_failure=lambda label, callback_exc: trace.append(("warn_callback_failure", label, type(callback_exc).__name__)),
            handlers=[
                SafeContextHandler(
                    predicate=lambda exc: isinstance(exc, ValueError),
                    map_exception=map_value_error,
                    on_exception=on_exception,
                )
            ],
        ):
            raise ValueError("boom")

    assert trace == [
        ("on_exception", "ValueError"),
        ("warn_callback_failure", "on_exception", "RuntimeError"),
        ("close",),
        ("map_exception", "ValueError"),
    ]


def test_retry_runtime_template_sync_async_share_fail_open_policy() -> None:
    sync_trace = _collect_sync_retry_trace()
    async_trace = asyncio.run(_collect_async_retry_trace())

    assert sync_trace == async_trace


def test_safe_context_runtime_template_sync_async_share_close_fail_open_policy() -> None:
    sync_trace = _collect_sync_safe_context_trace()
    async_trace = asyncio.run(_collect_async_safe_context_trace())

    assert sync_trace == async_trace
