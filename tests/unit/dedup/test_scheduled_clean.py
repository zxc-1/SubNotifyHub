"""定时自动清理：跳过不能清理的文件、其余照常清理，通知里说明跳过和失败的原因。"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from services.dedup.integrations.cloud115_ops import BatchResult
from services.dedup.models import ScanTaskStatus
from services.dedup.models.media import MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services import scheduler as scheduler_module
from services.dedup.services.clean_executor import CleanExecutor
from services.dedup.services.clean_plan_service import CleanPlanService
from services.dedup.services.local_quarantine import LocalQuarantine
from services.dedup.services.notifier import DedupNotifier, NotifyConfig
from services.dedup.services.scheduler import DedupScheduler, ScheduleConfig
from services.dedup.stores.clean_plan_store import CleanPlanStore

_REPO = Path(__file__).resolve().parents[3]
_OWNER_UNVERIFIED = "无法确认网盘文件归属，不删除远端"
_NAS_LOCAL = "NAS 本地文件不支持自动清理，需要手动删除"


class _Index:
    def __init__(self, files: list[MediaFile], kept: dict[str, MediaFile] | None = None) -> None:
        self.files = {file.file_id: file for file in files}
        self.kept = kept or {}
        self.cleaned: list[str] = []

    async def get_file(self, task_id: str | None, file_id: str) -> MediaFile | None:
        assert task_id == "scan-1"
        return self.files.get(file_id)

    async def get_kept_file(self, task_id: str | None, file_id: str) -> MediaFile | None:
        """文件所在重复组的保留版本（与 IndexService 同名接口一致；剧集分组修复 #307 的清理预览会用到）。"""
        assert task_id == "scan-1"
        return self.kept.get(file_id)

    async def mark_file_cleaned(self, task_id: str | None, file_id: str, *, plan_id: str) -> None:
        self.cleaned.append(file_id)


class _Resolver:
    def __init__(self, values: dict[str, MediaProvenance]) -> None:
        self.values = values

    async def resolve(self, file: MediaFile, *, task_id: str | None = None) -> MediaProvenance:
        return self.values[file.file_id]


class _Fake115:
    def __init__(self, fail_ids: tuple[str, ...] = ()) -> None:
        self.fail_ids = fail_ids
        self.deleted: list[str] = []

    async def delete_files_batch(self, file_ids: list[str], *, to_recycle: bool = True) -> BatchResult:
        if any(file_id in self.fail_ids for file_id in file_ids):
            return BatchResult(total_items=1, processed_items=0, failed_items=1, errors=["upstream rejected"])
        self.deleted.extend(file_ids)
        return BatchResult(total_items=len(file_ids), processed_items=len(file_ids), failed_items=0)


def _file(file_id: str, path: str, size: int = 1000) -> MediaFile:
    return MediaFile(file_id=file_id, path=path, name=path.rsplit("/", 1)[-1], size=size, data_source="115")


def _owned(cloud_id: str) -> MediaProvenance:
    return MediaProvenance("115", None, f"acct:{cloud_id}", cloud_id, 7, None, "owned")


def _unverified(cloud_id: str) -> MediaProvenance:
    return MediaProvenance("115", None, None, cloud_id, 7, None, "unresolved")


def _stale_strm() -> MediaProvenance:
    return MediaProvenance("emby", "/media/gone.strm", None, None, None, "9", "shared_reference")


def _nas_local() -> MediaProvenance:
    return MediaProvenance("emby", None, None, None, None, "10", "not_applicable")


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    files: list[MediaFile],
    provenances: dict[str, MediaProvenance],
    selected: list[Any],
    remote: _Fake115,
) -> _Index:
    media_root = tmp_path / "media"
    quarantine_root = tmp_path / "quarantine"
    media_root.mkdir(exist_ok=True)
    quarantine_root.mkdir(exist_ok=True)
    index = _Index(files)
    store = CleanPlanStore(tmp_path / "dedup.db")
    quarantine = LocalQuarantine(allowed_roots=[media_root], quarantine_root=quarantine_root)
    plan_service = CleanPlanService(index=index, resolver=_Resolver(provenances), store=store, quarantine=quarantine)
    executor = CleanExecutor(store=store, remote=remote, local=quarantine, index=index)
    scanner = SimpleNamespace(get_duplicate_groups=_async_value(["group-1"]))
    batch_ops = SimpleNamespace(select_all_non_recommended=lambda groups: SimpleNamespace(selected_files=selected))
    monkeypatch.setattr("services.dedup.services.scanner.get_media_scanner", lambda: scanner)
    monkeypatch.setattr("services.dedup.services.batch_ops.get_batch_ops_service", lambda: batch_ops)
    monkeypatch.setattr("services.dedup.services.clean_plan_service.get_clean_plan_service", lambda: plan_service)
    monkeypatch.setattr("services.dedup.services.clean_executor.get_clean_executor", lambda: executor)
    return index


