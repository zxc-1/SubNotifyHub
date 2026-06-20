from __future__ import annotations

import asyncio

from services.dedup.models import DuplicateMatch, MediaFile, MonitorLog
from services.dedup.services.ingest_monitor import IngestMonitor


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _make_match() -> DuplicateMatch:
    return DuplicateMatch(
        new_file=MediaFile(
            file_id="new-file",
            path="/movies/new.mkv",
            name="new.mkv",
            size=100,
            media_id="MOVIE-1",
        ),
        existing_file=MediaFile(
            file_id="old-file",
            path="/movies/old.mkv",
            name="old.mkv",
            size=90,
            media_id="MOVIE-1",
        ),
        new_score=80.0,
        existing_score=90.0,
        score_diff=-10.0,
    )


def test_notify_duplicate_returns_false_when_notifier_reports_failure() -> None:
    async def _go() -> None:
        match = _make_match()

        class FailingNotifier:
            async def notify_duplicate_detected(self, duplicate: DuplicateMatch) -> bool:
                assert duplicate is match
                return False

        monitor = IngestMonitor(notifier=FailingNotifier())

        assert await monitor._notify_duplicate(match) is False

    _run(_go())


def _make_log(log_id: str, *, timestamp: str, result: str = "detected") -> MonitorLog:
    return MonitorLog(
        log_id=log_id,
        timestamp=timestamp,
        file_path=f"/movies/{log_id}.mkv",
        file_name=f"{log_id}.mkv",
        result=result,  # type: ignore[arg-type]
    )


def test_ingest_monitor_get_logs_orders_mixed_offsets_by_normalized_utc() -> None:
    async def _go() -> None:
        monitor = IngestMonitor()
        monitor._logs = [
            _make_log("utc-earlier", timestamp="2026-01-01T00:30:00+00:00"),
            _make_log("offset-later", timestamp="2025-12-31T20:00:00-05:00"),
        ]

        logs = await monitor.get_logs(limit=10)

        assert [log.log_id for log in logs] == ["offset-later", "utc-earlier"]

    _run(_go())


def test_ingest_monitor_get_pending_logs_orders_mixed_offsets_by_normalized_utc() -> None:
    async def _go() -> None:
        monitor = IngestMonitor()
        monitor._logs = [
            _make_log("utc-earlier", timestamp="2026-01-01T00:30:00+00:00", result="pending"),
            _make_log("offset-later", timestamp="2025-12-31T20:00:00-05:00", result="detected"),
            _make_log("ignored", timestamp="2026-01-01T02:00:00+00:00", result="ignored"),
        ]

        logs = await monitor.get_pending_logs(limit=10)

        assert [log.log_id for log in logs] == ["offset-later", "utc-earlier"]

    _run(_go())
