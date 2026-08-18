from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services.dedup.integrations.cloud115_ops import BatchResult
from services.dedup.models.clean_plan import CleanExecutionItem, CleanExecutionResult, CleanPlan, CleanPlanItem, CleanPlanSummary, CleanRequest, FileFingerprint
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services.clean_executor import CleanExecutor, _status_from_result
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


class MissingRemote115(Fake115):
    async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool = True) -> BatchResult:
        assert to_recycle is True
        self.on_call()
        return BatchResult(
            total_items=len(file_ids),
            processed_items=0,
            failed_items=len(file_ids),
            errors=["upstream source is gone"],
            error_codes=["REMOTE_SOURCE_NOT_FOUND"],
        )


class Flaky115(Fake115):
    def __init__(self, on_call: Callable[[], None] = lambda: None) -> None:
        super().__init__(on_call=on_call)
        self.attempts = 0

    async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool = True) -> BatchResult:
        assert to_recycle is True
        self.on_call()
        self.attempts += 1
        if self.attempts == 1:
            return BatchResult(total_items=1, processed_items=0, failed_items=1, errors=["temporary failure"])
        self.deleted.extend(file_ids)
        return BatchResult(total_items=1, processed_items=1, failed_items=0)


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
    sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
    return CleanPlanItem(
        file_id="emby:9",
        provenance=MediaProvenance("emby", str(source), "account-a:42", "42", 7, "9", "owned"),
        remote_action="trash",
        local_action="quarantine",
        allowed=True,
        warnings=(),
        original_path=str(source.resolve()),
        quarantine_path=str(tmp_path / "quarantine" / "plan-1" / "root-0" / "Movie.strm"),
        source_fingerprint=FileFingerprint(stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, sha256),
        size_bytes=stat.st_size,
        status="planned",
    )


