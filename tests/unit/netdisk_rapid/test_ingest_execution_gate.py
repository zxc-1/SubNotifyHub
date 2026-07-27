from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from services.netdisk_rapid.execution import TransferUsecaseResult
from services.netdisk_rapid.ingest_executor import OpenListIngestExecutor
from services.netdisk_rapid.models import TransferMode

pytestmark = pytest.mark.asyncio


class RecordingGate:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    @asynccontextmanager
    async def hold(self, provider: str):
        self.events.append(f"gate-enter:{provider}")
        try:
            yield
        finally:
            self.events.append(f"gate-exit:{provider}")


class SourceResolver:
    def __init__(self, events: list[str], *, resolve_error: BaseException | None = None) -> None:
        self.events = events
        self.resolve_error = resolve_error

    def provider_for(self, record) -> str:
        return record.provider

    async def resolve(self, record):
        self.events.append("resolve")
        if self.resolve_error is not None:
            raise self.resolve_error
        return SimpleNamespace(resource_id="resource-1")


class RapidExecutor:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def attempt(self, source, *, target_cid, target_type, progress_sink):
        self.events.append("rapid")
        return TransferUsecaseResult(False, TransferMode.REJECT)


class TransferExecutor:
    def __init__(self, events: list[str], *, success: bool = True) -> None:
        self.events = events
        self.success = success

    async def execute(self, record, source, *, progress_sink, cancel_requested):
        self.events.extend(("copy", "verify"))
        return TransferUsecaseResult(self.success, TransferMode.OPENLIST_COPY)


class Cleaner:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    async def cleanup(self, source, task_id: str) -> None:
        self.events.append("cleanup")

    async def release(self, source, task_id: str) -> None:
        self.events.append("release")

    async def release_resource(self, resource_id: str, task_id: str, lifecycle_version: int) -> None:
        self.events.append("release-resource")


def build_executor(
    events: list[str],
    *,
    transfer_success: bool = True,
    resolve_error: BaseException | None = None,
) -> OpenListIngestExecutor:
    return OpenListIngestExecutor(
        source_resolver=SourceResolver(events, resolve_error=resolve_error),
        rapid_executor=RapidExecutor(events),
        transfer_executor=TransferExecutor(events, success=transfer_success),
        cleaner=Cleaner(events),
        execution_gate=RecordingGate(events),
    )


def task(**changes):
    values = {
        "task_id": "task-1",
        "provider": "guangya_share",
        "openlist_transfer_task_id": None,
        "target_cid": "0",
        "target_type": "115_normal",
        "source_temp_resource_id": "resource-1",
        "source_temp_resource_version": 1,
    }
    values.update(changes)
    return SimpleNamespace(**values)


async def test_gate_wraps_resolve_copy_verify_and_success_cleanup() -> None:
    events: list[str] = []

    result = await build_executor(events).execute(
        task(),
        progress_sink=None,
        cancel_requested=lambda: False,
    )

    assert result.success is True
    assert events == [
        "gate-enter:guangya_share",
        "resolve",
        "rapid",
        "copy",
        "verify",
        "cleanup",
        "gate-exit:guangya_share",
    ]


async def test_transfer_failure_releases_owner_before_gate_exit() -> None:
    events: list[str] = []

    result = await build_executor(events, transfer_success=False).execute(
        task(),
        progress_sink=None,
        cancel_requested=lambda: False,
    )

    assert result.success is False
    assert events[-2:] == ["release", "gate-exit:guangya_share"]


async def test_cancel_after_rapid_miss_releases_owner_before_gate_exit() -> None:
    events: list[str] = []

    result = await build_executor(events).execute(
        task(),
        progress_sink=None,
        cancel_requested=lambda: True,
    )

    assert result.success is False
    assert events == [
        "gate-enter:guangya_share",
        "resolve",
        "rapid",
        "release",
        "gate-exit:guangya_share",
    ]


async def test_resolve_failure_releases_persisted_owner_before_gate_exit() -> None:
    events: list[str] = []

    with pytest.raises(RuntimeError, match="resolve failed"):
        await build_executor(events, resolve_error=RuntimeError("resolve failed")).execute(
            task(),
            progress_sink=None,
            cancel_requested=lambda: False,
        )

    assert events == [
        "gate-enter:guangya_share",
        "resolve",
        "release-resource",
        "gate-exit:guangya_share",
    ]


async def test_resolve_cancellation_releases_persisted_owner_before_gate_exit() -> None:
    events: list[str] = []

    with pytest.raises(asyncio.CancelledError):
        await build_executor(events, resolve_error=asyncio.CancelledError()).execute(
            task(),
            progress_sink=None,
            cancel_requested=lambda: False,
        )

    assert events == [
        "gate-enter:guangya_share",
        "resolve",
        "release-resource",
        "gate-exit:guangya_share",
    ]


async def test_resumed_transfer_reacquires_gate_and_keeps_cleanup_inside() -> None:
    events: list[str] = []

    result = await build_executor(events).execute(
        task(openlist_transfer_task_id="copy-1"),
        progress_sink=None,
        cancel_requested=lambda: False,
    )

    assert result.success is True
    assert events == [
        "gate-enter:guangya_share",
        "resolve",
        "copy",
        "verify",
        "cleanup",
        "gate-exit:guangya_share",
    ]
