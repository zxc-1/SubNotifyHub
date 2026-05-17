from __future__ import annotations

from web_access.constants import PAGE_STATE_UNKNOWN, STEALTH_MODE
from web_access.exceptions import ExecutorFailedError
from web_access.models import AccessPolicy, PageRequest, PageSnapshot
from web_access.sessions import SessionContext

from .stealth_backends.base import BaseStealthBackend


class StealthExecutor:
    mode = STEALTH_MODE

    def __init__(self, *, backend: BaseStealthBackend) -> None:
        self.backend = backend

    async def run(self, request: PageRequest, session_ctx: SessionContext, policy: AccessPolicy) -> PageSnapshot:
        try:
            result = await self.backend.run(
                request=request,
                session_ctx=session_ctx,
                policy=policy,
            )
        except Exception as exc:
            raise ExecutorFailedError(
                f"Stealth executor failed for {request.url}: {exc}",
                metadata=getattr(exc, "metadata", None),
                error_code=getattr(exc, "error_code", None),
            ) from exc
        return PageSnapshot(
            ok=False,
            url=request.url,
            final_url=result.final_url,
            mode=self.mode,
            status=result.status,
            html=result.html,
            text=result.text,
            title=result.title,
            metadata={
                "transport_ok": result.transport_ok,
                "stealth_backend": self.backend.name,
                **dict(result.metadata or {}),
            },
            errors=[],
            page_state=PAGE_STATE_UNKNOWN,
        )
