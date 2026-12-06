"""Projection of committed media workflow events onto the existing business log."""

from contextlib import contextmanager
from typing import TYPE_CHECKING

from core import logging as logctx
from core.logging import get_biz_logger
from domain.media_workflows.models import CommandContext
from services.media_workflows.stores.events import clean_event_text, event_payload

if TYPE_CHECKING:
    from services.media_workflows.migration_backup import PreparedDatabase


class MediaBusinessLog:
    def __init__(self) -> None:
        self.log = get_biz_logger(__name__)

    @contextmanager
    def bind(self, context: CommandContext, *, job_id: str, attempt_no: int, span_id: str):
        with (
            logctx.set_kind("user" if context.origin in {"admin_api", "tg", "forward", "rex", "hotlist"} else "system"),
            logctx.set_trace_id(context.trace_id),
            logctx.set_span(span_id, context.parent_span_id or ""),
            logctx.set_step(f"{job_id}/{attempt_no}"),
        ):
            yield

    def storage_prepared(self, prepared: "PreparedDatabase") -> None:
        if prepared.created:
            self.log.ok("✅ 原生媒体库已新建：首次启动自动建库。无需操作。", 版本=prepared.current_version)
            return
        self.log.ok(
            "✅ 原生媒体库已自动升级：升级前的库和密钥已备份。无需操作。",
            版本=prepared.current_version,
            本次迁移=list(prepared.applied),
            备份目录=str(prepared.backup) if prepared.backup else None,
        )

    def stage_result(self, state: str, counts: dict, code: str | None = None) -> None:
        level = "ok" if state == "succeeded" else "fail" if state == "failed" else "warn"
        fields = event_payload({"state": state, "counts": counts})
        if code:
            fields["code"] = clean_event_text(code)
        self.log.set_result(level, state, **fields)

    def emit_committed(self, event_view: dict) -> None:
        payload = event_payload(event_view.get("payload"))
        fields = {
            key: clean_event_text(value) if isinstance(value, str) else value
            for key in (
                "event_id",
                "event_type",
                "actor_key",
                "owner_key",
                "origin",
                "request_id",
                "trace_id",
                "backend_instance_id",
                "job_id",
                "subscription_id",
                "attempt_no",
                "step_key",
                "operation_key",
                "code",
            )
            if (value := event_view.get(key)) is not None
        }
        message = payload.pop("message", event_view["event_type"])
        level = event_view["level"]
        emit = {"WARNING": self.log.warn, "ERROR": self.log.error, "INFO": self.log.info}[level]
        with logctx.set_trace_id(fields["trace_id"]):
            emit(message, **fields, **payload)
            if state := payload.get("state"):
                self.stage_result(state, payload.get("counts", {}), fields.get("code"))
