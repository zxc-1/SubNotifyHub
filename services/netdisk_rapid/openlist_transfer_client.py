from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.netdisk_rapid.errors import NetdiskRapidError

_SUCCEEDED_STATES = {"success", "succeeded"}
_TERMINAL_STATES = {*_SUCCEEDED_STATES, "failed", "canceled", "cancelled"}


@dataclass(frozen=True, slots=True)
class OpenListTransferTask:
    task_id: str
    state: str
    status: str
    progress: float
    total_bytes: int
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.state.strip().lower() in _SUCCEEDED_STATES

    @property
    def terminal(self) -> bool:
        return self.state.strip().lower() in _TERMINAL_STATES


@dataclass(frozen=True, slots=True)
class OpenListTransferSubmission:
    task: OpenListTransferTask | None


class OpenListTransferClient:
    """Retired network boundary, retained for explicit errors from old callers."""

    def __init__(self, *, base_url: str, token: str, http_client: Any, error_prefix: str = "OPENLIST_TRANSFER") -> None:
        del base_url, token, http_client, error_prefix

    async def _retired(self, *_args: Any, **_kwargs: Any) -> None:
        raise NetdiskRapidError("OPENLIST_RETIRED", "OpenList transfers are retired; use Python Rapid")

    submit = info = cancel = retry = _retired
