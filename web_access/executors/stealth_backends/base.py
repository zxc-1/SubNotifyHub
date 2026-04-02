from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable

from web_access.models import AccessPolicy, PageRequest
from web_access.sessions import SessionContext


@dataclass(slots=True)
class StealthRunResult:
    final_url: str | None
    status: int | None
    html: str | None
    text: str | None
    title: str | None
    transport_ok: bool
    raw: Any = None
    metadata: dict[str, Any] | None = None


class BaseStealthBackend(ABC):
    name: str = "base"

    def __init__(self, *, base_ctx: dict | None = None) -> None:
        self.base_ctx = base_ctx or {}

    def create_session(self, session_key: str | None, config: dict[str, Any]) -> tuple[Any, Callable[[], Any] | None]:
        del session_key, config
        return None, None

    async def preheat(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> bool:
        del request, session_ctx, policy
        return False

    @abstractmethod
    async def run(
        self,
        *,
        request: PageRequest,
        session_ctx: SessionContext,
        policy: AccessPolicy,
    ) -> StealthRunResult:
        raise NotImplementedError