def _async_value(value: Any):
    async def _call(*args: Any, **kwargs: Any) -> Any:
        return value

    return _call


@pytest.mark.asyncio
async def test_scheduled_clean_skips_blocked_files_and_cleans_the_rest(monkeypatch, tmp_path: Path) -> None:
    from services.dedup.services.scheduled_clean import ScheduledCleanEntry

    owned = _file("115:a", "/电影/Dune (2021)/Dune.2021.1080p.mkv", size=4000)
    unverified = _file("115:b", "/电影/Dune (2021)/Dune.2021.720p.mkv")
    nas = _file("emby:c", "/nas/Dune (2021)/Dune.2021.mp4")
    stale = _file("emby:d", "/媒体/Dune (2021)/Dune.2021.strm")
    gone = SimpleNamespace(file_id="115:gone", path="/电影/Old/Old.2020.mkv")
    remote = _Fake115()
    index = _wire(
        monkeypatch,
        tmp_path,
        files=[owned, unverified, nas, stale],
        provenances={"115:a": _owned("41"), "115:b": _unverified("42"), "emby:c": _nas_local(), "emby:d": _stale_strm()},
        selected=[owned, unverified, nas, stale, gone],
        remote=remote,
    )

    report = await scheduler_module._default_clean_callback(task_id="scan-1", mode="trash")

    assert remote.deleted == ["41"]
    assert index.cleaned == ["115:a"]
    assert (report.selected, report.cleaned, report.cleaned_bytes, report.failed) == (5, 1, 4000, ())
    assert report.skipped == (
        ScheduledCleanEntry(file_id="115:b", name="Dune (2021)/Dune.2021.720p.mkv", reason=_OWNER_UNVERIFIED),
        ScheduledCleanEntry(file_id="emby:c", name="Dune (2021)/Dune.2021.mp4", reason=_NAS_LOCAL),
        ScheduledCleanEntry(file_id="emby:d", name="Dune (2021)/Dune.2021.strm", reason=f"{_OWNER_UNVERIFIED}；本地 .strm 文件已不存在"),
        ScheduledCleanEntry(file_id="115:gone", name="Old/Old.2020.mkv", reason="扫描结果里已没有这个文件"),
    )


@pytest.mark.asyncio
async def test_scheduled_clean_failure_keeps_the_report_of_what_was_done(monkeypatch, tmp_path: Path) -> None:
    from services.dedup.services.scheduled_clean import ScheduledCleanEntry, ScheduledCleanError

    first = _file("115:a", "/电影/A (2020)/A.2020.mkv", size=3000)
    second = _file("115:b", "/电影/B (2021)/B.2021.mkv", size=5000)
    unverified = _file("115:c", "/电影/C (2022)/C.2022.mkv")
    remote = _Fake115(fail_ids=("52",))
    _wire(
        monkeypatch,
        tmp_path,
        files=[first, second, unverified],
        provenances={"115:a": _owned("51"), "115:b": _owned("52"), "115:c": _unverified("53")},
        selected=[first, second, unverified],
        remote=remote,
    )

    with pytest.raises(ScheduledCleanError) as caught:
        await scheduler_module._default_clean_callback(task_id="scan-1", mode="trash")

    report = caught.value.report
    assert remote.deleted == ["51"]
    assert (report.selected, report.cleaned, report.cleaned_bytes) == (3, 1, 3000)
    assert report.failed == (ScheduledCleanEntry(file_id="115:b", name="B (2021)/B.2021.mkv", reason="115 接口调用失败"),)
    assert report.skipped == (ScheduledCleanEntry(file_id="115:c", name="C (2022)/C.2022.mkv", reason=_OWNER_UNVERIFIED),)
    assert str(caught.value) == "定时清理没有全部成功：网盘操作失败，2 个可清理的文件里成功 1 个"


