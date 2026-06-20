from __future__ import annotations

import asyncio

import pytest

from services.dedup.models import ScanTaskStatus
from services.dedup.services import scheduler as scheduler_module
from services.dedup.services.notifier import DedupNotifier, NotifyConfig


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_default_notify_callback_raises_when_scan_complete_notification_returns_false(monkeypatch) -> None:
    async def _go() -> None:
        status = ScanTaskStatus(
            task_id="scan-task-1",
            status="completed",
            scanned_count=3,
            duplicate_groups=1,
        )

        class FakeScanner:
            async def get_task_status(self, task_id: str) -> ScanTaskStatus | None:
                assert task_id == "scan-task-1"
                return status

        class FakeNotifier:
            async def notify_scan_complete(self, result: ScanTaskStatus) -> bool:
                assert result is status
                return False

        monkeypatch.setattr(
            "services.dedup.services.scanner.get_media_scanner",
            lambda: FakeScanner(),
        )
        monkeypatch.setattr(
            "services.dedup.services.notifier.get_dedup_notifier",
            lambda: FakeNotifier(),
        )

        with pytest.raises(RuntimeError, match="dedup schedule notification failed"):
            await scheduler_module._default_notify_callback(
                task_id="scan-task-1",
                result="success",
            )

    _run(_go())


def test_default_notify_callback_does_not_fail_when_notification_is_suppressed_by_config(monkeypatch, tmp_path) -> None:
    async def _go() -> None:
        status = ScanTaskStatus(
            task_id="scan-task-disabled",
            status="completed",
            scanned_count=3,
            duplicate_groups=1,
        )
        notifier = DedupNotifier(config_path=str(tmp_path / "notify.json"))
        await notifier.update_config(NotifyConfig(enabled=False))

        class FakeScanner:
            async def get_task_status(self, task_id: str) -> ScanTaskStatus | None:
                assert task_id == "scan-task-disabled"
                return status

        monkeypatch.setattr(
            "services.dedup.services.scanner.get_media_scanner",
            lambda: FakeScanner(),
        )
        monkeypatch.setattr(
            "services.dedup.services.notifier.get_dedup_notifier",
            lambda: notifier,
        )

        await scheduler_module._default_notify_callback(
            task_id="scan-task-disabled",
            result="success",
        )

    _run(_go())


def test_default_notify_callback_does_not_emit_error_when_success_status_is_missing(monkeypatch) -> None:
    async def _go() -> None:
        calls: list[tuple[str, str]] = []

        class FakeScanner:
            async def get_task_status(self, task_id: str) -> ScanTaskStatus | None:
                assert task_id == "scan-task-missing"
                return None

        class FakeNotifier:
            async def notify_error(self, error_type: str, error_message: str) -> bool:
                calls.append((error_type, error_message))
                return True

        monkeypatch.setattr(
            "services.dedup.services.scanner.get_media_scanner",
            lambda: FakeScanner(),
        )
        monkeypatch.setattr(
            "services.dedup.services.notifier.get_dedup_notifier",
            lambda: FakeNotifier(),
        )

        await scheduler_module._default_notify_callback(
            task_id="scan-task-missing",
            result="success",
        )

        assert calls == []

    _run(_go())


def test_default_notify_callback_raises_when_error_notification_returns_false(monkeypatch) -> None:
    async def _go() -> None:
        status = ScanTaskStatus(
            task_id="scan-task-2",
            status="failed",
            error_message="scan crashed",
        )

        class FakeScanner:
            async def get_task_status(self, task_id: str) -> ScanTaskStatus | None:
                assert task_id == "scan-task-2"
                return status

        class FakeNotifier:
            async def notify_error(self, error_type: str, error_message: str) -> bool:
                assert error_type == "dedup.schedule"
                assert error_message == "scan crashed"
                return False

        monkeypatch.setattr(
            "services.dedup.services.scanner.get_media_scanner",
            lambda: FakeScanner(),
        )
        monkeypatch.setattr(
            "services.dedup.services.notifier.get_dedup_notifier",
            lambda: FakeNotifier(),
        )

        with pytest.raises(RuntimeError, match="dedup schedule notification failed"):
            await scheduler_module._default_notify_callback(
                task_id="scan-task-2",
                result="failed",
            )

    _run(_go())
