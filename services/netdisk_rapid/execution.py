from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

from services.netdisk_rapid.models import TaskStatus, TransferAttemptRecord, TransferMode

StageProgressSink = Callable[[TaskStatus, int, int], Awaitable[None] | None]


@dataclass(frozen=True)
class TransferUsecaseResult:
    success: bool
    transfer_mode: TransferMode
    attempts: tuple[TransferAttemptRecord, ...] = field(default_factory=tuple)
    error_code: str | None = None
    error_message: str | None = None