def _report(**overrides: Any):
    from services.dedup.services.scheduled_clean import ScheduledCleanReport

    values: dict[str, Any] = {"selected": 0, "cleaned": 0, "cleaned_bytes": 0, "skipped": (), "failed": ()}
    values.update(overrides)
    return ScheduledCleanReport(**values)


async def _run_scheduler(scan: Any, clean: Any) -> tuple[list[dict[str, Any]], Any]:
    calls: list[dict[str, Any]] = []

    async def notify(*, task_id: str | None, result: str, detail: str, clean_report: Any) -> None:
        calls.append({"task_id": task_id, "result": result, "detail": detail, "clean_report": clean_report})

    scheduler = DedupScheduler(scan_callback=scan, clean_callback=clean, notify_callback=notify)
    await scheduler.update_config(ScheduleConfig(auto_clean=True))
    await scheduler._execute_scheduled_task()
    return calls, await scheduler.get_status()


async def _scan_ok(*, target: str, incremental: bool) -> str:
    return "scan-1"


@pytest.mark.asyncio
async def test_scheduler_passes_the_clean_report_to_the_notification() -> None:
    report = _report(selected=2, cleaned=2, cleaned_bytes=10)

    async def clean(*, task_id: str, mode: str):
        return report

    calls, status = await _run_scheduler(_scan_ok, clean)

    assert calls == [{"task_id": "scan-1", "result": "success", "detail": "", "clean_report": report}]
    assert (status.last_run_result, status.successful_runs) == ("success", 1)


@pytest.mark.asyncio
async def test_scheduler_failure_notification_carries_the_real_reason() -> None:
    async def clean(*, task_id: str, mode: str):
        raise RuntimeError("scheduled clean move target_dir must be a numeric cid")

    calls, status = await _run_scheduler(_scan_ok, clean)

    assert calls == [{"task_id": "scan-1", "result": "failed", "detail": "scheduled clean move target_dir must be a numeric cid", "clean_report": None}]
    assert (status.last_run_result, status.failed_runs) == ("failed", 1)


@pytest.mark.asyncio
async def test_scheduler_failure_keeps_the_partial_clean_report() -> None:
    from services.dedup.services.scheduled_clean import ScheduledCleanError

    report = _report(selected=3, cleaned=1)

    async def clean(*, task_id: str, mode: str):
        raise ScheduledCleanError("定时清理没有全部成功：网盘操作失败，2 个可清理的文件里成功 1 个", report)

    calls, _status = await _run_scheduler(_scan_ok, clean)

    assert calls == [
        {"task_id": "scan-1", "result": "failed", "detail": "定时清理没有全部成功：网盘操作失败，2 个可清理的文件里成功 1 个", "clean_report": report}
    ]


@pytest.mark.asyncio
async def test_scheduler_scan_failure_reports_why_and_never_cleans() -> None:
    async def scan(*, target: str, incremental: bool) -> str:
        raise RuntimeError("scheduled scan failed: 115 cookie expired")

    async def clean(*, task_id: str, mode: str):
        raise AssertionError("clean must not run after a failed scan")

    calls, _status = await _run_scheduler(scan, clean)

    assert calls == [{"task_id": None, "result": "failed", "detail": "scheduled scan failed: 115 cookie expired", "clean_report": None}]


def _capture(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, status: ScanTaskStatus | None, deliver: bool = True):
    notifier = DedupNotifier(config_path=str(tmp_path / "notify.json"))
    sent: list[str] = []

    async def send(message: str) -> bool:
        sent.append(message)
        return deliver

    monkeypatch.setattr(notifier, "_send_telegram", send)
    monkeypatch.setattr("services.dedup.services.notifier.get_dedup_notifier", lambda: notifier)
    scanner = SimpleNamespace(get_task_status=_async_value(status))
    monkeypatch.setattr("services.dedup.services.scanner.get_media_scanner", lambda: scanner)
    return notifier, sent


def _dune_report():
    from services.dedup.services.scheduled_clean import ScheduledCleanEntry

    return _report(
        selected=3,
        cleaned=1,
        cleaned_bytes=4000,
        skipped=(
            ScheduledCleanEntry(file_id="emby:b", name="Dune (2021)/Dune.2021.720p.strm", reason=_OWNER_UNVERIFIED),
            ScheduledCleanEntry(file_id="emby:c", name="Dune (2021)/Dune.2021.mp4", reason=_NAS_LOCAL),
        ),
    )


