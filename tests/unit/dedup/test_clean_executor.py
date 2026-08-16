from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services.dedup.integrations.cloud115_ops import BatchResult
from services.dedup.models.clean_plan import CleanPlan, CleanPlanItem, CleanPlanSummary, CleanRequest, FileFingerprint
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services.clean_executor import CleanExecutor
from services.dedup.services.local_quarantine import QuarantineResult
from services.dedup.stores.clean_plan_store import CleanPlanStore


class Fake115:
    def __init__(self, on_call: Callable[[], None] = lambda: None) -> None:
        self.on_call = on_call
        self.deleted: list[str] = []
        self.moved: list[tuple[str, int]] = []

    async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool = True) -> BatchResult:
        assert to_recycle is True
        self.on_call()
        self.deleted.extend(file_ids)
        return BatchResult(total_items=len(file_ids), processed_items=len(file_ids), failed_items=0)

    async def move_files_batch(self, file_ids: list[str], *, target_cid: int) -> BatchResult:
        self.on_call()
        self.moved.extend((file_id, target_cid) for file_id in file_ids)
        return BatchResult(total_items=len(file_ids), processed_items=len(file_ids), failed_items=0)


class Failing115(Fake115):
    async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool = True) -> BatchResult:
        assert to_recycle is True
        self.on_call()
        return BatchResult(total_items=len(file_ids), processed_items=0, failed_items=len(file_ids), errors=["upstream rejected"])


class FakeQuarantine:
    def __init__(self, on_call: Callable[[], None] = lambda: None) -> None:
        self.on_call = on_call
        self.calls: list[tuple[str, str]] = []

    async def move(
        self,
        *,
        original_path: str,
        quarantine_path: str,
        fingerprint: FileFingerprint,
    ) -> QuarantineResult:
        assert fingerprint.size > 0
        self.on_call()
        self.calls.append((original_path, quarantine_path))
        return QuarantineResult(original_path=original_path, quarantine_path=quarantine_path)


class FakeIndex:
    def __init__(self) -> None:
        self.cleaned: list[tuple[str | None, str, str]] = []

    async def mark_file_cleaned(self, task_id: str | None, file_id: str, *, plan_id: str) -> None:
        self.cleaned.append((task_id, file_id, plan_id))


def owned_plan_item(tmp_path: Path) -> CleanPlanItem:
    source = tmp_path / "media" / "Movie.strm"
    source.parent.mkdir()
    source.write_text("https://media.example/play?fileId=42\n", encoding="utf-8")
    stat = source.stat()
    return CleanPlanItem(
        file_id="emby:9",
        provenance=MediaProvenance("emby", str(source), "account-a:42", "42", 7, "9", "owned"),
        remote_action="trash",
        local_action="quarantine",
        allowed=True,
        warnings=(),
        original_path=str(source.resolve()),
        quarantine_path=str(tmp_path / "quarantine" / "plan-1" / "root-0" / "Movie.strm"),
        source_fingerprint=FileFingerprint(stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns),
        size_bytes=stat.st_size,
        status="planned",
    )


async def make_executor(tmp_path: Path, *, remote: Fake115, local: FakeQuarantine) -> tuple[CleanExecutor, CleanPlanStore, FakeIndex]:
    item = owned_plan_item(tmp_path)
    now = datetime(2026, 8, 16, tzinfo=timezone.utc)
    request = CleanRequest(file_ids=(item.file_id,), action="trash", local_action="quarantine", task_id="scan-1")
    plan = CleanPlan(
        plan_id="plan-1",
        task_id="scan-1",
        request=request,
        items=(item,),
        summary=CleanPlanSummary.from_items((item,)),
        status="planned",
        created_at=now.isoformat(),
        expires_at=(now + timedelta(minutes=15)).isoformat(),
    )
    store = CleanPlanStore(tmp_path / "dedup.db")
    await store.save(plan)
    index = FakeIndex()
    return CleanExecutor(store=store, remote=remote, local=local, index=index), store, index


@pytest.mark.asyncio
async def test_executor_calls_remote_before_local_and_persists_each_transition(tmp_path: Path) -> None:
    events: list[str] = []
    remote = Fake115(on_call=lambda: events.append("remote"))
    local = FakeQuarantine(on_call=lambda: events.append("local"))
    executor, store, index = await make_executor(tmp_path, remote=remote, local=local)

    result = await executor.execute("plan-1")

    assert result.status == "completed"
    assert events == ["remote", "local"]
    assert result.items[0].remote_state == "succeeded"
    assert result.items[0].local_state == "succeeded"
    assert (await store.execution_result("plan-1")) == result
    assert index.cleaned == [("scan-1", "emby:9", "plan-1")]


@pytest.mark.asyncio
async def test_remote_failure_does_not_touch_strm_or_report_success(tmp_path: Path) -> None:
    local = FakeQuarantine()
    executor, _store, index = await make_executor(tmp_path, remote=Failing115(), local=local)

    result = await executor.execute("plan-1")

    assert result.status == "remote_failed"
    assert local.calls == []
    assert result.success_count == 0
    assert result.items[0].remote_state == "failed"
    assert result.items[0].local_state == "pending"
    assert index.cleaned == []
