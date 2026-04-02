"""HTTP client port (P1).

Goal
----
Hide concrete HTTP libraries (e.g. httpx) behind a small protocol so feature
layers (notifier/tg_bot/application/...) do not import external deps directly.

Concrete adapters live under :mod:`integrations`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping, MutableMapping, Protocol, runtime_checkable

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class HttpError(RuntimeError):
    """Base error for HTTP operations (port-level)."""


class HttpTimeoutError(HttpError):
    """Timeout while performing an HTTP request."""


class HttpRequestError(HttpError):
    """Network / transport error while performing an HTTP request."""


class HttpStatusError(HttpError):
    """Non-success HTTP status considered exceptional by the caller."""

    def __init__(self, status_code: int, message: str = "", *, body_snip: str = "") -> None:
        super().__init__(message or f"HTTP status {status_code}")
        self.status_code = int(status_code)
        self.body_snip = str(body_snip or "")


class HttpDecodeError(HttpError):
    """Response body cannot be decoded as JSON when JSON was expected."""

    def __init__(self, message: str = "", *, body_snip: str = "") -> None:
        super().__init__(message or "HTTP response is not valid JSON")
        self.body_snip = str(body_snip or "")


@dataclass(frozen=True)
class HttpResponse:
    status_code: int
    headers: MutableMapping[str, str]
    content: bytes

    @property
    def text(self) -> str:
        try:
            # Best-effort decoding; callers should not rely on this for binary.
            return self.content.decode("utf-8", errors="replace")
        except Exception as e:
            biz.warn_once("⚠️ HTTP 响应内容解码失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            return ""

    def json(self, *, default: Any = None, strict: bool = False) -> Any:
        """Parse response body as JSON.

        Behavior:
          - Empty body (e.g. 204) -> return `default` (or `{}` when default is None)
          - Non-JSON body:
              * strict=False: log a business warning and return default
              * strict=True: raise HttpDecodeError (port-level, not stdlib JSONDecodeError)
        """

        fallback = {} if default is None else default
        body = self.text
        if not (body or "").strip():
            return fallback

        try:
            return json.loads(body)
        except json.JSONDecodeError as e:
            snip = (body or "")[:200]
            if strict:
                raise HttpDecodeError("HTTP 响应非 JSON", body_snip=snip) from e
            biz.warn("⚠️ HTTP 响应非 JSON（已返回默认值）：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", body_snip=snip)
            return fallback


@runtime_checkable
class AsyncHttpClient(Protocol):
    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> HttpResponse: ...