_DUNE_CLEAN_MESSAGE = "\n".join(
    [
        "🧹 *定时清理完成*",
        "",
        "📊 清理统计：",
        "  • 选中：3 个文件",
        "  • 已清理：1 个（3.91 KB）",
        "  • 跳过：2 个",
        "",
        "⏭️ 跳过的文件（不能安全清理，没有动）：",
        f"  • {_OWNER_UNVERIFIED}（1 个）",
        "      Dune (2021)/Dune.2021.720p.strm",
        f"  • {_NAS_LOCAL}（1 个）",
        "      Dune (2021)/Dune.2021.mp4",
        "",
        "可以在「媒体管理 → 重复清理」查看这些文件。",
    ]
)


@pytest.mark.asyncio
async def test_success_sends_the_scan_summary_and_the_clean_report(monkeypatch, tmp_path: Path) -> None:
    status = ScanTaskStatus(task_id="scan-1", status="completed", scanned_count=10, duplicate_groups=2)
    notifier, sent = _capture(monkeypatch, tmp_path, status=status)

    await scheduler_module._default_notify_callback(task_id="scan-1", result="success", detail="", clean_report=_dune_report())

    assert sent == [notifier._format_scan_message(status), _DUNE_CLEAN_MESSAGE]


@pytest.mark.asyncio
async def test_clean_report_is_sent_even_when_the_scan_status_is_gone(monkeypatch, tmp_path: Path) -> None:
    _notifier, sent = _capture(monkeypatch, tmp_path, status=None)

    await scheduler_module._default_notify_callback(task_id="scan-1", result="success", detail="", clean_report=_dune_report())

    assert sent == [_DUNE_CLEAN_MESSAGE]


@pytest.mark.asyncio
async def test_clean_report_respects_the_clean_notification_switch(monkeypatch, tmp_path: Path) -> None:
    notifier, sent = _capture(monkeypatch, tmp_path, status=None)
    await notifier.update_config(NotifyConfig(on_clean_complete=False))

    await scheduler_module._default_notify_callback(task_id="scan-1", result="success", detail="", clean_report=_dune_report())

    assert sent == []


@pytest.mark.asyncio
async def test_undelivered_clean_report_fails_the_run(monkeypatch, tmp_path: Path) -> None:
    _capture(monkeypatch, tmp_path, status=None, deliver=False)

    with pytest.raises(RuntimeError, match="clean_complete"):
        await scheduler_module._default_notify_callback(task_id="scan-1", result="success", detail="", clean_report=_dune_report())


@pytest.mark.asyncio
async def test_failure_notification_lists_what_failed_and_what_was_skipped(monkeypatch, tmp_path: Path) -> None:
    from services.dedup.services.scheduled_clean import ScheduledCleanEntry

    notifier, sent = _capture(monkeypatch, tmp_path, status=None)
    report = _report(
        selected=3,
        cleaned=1,
        cleaned_bytes=3000,
        failed=(ScheduledCleanEntry(file_id="115:b", name="B (2021)/B.2021.mkv", reason="115 接口调用失败"),),
        skipped=(ScheduledCleanEntry(file_id="115:c", name="C (2022)/C.2022.mkv", reason=_OWNER_UNVERIFIED),),
    )
    detail = "定时清理没有全部成功：网盘操作失败，2 个可清理的文件里成功 1 个"

    await scheduler_module._default_notify_callback(task_id="scan-1", result="failed", detail=detail, clean_report=report)

    expected_detail = "\n".join(
        [
            detail,
            "已清理 1 个，失败 1 个，跳过 1 个",
            "失败：",
            "  • B (2021)/B.2021.mkv：115 接口调用失败",
            f"跳过：{_OWNER_UNVERIFIED} 1 个",
        ]
    )
    assert sent == [notifier._format_error_message("dedup.schedule", expected_detail)]


@pytest.mark.asyncio
async def test_failure_without_a_clean_report_sends_the_real_reason(monkeypatch, tmp_path: Path) -> None:
    notifier, sent = _capture(monkeypatch, tmp_path, status=None)

    await scheduler_module._default_notify_callback(
        task_id=None,
        result="failed",
        detail="scheduled scan failed: 115 cookie expired",
        clean_report=None,
    )

    assert sent == [notifier._format_error_message("dedup.schedule", "scheduled scan failed: 115 cookie expired")]


