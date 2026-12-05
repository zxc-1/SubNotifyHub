"""HDHive 付费解锁的结果分类。service、client、callbacks 都要用，单独放一处，免得互相导入。"""

from __future__ import annotations

import httpx

# 这几类错误出在连接建好之前，请求肯定没发出去；其余网络错误（读写超时、对方断开等）发生时请求可能已经到了对方
_NOT_SENT_ERRORS: tuple[type[BaseException], ...] = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.ProxyError,
    httpx.UnsupportedProtocol,
    httpx.LocalProtocolError,
)


def request_maybe_sent(exc: BaseException) -> bool:
    """发请求时出了这个错，请求有没有可能已经到了对方。认不出的错误按「可能到了」算。"""

    return not isinstance(exc, _NOT_SENT_ERRORS)


class HDHiveActionResultUnclear(RuntimeError):
    """Server Action 请求已经发出去，但没拿到能确认结果的响应（读超时、5xx、空结果）。"""


class HDHiveUnlockUncertain(RuntimeError):
    """解锁请求可能已经到了 HDHive，但没拿到确定的结果；为了不重复扣积分，没有换接口重发。

    retry_checks_first：再点一次解锁时，会不会先用不扣分的接口查一次是不是已经解锁（有签名会话才查得了）。
    """

    def __init__(self, *, retry_checks_first: bool) -> None:
        self.retry_checks_first = retry_checks_first
        super().__init__("HDHive 解锁结果不确定：请求可能已经到了 HDHive，没有自动重试")
