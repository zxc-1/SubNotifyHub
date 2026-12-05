"""Explicit dispatch table for native media work and its control handlers."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from domain.media_workflows.models import CommandContext, JobClaim
from services.media_workflows.stores.jobs import JobStore

JOB_KINDS = frozenset(
    {
        "library.scan",
        "library.analyze",
        "share.analyze",
        "share.strm",
        "plan.build",
        "plan.execute",
        "strm.generate",
        "strm.task",
        "strm.convert",
        "maintenance.run",
        "strm.repair",
        "strm.cleanup_preview",
        "playback.rotate",
        "playback.materialize",
        "playback.cleanup",
        "subscription.search",
        "subscription.run",
        "subscription.cleanup",
        "subscription.batch_run",
        "transfer.execute",
        "acquisition.offline",
        "resource.unlock",
        "legacy.preview",
        "legacy.import",
        "telegram.command",
        "bot.organization",
        "automation.run",
        "directory.action",
        "emby.delete",
    }
)


@dataclass(frozen=True, slots=True)
class JobOutcome:
    state: str
    result: dict | None = None
    available_at_ms: int | None = None
    code: str | None = None
    new_attempt: bool = False
    # 给人看的中文原因；不给时按错误码取默认说明
    message: str | None = None


@dataclass(frozen=True, slots=True)
class JobExecution:
    claim: JobClaim
    job: dict
    store: JobStore
    context: CommandContext
    span_id: str


type JobHandler = Callable[[JobExecution], Awaitable[JobOutcome | None]]


class JobRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, JobHandler] = {}
        self._controls: dict[str, JobHandler] = {}

    def register(self, kind: str, handler: JobHandler, *, control: JobHandler | None = None) -> None:
        if kind not in JOB_KINDS:
            raise ValueError(f"Unknown native media job kind: {kind}")
        if kind in self._handlers:
            raise ValueError(f"A handler is already registered for: {kind}")
        self._handlers[kind] = handler
        if control is not None:
            self._controls[kind] = control

    @property
    def kinds(self) -> frozenset[str]:
        return frozenset(self._handlers)

    @property
    def control_kinds(self) -> frozenset[str]:
        return frozenset(self._controls)

    def handler(self, kind: str, *, control: bool = False) -> JobHandler | None:
        return (self._controls if control else self._handlers).get(kind)