async def make_executor(
    tmp_path: Path,
    *,
    remote: Fake115,
    local: FakeQuarantine,
    status: str = "planned",
    expires_delta: timedelta = timedelta(minutes=15),
) -> tuple[CleanExecutor, CleanPlanStore, FakeIndex]:
    item = owned_plan_item(tmp_path)
    now = datetime.now(timezone.utc)
    request = CleanRequest(file_ids=(item.file_id,), action="trash", local_action="quarantine", task_id="scan-1")
    plan = CleanPlan(
        plan_id="plan-1",
        task_id="scan-1",
        request=request,
        items=(item,),
        summary=CleanPlanSummary.from_items((item,)),
        status=status,  # type: ignore[arg-type]
        created_at=now.isoformat(),
        expires_at=(now + expires_delta).isoformat(),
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


@pytest.mark.asyncio
async def test_remote_source_missing_is_idempotent_and_still_quarantines_strm(tmp_path: Path) -> None:
    events: list[str] = []
    remote = MissingRemote115(on_call=lambda: events.append("remote"))
    local = FakeQuarantine(on_call=lambda: events.append("local"))
    executor, store, index = await make_executor(tmp_path, remote=remote, local=local)

    result = await executor.execute("plan-1")

    assert result.status == "completed"
    assert events == ["remote", "local"]
    assert result.items[0].remote_state == "succeeded"
    assert result.items[0].remote_error_code == "REMOTE_SOURCE_NOT_FOUND"
    assert result.items[0].local_state == "succeeded"
    assert local.calls
    assert index.cleaned == [("scan-1", "emby:9", "plan-1")]


@pytest.mark.asyncio
async def test_retry_continues_pending_local_phase_after_remote_recovers(tmp_path: Path) -> None:
    events: list[str] = []
    remote = Flaky115(on_call=lambda: events.append("remote"))
    local = FakeQuarantine(on_call=lambda: events.append("local"))
    executor, _store, index = await make_executor(tmp_path, remote=remote, local=local)

    first = await executor.execute("plan-1")
    retried = await executor.retry("plan-1")

    assert first.status == "remote_failed"
    assert retried.status == "completed"
    assert events == ["remote", "remote", "local"]
    assert retried.items[0].remote_state == "succeeded"
    assert retried.items[0].local_state == "succeeded"
    assert index.cleaned == [("scan-1", "emby:9", "plan-1")]


@pytest.mark.asyncio
async def test_missing_local_metadata_is_persisted_as_failure(tmp_path: Path) -> None:
    events: list[str] = []
    remote = Fake115(on_call=lambda: events.append("remote"))
    executor, store, index = await make_executor(tmp_path, remote=remote, local=FakeQuarantine())
    plan = await store.load("plan-1")
    assert plan is not None
    invalid_item = replace(plan.items[0], quarantine_path=None)
    await store.save(replace(plan, items=(invalid_item,), summary=CleanPlanSummary.from_items((invalid_item,))))

    result = await executor.execute("plan-1")

    assert result.status == "local_failed"
    assert events == []
    assert result.items[0].remote_state == "pending"
    assert result.items[0].local_state == "failed"
    assert result.items[0].local_error_code == "LOCAL_QUARANTINE_METADATA_MISSING"
    assert index.cleaned == []


@pytest.mark.asyncio
async def test_legacy_plan_without_digest_fails_before_remote_side_effect(tmp_path: Path) -> None:
    events: list[str] = []
    remote = Fake115(on_call=lambda: events.append("remote"))
    executor, store, index = await make_executor(tmp_path, remote=remote, local=FakeQuarantine())
    plan = await store.load("plan-1")
    assert plan is not None
    fingerprint = plan.items[0].source_fingerprint
    assert fingerprint is not None
    legacy_item = replace(plan.items[0], source_fingerprint=replace(fingerprint, sha256=None))
    await store.save(replace(plan, items=(legacy_item,), summary=CleanPlanSummary.from_items((legacy_item,))))

    result = await executor.execute("plan-1")

    assert result.status == "local_failed"
    assert events == []
    assert result.items[0].remote_state == "pending"
    assert result.items[0].local_state == "failed"
    assert result.items[0].local_error_code == "LOCAL_QUARANTINE_METADATA_MISSING"
    assert index.cleaned == []


def test_pending_required_phase_is_never_reported_completed() -> None:
    result = CleanExecutionResult(
        plan_id="plan-1",
        status="running",
        items=(
            CleanExecutionItem(
                file_id="emby:9",
                remote_state="succeeded",
                local_state="pending",
                remote_error_code="",
                local_error_code="",
                original_path="/media/Movie.strm",
                quarantine_path="/quarantine/Movie.strm",
            ),
        ),
        success_count=0,
        failed_count=0,
    )

    assert _status_from_result(result) == "partial"


@pytest.mark.asyncio
async def test_executor_quarantines_missing_remote_source_without_calling_115(tmp_path: Path) -> None:
    remote = Fake115()
    local = FakeQuarantine()
    executor, store, index = await make_executor(tmp_path, remote=remote, local=local)
    plan = await store.load("plan-1")
    assert plan is not None
    local_only_item = replace(
        plan.items[0],
        provenance=replace(
            plan.items[0].provenance,
            cloud115_file_id=None,
            cloud115_parent_cid=None,
            ownership="unresolved",
            verified_account_identity=None,
        ),
        remote_action="blocked",
        warnings=("REMOTE_OWNERSHIP_UNVERIFIED",),
    )
    await store.save(replace(plan, items=(local_only_item,), summary=CleanPlanSummary.from_items((local_only_item,))))

    result = await executor.execute("plan-1")

    assert result.status == "completed"
    assert remote.deleted == []
    assert remote.moved == []
    assert local.calls == [(local_only_item.original_path, local_only_item.quarantine_path)]
    assert result.items[0].remote_state == "blocked"
    assert result.items[0].local_state == "succeeded"
    assert index.cleaned == [("scan-1", "emby:9", "plan-1")]


@pytest.mark.asyncio
async def test_missing_remote_client_fails_closed_with_stable_error_code(tmp_path: Path) -> None:
    executor, _store, index = await make_executor(tmp_path, remote=None, local=FakeQuarantine())  # type: ignore[arg-type]

    result = await executor.execute("plan-1")

    assert result.status == "remote_failed"
    assert result.success_count == 0
    assert result.failed_count == 1
    assert result.items[0].remote_error_code == "REMOTE_CLIENT_UNAVAILABLE"
    assert index.cleaned == []


@pytest.mark.asyncio
@pytest.mark.parametrize("initial_status", ["planned", "expired"])
async def test_executor_expires_plan_before_any_remote_local_or_index_side_effect(tmp_path: Path, initial_status: str) -> None:
    events: list[str] = []
    remote = Fake115(on_call=lambda: events.append("remote"))
    local = FakeQuarantine(on_call=lambda: events.append("local"))
    executor, store, index = await make_executor(
        tmp_path,
        remote=remote,
        local=local,
        status=initial_status,
        expires_delta=timedelta(seconds=-1),
    )

    result = await executor.execute("plan-1")

    assert result.status == "expired"
    assert events == []
    assert remote.deleted == []
    assert local.calls == []
    assert index.cleaned == []
    persisted = await store.load("plan-1")
    assert persisted is not None
    assert persisted.status == "expired"


@pytest.mark.asyncio
async def test_executor_treats_malformed_expiry_as_expired_before_side_effects(tmp_path: Path) -> None:
    events: list[str] = []
    remote = Fake115(on_call=lambda: events.append("remote"))
    local = FakeQuarantine(on_call=lambda: events.append("local"))
    executor, store, index = await make_executor(tmp_path, remote=remote, local=local)

    plan = await store.load("plan-1")
    assert plan is not None
    await store.save(replace(plan, expires_at="not-an-iso-timestamp"))

    result = await executor.execute("plan-1")

    assert result.status == "expired"
    assert events == []
    assert remote.deleted == []
    assert local.calls == []
    assert index.cleaned == []
    persisted = await store.load("plan-1")
    assert persisted is not None
    assert persisted.status == "expired"


@pytest.mark.asyncio
async def test_retry_cannot_bypass_expired_plan_side_effect_gate(tmp_path: Path) -> None:
    events: list[str] = []
    remote = Fake115(on_call=lambda: events.append("remote"))
    local = FakeQuarantine(on_call=lambda: events.append("local"))
    executor, store, index = await make_executor(
        tmp_path,
        remote=remote,
        local=local,
        status="remote_failed",
        expires_delta=timedelta(seconds=-1),
    )

    result = await executor.retry("plan-1")

    assert result.status == "expired"
    assert events == []
    assert remote.deleted == []
    assert local.calls == []
    assert index.cleaned == []
    persisted = await store.load("plan-1")
    assert persisted is not None
    assert persisted.status == "expired"
