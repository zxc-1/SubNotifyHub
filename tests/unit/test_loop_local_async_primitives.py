from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any


async def _bind_lock_to_current_loop(lock: asyncio.Lock) -> None:
    await lock.acquire()
    waiter = asyncio.create_task(lock.acquire())
    await asyncio.sleep(0)
    waiter.cancel()
    try:
        await waiter
    except asyncio.CancelledError:
        pass
    # Keep the lock held after this loop closes; this mirrors reload/test
    # teardown races that expose loop-bound global locks.


def _locked_lock_from_new_loop(get_lock: Callable[[], Awaitable[asyncio.Lock]]) -> tuple[asyncio.AbstractEventLoop, asyncio.Lock]:
    loop = asyncio.new_event_loop()
    try:
        lock = loop.run_until_complete(get_lock())
        loop.run_until_complete(_bind_lock_to_current_loop(lock))
        return loop, lock
    except Exception:
        loop.close()
        raise


def _held_cross_loop_lock_from_new_loop(get_lock: Callable[[], Awaitable[Any]]) -> tuple[asyncio.AbstractEventLoop, Any]:
    loop = asyncio.new_event_loop()
    try:
        lock = loop.run_until_complete(get_lock())
        if isinstance(lock, asyncio.Lock):
            loop.run_until_complete(_bind_lock_to_current_loop(lock))
        else:
            lock.acquire()
        return loop, lock
    except Exception:
        loop.close()
        raise


def _release_held_lock(lock: Any) -> None:
    if isinstance(lock, asyncio.Lock):
        if lock.locked():
            lock.release()
        return
    try:
        lock.release()
    except RuntimeError:
        pass


def _lock_from_new_loop(get_lock: Callable[[], Awaitable[asyncio.Lock]]) -> asyncio.Lock:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(get_lock())
    finally:
        loop.close()


async def _bind_semaphore_to_current_loop(sem: asyncio.Semaphore) -> None:
    acquired = 0
    while not sem.locked():
        await sem.acquire()
        acquired += 1
    waiter = asyncio.create_task(sem.acquire())
    await asyncio.sleep(0)
    waiter.cancel()
    try:
        await waiter
    except asyncio.CancelledError:
        pass
    for _ in range(acquired):
        sem.release()


def _bound_semaphore_from_new_loop(
    get_sem: Callable[[], Awaitable[asyncio.Semaphore]],
) -> tuple[asyncio.AbstractEventLoop, asyncio.Semaphore]:
    loop = asyncio.new_event_loop()
    try:
        sem = loop.run_until_complete(get_sem())
        loop.run_until_complete(_bind_semaphore_to_current_loop(sem))
    except Exception:
        loop.close()
        raise
    return loop, sem


def _semaphore_from_new_loop(get_sem: Callable[[], Awaitable[asyncio.Semaphore]]) -> asyncio.Semaphore:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(get_sem())
    finally:
        loop.close()


async def _bind_event_to_current_loop(event: asyncio.Event) -> None:
    event.clear()
    waiter = asyncio.create_task(event.wait())
    await asyncio.sleep(0)
    waiter.cancel()
    try:
        await waiter
    except asyncio.CancelledError:
        pass


def _bound_event_from_new_loop(
    get_event: Callable[[], Awaitable[asyncio.Event]],
) -> tuple[asyncio.AbstractEventLoop, asyncio.Event]:
    loop = asyncio.new_event_loop()
    try:
        event = loop.run_until_complete(get_event())
        loop.run_until_complete(_bind_event_to_current_loop(event))
        return loop, event
    except Exception:
        loop.close()
        raise


def _event_from_new_loop(get_event: Callable[[], Awaitable[asyncio.Event]]) -> asyncio.Event:
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(get_event())
    finally:
        loop.close()


def test_crawler_http_client_lock_is_loop_local_after_prior_loop_waiter() -> None:
    from crawler.fetchers import http_client

    async def _get_http_client_lock() -> asyncio.Lock:
        return http_client._get_lock()

    first_loop, first_loop_lock = _locked_lock_from_new_loop(_get_http_client_lock)

    try:
        second_loop_lock = _lock_from_new_loop(_get_http_client_lock)
        assert second_loop_lock is not first_loop_lock
        assert second_loop_lock.locked() is False
    finally:
        if first_loop_lock.locked():
            first_loop_lock.release()
        first_loop.close()


def test_share_snapshot_evidence_locks_are_loop_local_after_prior_loop_waiter() -> None:
    from application.usecases.share_resolver import snapshot_support

    async def _get_snapshot_lock() -> asyncio.Lock:
        return await snapshot_support._get_lock("share-code-1")

    first_loop, first_loop_lock = _locked_lock_from_new_loop(_get_snapshot_lock)

    try:
        second_loop_lock = _lock_from_new_loop(_get_snapshot_lock)
        assert second_loop_lock is not first_loop_lock
        assert second_loop_lock.locked() is False
    finally:
        if first_loop_lock.locked():
            first_loop_lock.release()
        first_loop.close()


def test_crawler_runtime_global_pool_lock_is_loop_local_after_prior_loop_waiter() -> None:
    from crawler import runtime

    async def _get_runtime_lock() -> asyncio.Lock:
        return runtime._get_global_pool_lock()

    first_loop, first_loop_lock = _locked_lock_from_new_loop(_get_runtime_lock)

    try:
        second_loop_lock = _lock_from_new_loop(_get_runtime_lock)
        assert second_loop_lock is not first_loop_lock
        assert second_loop_lock.locked() is False
    finally:
        if first_loop_lock.locked():
            first_loop_lock.release()
        first_loop.close()


