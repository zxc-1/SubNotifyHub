from __future__ import annotations

"""HTTP client port (P1).

Goal
----
Hide concrete HTTP libraries (e.g. httpx) behind a small protocol so feature
layers (notifier/tg_bot/application/...) do not import external deps directly.

Concrete adapters live under :mod:`integrations`.
"""
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


from dataclasses import dataclass
import json
from typing import Any, Mapping, MutableMapping, Protocol, runtime_checkable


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
        except Exception:
            biz.detail("⚠️ HTTP 响应内容解码失败", exc_info=True)
            return ""

    def json(self) -> Any:
        return json.loads(self.text or "{}")


@runtime_checkable
class AsyncHttpClient(Protocol):
    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> HttpResponse:
        ...
