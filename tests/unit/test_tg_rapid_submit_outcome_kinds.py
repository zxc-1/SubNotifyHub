"""秒传提交结果分两类：提交前就拦下的提示（RapidNotice，选择清单留着接着选）和交给网盘以后的结果（普通 str，结束会话）。

逐个分支调用真实的 service 函数，只替换网盘 facade、分享探测和结果通知。分错类的后果：提示被当成结果，会白白结束会话；
结果被当成提示，会放开会话，再点一下就把同一批文件再交一次。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing
from tg_bot.features.rapid import pick_jobs, service

pytestmark = pytest.mark.asyncio


def setup_function() -> None:
    pick_jobs.reset_pick_jobs()


class _Lister:
    def __init__(self, kind: str) -> None:
        self.kind = kind

    def detect(self, _url: str, _password: str | None) -> SimpleNamespace:
        return SimpleNamespace(provider="synthetic")

    def is_native(self, _detected: Any) -> bool:
        return self.kind == "native"

    def is_bridge(self, _detected: Any) -> bool:
        return self.kind == "bridge"

    def is_dynamic(self, _detected: Any) -> bool:
        return self.kind == "dynamic"


class _Facade:
    """fail：None 正常；"error" 抛 NetdiskRapidError；"crash" 抛普通异常。count：预览展开出的文件数。"""

    def __init__(self, kind: str, fail: str | None, count: int) -> None:
        self.share_lister = None if kind == "unknown" else _Lister(kind)
        self.fail = fail
        self.count = count

    def _maybe_fail(self) -> None:
        if self.fail == "error":
            raise NetdiskRapidError("SYNTHETIC_CODE", "synthetic error")
        if self.fail == "crash":
            raise RuntimeError("synthetic crash")

    async def submit_selection(self, **_kwargs: Any) -> list[SimpleNamespace]:
        self._maybe_fail()
        return [SimpleNamespace(task_id="task-1")]

    async def submit_directory(self, **_kwargs: Any) -> SimpleNamespace:
        self._maybe_fail()
        return SimpleNamespace(batch_id="batch-1")

    async def submit_dynamic_directory(self, **_kwargs: Any) -> SimpleNamespace:
        self._maybe_fail()
        return SimpleNamespace(batch_id="batch-1")

    async def preview_selection(self, **_kwargs: Any) -> SimpleNamespace:
        self._maybe_fail()
        return SimpleNamespace(file_count=self.count, total_bytes=self.count * 100, truncated=False)

    async def preview_bridge_selection(self, **_kwargs: Any) -> tuple[int, int]:
        self._maybe_fail()
        return self.count, self.count * 100

    async def preview_dynamic_directory(self, **_kwargs: Any) -> tuple[int, int, bool]:
        self._maybe_fail()
        return self.count, self.count * 100, False


async def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


class _Case(NamedTuple):
    call: str  # select / select_dir / preview / confirm
    job: str  # missing / empty / selected / pending
    kind: str  # native / bridge / dynamic / unknown；"absent" = 没有 facade（运行时没就绪）
    fail: str | None = None
    count: int = 3
    dir_ref: str = "fid-dir"
    index: int = 0
    notice: bool = True
    fragment: str = ""


_CASES = {
    "select-expired": _Case("select", "missing", "bridge", fragment="选择会话已过期"),
    "select-runtime-absent": _Case("select", "selected", "absent", fragment="秒传运行时未就绪"),
    "select-empty": _Case("select", "empty", "bridge", fragment="尚未选择任何文件"),
    "select-unknown-fid": _Case("select", "selected", "unknown", fragment="暂不支持只传勾选"),
    "select-bridge-error": _Case("select", "selected", "bridge", fail="error", notice=False, fragment="SYNTHETIC_CODE"),
    "select-bridge-crash": _Case("select", "selected", "bridge", fail="crash", notice=False, fragment="synthetic crash"),
    "select-ok": _Case("select", "selected", "bridge", notice=False, fragment="已提交所选 1 个文件"),
    "select-dir-native-ok": _Case("select_dir", "selected", "native", notice=False, fragment="已创建整目录传输"),
    "select-dir-invalid": _Case("select_dir", "selected", "bridge", index=5, fragment="目录已失效"),
    "select-dir-unknown-fid": _Case("select_dir", "selected", "unknown", fragment="暂不支持整目录秒传"),
    "select-dir-dynamic-crash": _Case("select_dir", "selected", "dynamic", fail="crash", dir_ref="/mount/s1", notice=False, fragment="整目录秒传创建失败"),
    "select-dir-native-error": _Case("select_dir", "selected", "native", fail="error", notice=False, fragment="整目录传输创建失败"),
    "preview-expired": _Case("preview", "missing", "bridge", fragment="选择会话已过期"),
    "preview-runtime-absent": _Case("preview", "empty", "absent", fragment="秒传运行时未就绪"),
    "preview-invalid": _Case("preview", "empty", "bridge", index=5, fragment="目录已失效"),
    "preview-native-error": _Case("preview", "empty", "native", fail="error", fragment="整传预览失败"),
    "preview-native-empty": _Case("preview", "empty", "native", count=0, fragment="没有可传输的文件"),
    "preview-bridge-error": _Case("preview", "empty", "bridge", fail="error", fragment="SYNTHETIC_CODE"),
    "preview-bridge-crash": _Case("preview", "empty", "bridge", fail="crash", fragment="synthetic crash"),
    "preview-bridge-empty": _Case("preview", "empty", "bridge", count=0, fragment="没有可秒传的文件"),
    "preview-dynamic-error": _Case("preview", "empty", "dynamic", fail="error", dir_ref="/mount/s1", fragment="SYNTHETIC_CODE"),
    "preview-dynamic-crash": _Case("preview", "empty", "dynamic", fail="crash", dir_ref="/mount/s1", fragment="synthetic crash"),
    "preview-dynamic-empty": _Case("preview", "empty", "dynamic", count=0, dir_ref="/mount/s1", fragment="没有可秒传的文件"),
    "preview-unknown-fid": _Case("preview", "empty", "unknown", fragment="暂不支持整目录秒传"),
    "preview-unknown-mount-crash": _Case("preview", "empty", "unknown", fail="crash", dir_ref="/mount/s1", notice=False, fragment="整目录秒传创建失败"),
    "confirm-expired": _Case("confirm", "missing", "bridge", fragment="选择会话已过期"),
    "confirm-no-pending": _Case("confirm", "empty", "bridge", fragment="没有待确认的整传目录"),
    "confirm-runtime-absent": _Case("confirm", "pending", "absent", fragment="秒传运行时未就绪"),
    "confirm-native-error": _Case("confirm", "pending", "native", fail="error", notice=False, fragment="整目录传输创建失败"),
    "confirm-dynamic-error": _Case("confirm", "pending", "dynamic", fail="error", dir_ref="/mount/s1", notice=False, fragment="整目录秒传创建失败"),
    "confirm-bridge-crash": _Case("confirm", "pending", "bridge", fail="crash", notice=False, fragment="秒传所选文件失败"),
    "confirm-bridge-ok": _Case("confirm", "pending", "bridge", notice=False, fragment="已提交所选 1 个文件"),
    "confirm-dynamic-ok": _Case("confirm", "pending", "dynamic", dir_ref="/mount/s1", notice=False, fragment="已创建整目录批量秒传"),
    "confirm-native-ok": _Case("confirm", "pending", "native", notice=False, fragment="已创建整目录传输"),
}


_SCHEDULERS = (
    "schedule_rapid_task_terminal_notification_for_id",
    "schedule_rapid_multi_task_terminal_notification",
    "schedule_rapid_batch_terminal_notification",
)


def _setup(monkeypatch: pytest.MonkeyPatch, case: _Case) -> tuple[str, Any]:
    async def _probe(_raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        listing = RapidShareListing(entries=(RapidShareEntry(name="season1", size=0, is_dir=True, ref=case.dir_ref),), total=1)
        return service.RapidProbeOutcome(ok=True, provider="quark_share", listing=listing)

    monkeypatch.setattr(service, "probe_rapid_share", _probe)
    for name in _SCHEDULERS:
        monkeypatch.setattr(service, name, _noop)
    monkeypatch.setattr(service, "get_rapid_facade", lambda: None)
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="https://pan.quark.cn/s/q", password=None)
    if case.job == "missing":
        pick_jobs.delete_pick_job(token)
    elif case.job == "selected":
        pick_jobs.toggle_selection(token, "fid-1")
    elif case.job == "pending":
        pick_jobs.set_pending_dir(token, case.dir_ref, label="season1")
    facade = None if case.kind == "absent" else _Facade(case.kind, case.fail, case.count)
    return token, facade


async def _call(case: _Case, token: str, facade: Any) -> Any:
    if case.call == "select":
        return await service.submit_rapid_selection(token, facade=facade)
    if case.call == "select_dir":
        return await service.submit_rapid_selection(token, dir_index=case.index, facade=facade)
    if case.call == "preview":
        text, keyboard = await service.preview_or_submit_rapid_directory(token, case.index, facade=facade)
        assert keyboard is None
        return text
    return await service.submit_confirmed_rapid_directory(token, facade=facade)


@pytest.mark.parametrize("case", list(_CASES.values()), ids=list(_CASES))
async def test_outcome_kind(monkeypatch: pytest.MonkeyPatch, case: _Case) -> None:
    token, facade = _setup(monkeypatch, case)

    outcome = await _call(case, token, facade)

    assert case.fragment in outcome
    assert isinstance(outcome, service.RapidNotice) is case.notice