def test_clean_message_title_says_when_nothing_was_cleaned() -> None:
    from services.dedup.services.scheduled_clean import ScheduledCleanEntry

    report = _report(selected=1, skipped=(ScheduledCleanEntry(file_id="emby:c", name="C/C.mp4", reason=_NAS_LOCAL),))

    message = DedupNotifier()._format_scheduled_clean_message(report)

    assert message.splitlines()[0] == "⚠️ *定时清理：没有可以清理的文件*"
    assert "  • 已清理：0 个（0 B）" in message.splitlines()


def test_clean_message_stays_short_with_hundreds_of_skipped_files() -> None:
    from services.dedup.services.scheduled_clean import ScheduledCleanEntry

    skipped = tuple(
        ScheduledCleanEntry(file_id=f"emby:{index}", name=f"目录{index}/" + "很长的文件名" * 20 + ".mkv", reason=f"原因 {index % 9}") for index in range(500)
    )

    message = DedupNotifier()._format_scheduled_clean_message(_report(selected=500, skipped=skipped))

    assert len(message) < 3500
    assert "  …另有 3 种原因，共 165 个文件" in message.splitlines()
    assert "      …还有 51 个" in message.splitlines()
    assert all(len(line) <= 80 for line in message.splitlines())


def test_failure_summary_stays_inside_the_error_notification_limit() -> None:
    from services.dedup.services.scheduled_clean import ScheduledCleanEntry, format_scheduled_clean_failure

    long_name = "很长的目录名" * 10 + "/" + "很长的文件名" * 10 + ".mkv"
    failed = tuple(ScheduledCleanEntry(file_id=f"115:{i}", name=long_name, reason="原因" * 30) for i in range(40))
    skipped = tuple(ScheduledCleanEntry(file_id=f"emby:{i}", name=long_name, reason=f"跳过原因 {i % 7}" * 5) for i in range(40))

    summary = format_scheduled_clean_failure(_report(selected=80, failed=failed, skipped=skipped))

    assert len(summary) <= 420
    assert "  …还有 37 个" in summary.splitlines()


def _codes(path: str, pattern: str) -> set[str]:
    return set(re.findall(pattern, (_REPO / path).read_text(encoding="utf-8")))


def test_every_plan_warning_code_has_a_readable_skip_reason() -> None:
    from services.dedup.services.scheduled_clean import SKIP_REASON_TEXT

    literal = r'"([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)"'
    validation = _codes("services/dedup/services/clean_plan_service.py", r'CleanPlanValidationError\("([A-Z0-9_]+)"\)')
    codes = (_codes("services/dedup/services/clean_plan_service.py", literal) - validation) | _codes(
        "services/dedup/services/local_quarantine.py", r'QuarantinePolicyError\("([A-Z0-9_]+)"\)'
    )

    assert "REMOTE_OWNERSHIP_UNVERIFIED" in codes and "QUARANTINE_CONFLICT" in codes
    assert codes - set(SKIP_REASON_TEXT) == set()


def test_every_execution_failure_code_has_a_readable_reason() -> None:
    from services.dedup.services.scheduled_clean import FAILURE_REASON_TEXT

    codes = _codes("services/dedup/services/clean_executor.py", r'mark_phase_failed\([^)]*?error_code="([A-Z0-9_]+)"')

    assert "CLOUD115_OPERATION_FAILED" in codes and "LOCAL_QUARANTINE_FAILED" in codes
    assert codes - set(FAILURE_REASON_TEXT) == set()


@pytest.mark.parametrize(
    ("code", "text"),
    [
        ("DIFFERENT_EPISODE_FROM_KEPT", "和保留的文件不是同一集，不是重复版本"),
        ("EPISODE_UNVERIFIED_AGAINST_KEPT", "认不出和保留的文件是不是同一集 / 同一段，先不清理"),
        ("SOMETHING_NEW", "不能安全清理（SOMETHING_NEW）"),
    ],
)
def test_skip_reason_explains_episode_blocks_in_chinese(code: str, text: str) -> None:
    # 剧集分组修复（#307）的清理预览会用这两个码拦下「不是同一集」的文件：定时清理的通知要写成中文原因。
    from services.dedup.services.scheduled_clean import _skip_reason

    assert _skip_reason(SimpleNamespace(warnings=(code,))) == text
