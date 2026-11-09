from __future__ import annotations

import asyncio
import sys
import weakref
from inspect import isawaitable

import httpx

from core.logging import get_biz_logger, get_trace_id
from settings.runtime_reload import get_settings_bus
from settings.timeouts import TimeoutCategory, get_timeout

from . import proxy_tunnel_fix

biz = get_biz_logger(__name__)

# 走 HTTP 代理时 TLS 握手失败的隧道连接不会还回连接池，占满后所有请求 PoolTimeout（见 proxy_tunnel_fix）
proxy_tunnel_fix.install()

# NOTE: asyncio/httpx objects are event-loop bound.
# Uvicorn typically runs a single loop per process, but tools/tests may import
# modules outside a running loop and later run under a different loop.
# Keep per-loop clients/locks to avoid "bound to a different event loop" errors.
_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = weakref.WeakKeyDictionary()
_retired_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, list[httpx.AsyncClient]]" = weakref.WeakKeyDictionary()
_retired_close_tasks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, set[asyncio.Task[None]]]" = weakref.WeakKeyDictionary()
_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()
_client_versions: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, float]]" = weakref.WeakKeyDictionary()
_HTTP_CLIENT_RETIRE_GRACE_SEC = 30.0


class _DetachedDefaultPool:
    """Safe replacement for urllib3 module-global pools after shutdown."""

    def clear(self) -> None:
        return None

    def request(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError("urllib3 default pool has been detached after HTTP client shutdown")


class _DetachedDefaultAsyncPool:
    """Safe replacement for urllib3_future_request module-global async pool."""

    async def clear(self) -> None:
        return None

    def close(self) -> None:
        return None

    async def request(self, *args: object, **kwargs: object) -> None:
        raise RuntimeError("urllib3 async default pool has been detached after HTTP client shutdown")


def _noop_pool_manager_del(self: object) -> None:
    return None


def _loop() -> asyncio.AbstractEventLoop:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        # In our async APIs this shouldn't happen; keep a deterministic fallback
        # for tooling that calls into this module outside a running loop.
        return asyncio.get_event_loop()


def _loop_id() -> int:
    """Return a stable identifier for the current event loop.

    Kept for backward compatibility with legacy imports from core.http_clients.
    """
    try:
        return id(_loop())
    except Exception:
        return 0


def _get_lock() -> asyncio.Lock:
    loop = _loop()
    lk = _locks.get(loop)
    if lk is None:
        lk = asyncio.Lock()
        _locks[loop] = lk
    return lk


def _settings_version() -> int:
    try:
        return int(get_settings_bus().version())
    except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
        biz.detail(f"settings version 读取失败（按 0 处理）：{type(exc).__name__}")
        return 0


def _client_signature() -> tuple[int, float]:
    return (_settings_version(), float(get_timeout(TimeoutCategory.HTTP_DEFAULT)))


async def _close_client_best_effort(client: httpx.AsyncClient) -> bool:
    try:
        await client.aclose()
        return True
    except (httpx.HTTPError, RuntimeError) as exc:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：HTTP 客户端关闭失败（已忽略）：{type(exc).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return False


async def _close_retired_client_after_grace(loop: asyncio.AbstractEventLoop, client: httpx.AsyncClient) -> None:
    delay = max(0.0, float(_HTTP_CLIENT_RETIRE_GRACE_SEC))
    if delay > 0:
        await asyncio.sleep(delay)

    if client not in (_retired_clients.get(loop) or []):
        return

    closed = await _close_client_best_effort(client)
    if not closed:
        return

    retired = _retired_clients.get(loop)
    if retired is None:
        return
    try:
        retired.remove(client)
    except ValueError:
        return
    if not retired:
        _retired_clients.pop(loop, None)


def _schedule_retired_close(loop: asyncio.AbstractEventLoop, client: httpx.AsyncClient) -> None:
    tasks = _retired_close_tasks.get(loop)
    if tasks is None:
        tasks = set()
        _retired_close_tasks[loop] = tasks

    task = loop.create_task(_close_retired_client_after_grace(loop, client))
    tasks.add(task)

    def _forget(done: asyncio.Task[None]) -> None:
        tasks.discard(done)
        if not tasks:
            _retired_close_tasks.pop(loop, None)
        try:
            done.exception()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：HTTP retired client 后台关闭任务失败（已忽略）：{type(exc).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

    task.add_done_callback(_forget)


def _retire_client(loop: asyncio.AbstractEventLoop, client: httpx.AsyncClient) -> None:
    retired = _retired_clients.get(loop)
    if retired is None:
        retired = []
        _retired_clients[loop] = retired
    retired.append(client)
    _schedule_retired_close(loop, client)


def _cancel_retired_close_tasks(loop: asyncio.AbstractEventLoop) -> None:
    for task in list(_retired_close_tasks.pop(loop, set()) or set()):
        if not task.done():
            task.cancel()


async def _inject_trace_id(request: httpx.Request) -> None:
    """Best-effort propagation of trace id to outbound HTTP requests."""
    try:
        if request.headers.get("X-Trace-Id"):
            return
        tid = str(get_trace_id() or "").strip()
        if tid:
            request.headers["X-Trace-Id"] = tid
    except (AttributeError, TypeError, KeyError) as e:
        # AttributeError: request.headers 不存在
        # TypeError: get_trace_id() 返回不可转换为字符串的类型
        # KeyError: headers 操作失败
        biz.detail(
            f"trace_id 注入跳过：{type(e).__name__}",
            exc_type=type(e).__name__,
            url=str(request.url) if hasattr(request, "url") else "unknown",
        )
        return


def _make_client() -> httpx.AsyncClient:
    # A single shared AsyncClient for the whole process:
    # - keeps connections warm (better latency)
    # - reduces file descriptors / TLS handshakes
    http_timeout = get_timeout(TimeoutCategory.HTTP_DEFAULT)
    timeout = httpx.Timeout(http_timeout, connect=http_timeout)
    limits = httpx.Limits(max_connections=100, max_keepalive_connections=30, keepalive_expiry=45.0)
    headers = {
        # Some servers behave better with an explicit UA (also helpful for debugging).
        "User-Agent": "emby-notifier/async-httpx",
    }
    return httpx.AsyncClient(
        timeout=timeout,
        limits=limits,
        headers=headers,
        follow_redirects=True,
        event_hooks={"request": [_inject_trace_id]},
    )


async def create_http_client() -> httpx.AsyncClient:
    """Create (or return) the shared httpx client for the current event loop."""
    loop = _loop()
    version = _client_signature()
    c = _clients.get(loop)
    if c is not None and _client_versions.get(loop) == version:
        return c

    async with _get_lock():
        c = _clients.get(loop)
        if c is not None and _client_versions.get(loop) == version:
            return c
        if c is not None:
            previous_version = _client_versions.get(loop)
            if previous_version is not None and previous_version[1] != version[1]:
                await _close_client_best_effort(c)
            else:
                _retire_client(loop, c)

        http_timeout = get_timeout(TimeoutCategory.HTTP_DEFAULT)
        biz.ok(f"HTTP 客户端已创建：默认超时 {http_timeout} 秒，最大连接数 100，保活连接数 30")
        c = _make_client()
        _clients[loop] = c
        _client_versions[loop] = version
    return c


async def get_http_client() -> httpx.AsyncClient:
    loop = _loop()
    c = _clients.get(loop)
    if c is None or _client_versions.get(loop) != _client_signature():
        c = await create_http_client()
    return c


async def close_http_client() -> None:
    """Close the current and retired clients for the current event loop."""
    loop = _loop()
    c = _clients.pop(loop, None)
    _cancel_retired_close_tasks(loop)
    retired = list(_retired_clients.pop(loop, []) or [])
    _client_versions.pop(loop, None)
    try:
        if c is not None:
            await c.aclose()
        for old_client in retired:
            await _close_client_best_effort(old_client)
    finally:
        # lock can also be dropped to prevent unbounded growth when tools spawn
        # multiple short-lived loops.
        _locks.pop(loop, None)


async def close_all_http_clients() -> None:
    """Close every tracked shared HTTP client.

    Test suites and short-lived tools can create shared clients on many event
    loops. Some of those loops are already gone by process shutdown, so closing
    only "the current loop" is not enough to prevent late transport cleanup from
    running during interpreter teardown.
    """
    clients = list(_clients.values())
    for retired in list(_retired_clients.values()):
        clients.extend(list(retired or []))

    for loop in list(_retired_close_tasks.keys()):
        _cancel_retired_close_tasks(loop)

    _clients.clear()
    _retired_clients.clear()
    _client_versions.clear()
    _locks.clear()

    seen: set[int] = set()
    for client in clients:
        if id(client) in seen:
            continue
        seen.add(id(client))
        await _close_client_best_effort(client)

    await _clear_urllib3_default_pools()


async def _clear_urllib3_default_pools() -> None:
    for module_name, pool_names in {
        "urllib3": {"_DEFAULT_POOL": _DetachedDefaultPool},
        "urllib3_future": {"_DEFAULT_POOL": _DetachedDefaultPool},
        "urllib3_future_request": {
            "_DEFAULT_POOL": _DetachedDefaultPool,
            "_DEFAULT_ASYNC_POOL": _DetachedDefaultAsyncPool,
        },
    }.items():
        try:
            module = sys.modules.get(module_name)
            if module is None:
                continue
            for pool_name, replacement_factory in pool_names.items():
                default_pool = getattr(module, pool_name, None)
                clear = getattr(default_pool, "clear", None)
                if callable(clear):
                    result = clear()
                    if isawaitable(result):
                        await result
                setattr(module, pool_name, replacement_factory())
        except Exception as exc:
            biz.warn_once(f"⚠️ 非关键异常已忽略：{module_name} 默认连接池关闭失败（已忽略）：{type(exc).__name__}。建议：请检查相关依赖版本；通常不影响主流程。")
    _neutralize_urllib3_future_poolmanager_destructor()


def _neutralize_urllib3_future_poolmanager_destructor() -> None:
    try:
        poolmanager = sys.modules.get("urllib3_future.poolmanager")
        if poolmanager is None:
            return
        pool_manager_class = getattr(poolmanager, "PoolManager", None)
        if pool_manager_class is None:
            return
        if getattr(pool_manager_class, "__del__", None) is getattr(pool_manager_class, "clear", None):
            pool_manager_class.__del__ = _noop_pool_manager_del
    except Exception as exc:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：urllib3_future PoolManager 析构保护失败（已忽略）：{type(exc).__name__}。建议：请检查相关依赖版本；通常不影响主流程。"
        )