def test_web_access_session_context_lock_is_loop_local_after_prior_loop_waiter() -> None:
    from web_access.sessions import SessionManager

    manager = SessionManager()

    async def _get_session_lock() -> asyncio.Lock:
        ctx = manager.get("session-1", "http")
        return ctx.lock

    first_loop, first_loop_lock = _locked_lock_from_new_loop(_get_session_lock)

    try:
        second_loop_lock = _lock_from_new_loop(_get_session_lock)
        assert second_loop_lock is not first_loop_lock
        assert second_loop_lock.locked() is False
    finally:
        if first_loop_lock.locked():
            first_loop_lock.release()
        first_loop.close()


def test_forward_state_lock_is_loop_local_after_prior_loop_waiter() -> None:
    from forward_bridge.state import ForwardState

    state = ForwardState()

    async def _get_forward_lock() -> asyncio.Lock:
        return state._lock

    first_loop, first_loop_lock = _locked_lock_from_new_loop(_get_forward_lock)

    try:
        second_loop_lock = _lock_from_new_loop(_get_forward_lock)
        assert second_loop_lock is not first_loop_lock
        assert second_loop_lock.locked() is False
    finally:
        if first_loop_lock.locked():
            first_loop_lock.release()
        first_loop.close()


def test_tmdb_alias_enrichment_semaphore_is_loop_local_after_prior_loop_waiter() -> None:
    from integrations.tmdb_match import alias_enrichment

    async def _get_alias_sem() -> asyncio.Semaphore:
        return alias_enrichment._get_alias_enrich_sem()

    first_loop, first_loop_sem = _bound_semaphore_from_new_loop(_get_alias_sem)

    try:
        second_loop_sem = _semaphore_from_new_loop(_get_alias_sem)
        assert second_loop_sem is not first_loop_sem
        assert second_loop_sem.locked() is False
    finally:
        first_loop.close()


def test_crawler_runtime_bootstrap_init_lock_is_loop_local_after_prior_loop_waiter() -> None:
    from pathlib import Path

    from services.crawler.runtime_bootstrap import CrawlerRuntimeBootstrap

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    bootstrap = CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path=""),
        get_settings=lambda: SimpleNamespace(APP_ROLE="all"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=lambda *_args, **_kwargs: None,
        run_ddl=lambda *_args, **_kwargs: None,
        warn=lambda *_args, **_kwargs: None,
        ddl_path=Path("/tmp/ddl.sql"),
    )

    async def _get_bootstrap_lock() -> asyncio.Lock:
        return bootstrap._get_init_lock(request=request)

    first_loop, first_loop_lock = _locked_lock_from_new_loop(_get_bootstrap_lock)

    try:
        second_loop_lock = _lock_from_new_loop(_get_bootstrap_lock)
        assert second_loop_lock is not first_loop_lock
        assert second_loop_lock.locked() is False
    finally:
        if first_loop_lock.locked():
            first_loop_lock.release()
        first_loop.close()


def test_global_crawler_circuit_breaker_is_cross_loop_safe_after_prior_loop_waiter() -> None:
    from crawler.utils.circuit_breaker import get_global_circuit_breaker

    breaker = get_global_circuit_breaker("unit-cross-loop-circuit")

    async def _get_lock() -> Any:
        return breaker._lock

    first_loop, held_lock = _held_cross_loop_lock_from_new_loop(_get_lock)
    try:
        asyncio.run(breaker.record_success("example.com"))
    finally:
        _release_held_lock(held_lock)
        first_loop.close()


def test_global_crawler_host_rate_limiter_is_cross_loop_safe_after_prior_loop_waiter() -> None:
    from crawler.utils.host_rate_limiter import HostRatePolicy, get_global_limiter

    limiter = get_global_limiter(
        "unit-cross-loop-host",
        HostRatePolicy(min_delay_s=0.0, max_delay_s=0.0, burst_every=0),
    )

    async def _get_lock() -> Any:
        return limiter._lock

    first_loop, held_lock = _held_cross_loop_lock_from_new_loop(_get_lock)
    try:
        asyncio.run(limiter.wait_host("example.com"))
    finally:
        _release_held_lock(held_lock)
        first_loop.close()


def test_dedup_global_task_store_is_cross_loop_safe_after_prior_loop_waiter() -> None:
    from services.dedup.stores.task_store import get_task_store

    store = get_task_store()

    async def _get_lock() -> Any:
        return store._lock

    first_loop, held_lock = _held_cross_loop_lock_from_new_loop(_get_lock)
    try:
        asyncio.run(store.list_tasks())
    finally:
        _release_held_lock(held_lock)
        first_loop.close()


def test_dedup_scheduler_stop_event_is_loop_local_after_prior_loop_waiter() -> None:
    from services.dedup.services.scheduler import DedupScheduler

    scheduler = DedupScheduler()

    async def _get_stop_event() -> asyncio.Event:
        return scheduler._get_stop_event()

    first_loop, first_loop_event = _bound_event_from_new_loop(_get_stop_event)

    try:
        second_loop_event = _event_from_new_loop(_get_stop_event)
        assert second_loop_event is not first_loop_event
        assert second_loop_event.is_set() is False
    finally:
        first_loop.close()
