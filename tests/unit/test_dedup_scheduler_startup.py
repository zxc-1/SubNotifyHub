from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from services.dedup.models import DedupConfig
from services.dedup.services.scheduler import DedupScheduler, ScheduleConfig
from services.dedup.stores.config_store import ConfigStore


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_scheduler_start_loads_persisted_enabled_config(tmp_path: Path) -> None:
    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.set_json(
            "schedule_state",
            {
                "version": 1,
                "config": ScheduleConfig(
                    enabled=True,
                    schedule_type="cron",
                    cron_expression="0 0 1 1 *",
                ).to_dict(),
                "status": {},
                "updated_at": "2026-05-05T00:00:00",
            },
        )

        scheduler = DedupScheduler(config_store=store)
        await scheduler.start()
        await asyncio.sleep(0)

        try:
            assert scheduler._scheduler_task is not None
            assert not scheduler._scheduler_task.done()
        finally:
            await scheduler.stop()

    _run(_go())


def test_scheduler_trigger_now_loads_persisted_scan_options(tmp_path: Path) -> None:
    async def _go() -> None:
        seen: dict[str, Any] = {}
        started = asyncio.Event()

        async def scan_callback(**kwargs: Any) -> str:
            seen.update(kwargs)
            started.set()
            return "scan-task"

        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.set_json(
            "schedule_state",
            {
                "version": 1,
                "config": ScheduleConfig(
                    enabled=True,
                    schedule_type="cron",
                    cron_expression="0 0 1 1 *",
                    scan_target="emby",
                    use_incremental=False,
                ).to_dict(),
                "status": {},
                "updated_at": "2026-05-05T00:00:00",
            },
        )

        scheduler = DedupScheduler(scan_callback=scan_callback, config_store=store)
        task_id = await scheduler.trigger_now()
        assert task_id is not None

        try:
            await asyncio.wait_for(started.wait(), timeout=1)
            assert seen == {"target": "emby", "incremental": False}
        finally:
            await scheduler.stop()

    _run(_go())


def test_scheduler_update_config_starts_and_stops_loop() -> None:
    async def _go() -> None:
        scheduler = DedupScheduler()
        enabled = ScheduleConfig(
            enabled=True,
            schedule_type="cron",
            cron_expression="0 0 1 1 *",
        )

        assert await scheduler.update_config(enabled) is True
        await asyncio.sleep(0)
        assert scheduler._scheduler_task is not None
        assert not scheduler._scheduler_task.done()

        disabled = ScheduleConfig(enabled=False, schedule_type="interval")
        assert await scheduler.update_config(disabled) is True
        await asyncio.sleep(0)
        assert scheduler._scheduler_task is None or scheduler._scheduler_task.done()

        await scheduler.stop()

    _run(_go())


def test_scheduler_without_scan_callback_records_failed_run_instead_of_success() -> None:
    async def _go() -> None:
        scheduler = DedupScheduler(scan_callback=None, notify_callback=None)

        await scheduler._execute_scheduled_task()

        status = await scheduler.get_status()
        assert status.total_runs == 1
        assert status.successful_runs == 0
        assert status.failed_runs == 1
        assert status.last_run_result == "failed"
        assert status.last_run_task_id is None

    _run(_go())


def test_scheduler_notify_failure_marks_run_failed_instead_of_success() -> None:
    async def _go() -> None:
        async def scan_callback(*, target: str, incremental: bool) -> str:  # noqa: ARG001
            return "scan-task-notify-fail"

        async def notify_callback(*, task_id: str | None, result: str, detail: str, clean_report: Any) -> None:  # noqa: ARG001
            raise RuntimeError("notify transport unavailable")

        scheduler = DedupScheduler(scan_callback=scan_callback, notify_callback=notify_callback)

        await scheduler._execute_scheduled_task()

        status = await scheduler.get_status()
        assert status.total_runs == 1
        assert status.successful_runs == 0
        assert status.failed_runs == 1
        assert status.last_run_result == "failed"
        assert status.last_run_task_id == "scan-task-notify-fail"

    _run(_go())


