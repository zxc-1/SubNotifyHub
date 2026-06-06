from __future__ import annotations

from web_access.constants import HTTP_MODE, STEALTH_MODE
from web_access.detectors import Detector
from web_access.exceptions import ExecutorFailedError
from web_access.models import AccessPolicy, PageRequest, PageSnapshot
from web_access.sessions import SessionContext

from .http_executor import HttpExecutor
from .stealth_backends import build_stealth_backend
from .stealth_executor import StealthExecutor


class ExecutorManager:
    def __init__(self, *, base_ctx: dict | None = None, detector: Detector | None = None) -> None:
        self._detector = detector or Detector()
        self.base_ctx = base_ctx or {}
        self._executors = {
            HTTP_MODE: HttpExecutor(base_ctx=self.base_ctx),
        }

    async def run(
        self,
        mode: str,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> PageSnapshot:
        if mode == STEALTH_MODE:
            backend_name = self._resolve_allowed_stealth_backend(request, policy)
            executor = StealthExecutor(backend=build_stealth_backend(backend_name, base_ctx=self.base_ctx))
            return await executor.run(request=request, session_ctx=session_ctx, policy=policy)
        executor = self._executors[mode]
        return await executor.run(request=request, session_ctx=session_ctx)

    async def preheat(
        self,
        *,
        mode: str,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> bool:
        if mode != STEALTH_MODE:
            return False
        backend_name = self._resolve_allowed_stealth_backend(request, policy)
        backend = build_stealth_backend(backend_name, base_ctx=self.base_ctx)
        return bool(await backend.preheat(request=request, session_ctx=session_ctx, policy=policy))

    @staticmethod
    def _resolve_allowed_stealth_backend(request: PageRequest, policy: AccessPolicy) -> str:
        backend_name = str(request.stealth_backend or policy.stealth_backend or "").strip()
        allowed = tuple(str(item).strip() for item in (policy.allowed_stealth_backends or (policy.stealth_backend,)) if str(item).strip())
        if backend_name not in set(allowed):
            raise ExecutorFailedError(
                f"stealth backend is not allowed by policy: {backend_name}",
                error_code="STEALTH_BACKEND_NOT_ALLOWED",
                metadata={"stealth_backend": backend_name, "allowed_stealth_backends": list(allowed)},
            )
        return backend_name
