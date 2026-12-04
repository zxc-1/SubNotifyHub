"""修补 httpcore 1.0.x：经 HTTP 代理建 TLS 隧道失败后，连接一直占着连接池槽位。

隧道连接先向代理发 CONNECT，拿到 2xx 后再在这条连接上做 TLS 握手。握手失败、超时或请求被取消时，
httpcore 既不关这条到代理的连接，也不标记失败：它停在「正在处理请求」的状态，不算关闭、过期或空闲，
连接池永远不回收。连续失败到 max_connections 次后，这个客户端的每个请求都报 PoolTimeout，只能重启进程。
直连（AsyncHTTPConnection）和 SOCKS 连接失败时会标记 _connect_failed，没有这个问题。

修法：隧道还没建好时出了任何异常（包括取消），就把到代理的连接关掉。关掉以后 is_closed() 为真，
连接池在这次请求的收尾里就把它移除。隧道建好以后的请求失败照旧交给 httpcore 处理。

装在类上，进程里所有 httpx 客户端（共享客户端、HDHive 等同步客户端）都生效。重复安装是空操作。
httpcore 升级后结构变了装不上时只告警不报错，tests/unit/test_http_proxy_tunnel_pool_leak.py 会在 CI 里拦住。
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from typing import Any

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

_MARK = "__snh_closes_unfinished_tunnel__"


def _tunnel_unfinished(connection: Any) -> bool:
    # 拿不到 _connected 时按「已建好」处理：宁可不关，也不误关正在用的隧道
    return getattr(connection, "_connected", True) is False


def _warn_close_failed(exc: BaseException) -> None:
    biz.warn_once(
        "⚠️ 关闭没建好的代理隧道失败（已忽略，不影响本次报错）：这条连接可能要等进程回收。"
        f"异常类型：{type(exc).__name__}。建议：如频繁出现，检查代理是否稳定，或重启服务释放连接。",
        key="http:proxy_tunnel_close_failed",
    )


def _wrap_async(original: Callable[[Any, Any], Awaitable[Any]]) -> Callable[[Any, Any], Awaitable[Any]]:
    @functools.wraps(original)
    async def handle_async_request(self: Any, request: Any) -> Any:
        try:
            return await original(self, request)
        except BaseException:
            # 被取消时这里的 await 也可能再被打断；httpcore 关连接时先把状态置为已关闭再等底层流，打断了也不会漏
            if _tunnel_unfinished(self):
                try:
                    await self._connection.aclose()
                except Exception as exc:
                    _warn_close_failed(exc)
            raise

    setattr(handle_async_request, _MARK, True)
    return handle_async_request


def _wrap_sync(original: Callable[[Any, Any], Any]) -> Callable[[Any, Any], Any]:
    @functools.wraps(original)
    def handle_request(self: Any, request: Any) -> Any:
        try:
            return original(self, request)
        except BaseException:
            if _tunnel_unfinished(self):
                try:
                    self._connection.close()
                except Exception as exc:
                    _warn_close_failed(exc)
            raise

    setattr(handle_request, _MARK, True)
    return handle_request


def install() -> bool:
    """给 httpcore 的隧道连接装上修补；装上（或已装过）返回 True，结构不认识时告警并返回 False。"""

    try:
        from httpcore._async.http_proxy import AsyncTunnelHTTPConnection
        from httpcore._sync.http_proxy import TunnelHTTPConnection

        targets = (
            (AsyncTunnelHTTPConnection, "handle_async_request", _wrap_async),
            (TunnelHTTPConnection, "handle_request", _wrap_sync),
        )
        for cls, attr, wrap in targets:
            original = getattr(cls, attr)
            if not getattr(original, _MARK, False):
                setattr(cls, attr, wrap(original))
    except (ImportError, AttributeError) as exc:
        biz.warn(
            "⚠️ 代理隧道连接池修补没装上：httpcore 的内部结构和预期不同。"
            "影响：走 HTTP 代理时，TLS 握手失败的连接可能一直占着连接池，最后所有请求报 PoolTimeout。"
            "建议：核对 httpcore 版本，更新 core/http/proxy_tunnel_fix.py。",
            原因=type(exc).__name__,
        )
        return False
    return True