def test_global_scheduler_uses_default_callbacks_when_created_without_arguments(monkeypatch) -> None:
    async def _go() -> None:
        from services.dedup.services import scheduler as scheduler_module

        seen: dict[str, Any] = {}
        finished = asyncio.Event()

        async def scan_callback(*, target: str, incremental: bool) -> str:
            seen["scan"] = {"target": target, "incremental": incremental}
            finished.set()
            return "scan-task-1"

        async def clean_callback(*, task_id: str, mode: str) -> None:
            seen["clean"] = {"task_id": task_id, "mode": mode}

        async def notify_callback(*, task_id: str | None, result: str, detail: str, clean_report: Any) -> None:
            seen["notify"] = {"task_id": task_id, "result": result, "detail": detail, "clean_report": clean_report}

        scheduler_module.reset_scheduler()
        monkeypatch.setattr(scheduler_module, "_default_scan_callback", scan_callback)
        monkeypatch.setattr(scheduler_module, "_default_clean_callback", clean_callback)
        monkeypatch.setattr(scheduler_module, "_default_notify_callback", notify_callback)

        scheduler = scheduler_module.get_scheduler()
        await scheduler.update_config(ScheduleConfig(scan_target="emby", use_incremental=False, auto_clean=True))
        task_id = await scheduler.trigger_now()
        assert task_id is not None

        try:
            await asyncio.wait_for(finished.wait(), timeout=1)
            if scheduler._running_task is not None:
                await asyncio.wait_for(scheduler._running_task, timeout=1)
            status = await scheduler.get_status()
            assert seen["scan"] == {"target": "emby", "incremental": False}
            assert seen["clean"] == {"task_id": "scan-task-1", "mode": "trash"}
            assert seen["notify"] == {"task_id": "scan-task-1", "result": "success", "detail": "", "clean_report": None}
            assert status.successful_runs == 1
            assert status.last_run_task_id == "scan-task-1"
        finally:
            await scheduler.stop()
            scheduler_module.reset_scheduler()

    _run(_go())


def test_default_clean_callback_forwards_move_target_dir_from_dedup_config(
    monkeypatch,
    tmp_path: Path,
) -> None:
    async def _go() -> None:
        from services.dedup.services import scheduler as scheduler_module

        seen: dict[str, Any] = {}
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.save_config(DedupConfig(clean_mode="move", clean_target_dir="123"))

        class _Scanner:
            async def get_duplicate_groups(self, task_id: str):
                assert task_id == "task-1"
                return ["group-1"]

        class _BatchOps:
            def select_all_non_recommended(self, groups):
                seen["groups"] = groups
                return SimpleNamespace(selected_files=[SimpleNamespace(file_id="source-1")])

        class _PlanService:
            async def preview(self, request):
                seen["request"] = request
                return SimpleNamespace(
                    plan_id="plan-move",
                    items=(SimpleNamespace(file_id="source-1", allowed=True),),
                )

        class _Executor:
            async def execute(self, plan_id):
                seen["plan_id"] = plan_id
                return SimpleNamespace(status="completed", success_count=1, failed_count=0)

        monkeypatch.setattr("services.dedup.services.scanner.get_media_scanner", lambda: _Scanner())
        monkeypatch.setattr("services.dedup.services.batch_ops.get_batch_ops_service", lambda: _BatchOps())
        monkeypatch.setattr("services.dedup.services.clean_plan_service.get_clean_plan_service", lambda: _PlanService())
        monkeypatch.setattr("services.dedup.services.clean_executor.get_clean_executor", lambda: _Executor())
        monkeypatch.setattr("services.dedup.stores.config_store.get_config_store", lambda: store)

        await scheduler_module._default_clean_callback(task_id="task-1", mode="move")

        assert seen["groups"] == ["group-1"]
        assert seen["request"].file_ids == ("source-1",)
        assert seen["request"].action == "move"
        assert seen["request"].target_dir == "123"
        assert seen["request"].local_action == "quarantine"
        assert seen["request"].task_id == "task-1"
        assert seen["plan_id"] == "plan-move"

    _run(_go())


def test_default_clean_callback_uses_provenance_plan_executor_not_legacy_batch_clean(monkeypatch) -> None:
    async def _go() -> None:
        from services.dedup.models.clean_plan import CleanExecutionResult, CleanRequest
        from services.dedup.services import scheduler as scheduler_module

        seen: dict[str, Any] = {}
        selected_file = SimpleNamespace(file_id="source-1", is_recommended=False)

        class _Scanner:
            async def get_duplicate_groups(self, task_id: str):
                assert task_id == "task-plan"
                return ["group-1"]

        class _BatchOps:
            def select_all_non_recommended(self, groups):
                seen["selected_groups"] = groups
                return SimpleNamespace(selected_files=[selected_file])

            async def clean_all_non_recommended(self, *args, **kwargs):
                raise AssertionError("scheduled clean must not call legacy batch clean")

        class _PlanService:
            async def preview(self, request: CleanRequest):
                seen["request"] = request
                return SimpleNamespace(
                    plan_id="plan-scheduled",
                    items=(SimpleNamespace(file_id="source-1", allowed=True),),
                )

        class _Executor:
            async def execute(self, plan_id: str):
                seen["plan_id"] = plan_id
                return CleanExecutionResult(
                    plan_id=plan_id,
                    status="completed",
                    items=(),
                    success_count=1,
                    failed_count=0,
                )

        monkeypatch.setattr("services.dedup.services.scanner.get_media_scanner", lambda: _Scanner())
        monkeypatch.setattr("services.dedup.services.batch_ops.get_batch_ops_service", lambda: _BatchOps())
        monkeypatch.setattr("services.dedup.services.clean_plan_service.get_clean_plan_service", lambda: _PlanService())
        monkeypatch.setattr("services.dedup.services.clean_executor.get_clean_executor", lambda: _Executor())

        await scheduler_module._default_clean_callback(task_id="task-plan", mode="trash")

        request = seen["request"]
        assert request.file_ids == ("source-1",)
        assert request.action == "trash"
        assert request.local_action == "quarantine"
        assert request.task_id == "task-plan"
        assert seen["plan_id"] == "plan-scheduled"

    _run(_go())


def test_default_clean_callback_never_executes_a_plan_without_cleanable_files(monkeypatch) -> None:
    async def _go() -> None:
        from services.dedup.services import scheduler as scheduler_module
        from services.dedup.services.scheduled_clean import ScheduledCleanEntry

        class _Scanner:
            async def get_duplicate_groups(self, task_id: str):
                return ["group-1"]

        class _BatchOps:
            def select_all_non_recommended(self, groups):
                return SimpleNamespace(selected_files=[SimpleNamespace(file_id="source-1")])

        class _PlanService:
            async def preview(self, request):
                return SimpleNamespace(
                    plan_id="plan-blocked",
                    items=(SimpleNamespace(file_id="source-1", allowed=False),),
                )

        class _Executor:
            async def execute(self, plan_id):
                raise AssertionError("blocked scheduled plan must not execute")

        monkeypatch.setattr("services.dedup.services.scanner.get_media_scanner", lambda: _Scanner())
        monkeypatch.setattr("services.dedup.services.batch_ops.get_batch_ops_service", lambda: _BatchOps())
        monkeypatch.setattr("services.dedup.services.clean_plan_service.get_clean_plan_service", lambda: _PlanService())
        monkeypatch.setattr("services.dedup.services.clean_executor.get_clean_executor", lambda: _Executor())

        report = await scheduler_module._default_clean_callback(task_id="task-blocked", mode="trash")

        assert (report.selected, report.cleaned, report.failed) == (1, 0, ())
        assert report.skipped == (ScheduledCleanEntry(file_id="source-1", name="source-1", reason="NAS 本地文件不支持自动清理，需要手动删除"),)

    _run(_go())


def test_default_clean_callback_rejects_non_numeric_move_target_dir_before_batch_clean(
    monkeypatch,
    tmp_path: Path,
) -> None:
    async def _go() -> None:
        from services.dedup.services import scheduler as scheduler_module

        cfg_path = tmp_path / "cfg.json"
        cfg_path.write_text(json.dumps({"clean_mode": "move", "clean_target_dir": "/待清理"}), encoding="utf-8")
        store = ConfigStore(storage_path=str(cfg_path))

        class _Scanner:
            async def get_duplicate_groups(self, task_id: str):
                assert task_id == "task-2"
                return ["group-1"]

        class _BatchOps:
            async def clean_all_non_recommended(
                self,
                groups,
                action: str = "move",
                target_dir: str | None = None,
                dry_run: bool = False,
            ):
                raise AssertionError("invalid move target_dir must not reach batch clean")

        monkeypatch.setattr("services.dedup.services.scanner.get_media_scanner", lambda: _Scanner())
        monkeypatch.setattr("services.dedup.services.batch_ops.get_batch_ops_service", lambda: _BatchOps())
        monkeypatch.setattr("services.dedup.stores.config_store.get_config_store", lambda: store)

        with pytest.raises(RuntimeError, match="scheduled clean move target_dir must be a numeric cid"):
            await scheduler_module._default_clean_callback(task_id="task-2", mode="move")

    _run(_go())
