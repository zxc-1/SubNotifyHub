from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing
from tg_bot.features.rapid import callbacks, pick_jobs, service

pytestmark = pytest.mark.asyncio


def setup_function() -> None:
    pick_jobs.reset_pick_jobs()


def _mixed_listing() -> RapidShareListing:
    return RapidShareListing(
        entries=(
            RapidShareEntry(name="a.mkv", size=100, is_dir=False, ref="fa"),
            RapidShareEntry(name="b.mkv", size=200, is_dir=False, ref="fb"),
            RapidShareEntry(name="season1", size=0, is_dir=True, ref="ds"),
        ),
        total=3,
    )


def _cb(data: str) -> dict[str, Any]:
    return {
        "id": "cb-1",
        "data": data,
        "message": {"message_id": 555, "chat": {"id": 1001}},
    }


def _prefix() -> str:
    from importlib import import_module

    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)


async def _noop_schedule_for_id(_chat_id: int, _task_id: str) -> None:
    return None


async def _noop_schedule_batch(_chat_id: int, _batch_id: str, **_kwargs: Any) -> None:
    return None


def _patch_common(monkeypatch: pytest.MonkeyPatch, edits: list, sends: list) -> None:
    async def _fake_answer(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_edit(chat_id: int, message_id: int, text: str, **kwargs: Any) -> None:
        edits.append((text, kwargs.get("reply_markup")))

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        sends.append(text)

    async def _fake_probe(raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        return service.RapidProbeOutcome(ok=True, provider="quark_share", listing=_mixed_listing())

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "tg_send_message", _fake_send)
    # picker 助手通过 callbacks 命名空间引用 probe_rapid_share，需在此处打桩。
    monkeypatch.setattr(callbacks, "probe_rapid_share", _fake_probe)
    # submit_rapid_selection 在 service 内部按模块级引用 probe_rapid_share，需一并打桩。
    monkeypatch.setattr(service, "probe_rapid_share", _fake_probe)


async def test_pick_toggle_selects_file_and_rerenders(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}pick:{token}:0"))

    assert pick_jobs.get_pick_job(token).selected == {"fa"}
    assert edits  # re-rendered picker


async def test_enter_directory_pushes_breadcrumb(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}din:{token}:2"))

    job = pick_jobs.get_pick_job(token)
    assert job.cwd_ref == "ds"
    assert job.breadcrumb == [("0", "根目录")]


async def test_pcancel_deletes_job(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}pcancel:{token}"))

    assert pick_jobs.get_pick_job(token) is None


async def test_expired_token_reports_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}pick:missing-token:0"))

    assert edits
    assert "过期" in edits[0][0]


async def test_dall_quark_directory_routes_through_bridge_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    # 夸克/UC 的目录 ref 是 fid：整目录不再诚实拦下，而是走 submit_selection（bridge 内部
    # save_selection 递归展开成文件后逐个建任务），真正把整目录传过去。
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)  # _mixed_listing 的目录 ref="ds"

    called = {"directory": False}
    selected_refs: list[str] = []

    class FakeLister:
        def detect(self, _url: str, _pw: str | None):
            return SimpleNamespace(provider="quark_share", share_id="q")

        def is_native(self, _detected: Any) -> bool:
            return False

        def is_bridge(self, _detected: Any) -> bool:
            return True

        def is_dynamic(self, _detected: Any) -> bool:
            return False

    class FakeFacade:
        share_lister = FakeLister()

        async def submit_openlist_directory(self, **_kwargs: Any):
            called["directory"] = True
            return SimpleNamespace(batch_id="batch-1")

        async def submit_selection(self, *, refs: list[str], **_kwargs: Any):
            selected_refs.extend(refs)
            return [SimpleNamespace(task_id=f"task-{i}", status="pending") for i, _ in enumerate(refs)]

    monkeypatch.setattr(service, "get_rapid_facade", lambda: FakeFacade())
    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _noop_schedule_for_id)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dall:{token}:2"))

    # 整目录不走 openlist_directory（那要挂载路径），而是把目录 fid 交给 submit_selection 展开
    assert called["directory"] is False
    assert selected_refs == ["ds"]
    assert any("已提交所选" in s for s in sends)


async def test_go_quark_files_route_through_bridge_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    # 夸克/UC 逐文件挑选：选中 fid 交给 submit_selection（bridge 转存到临时挂载后逐个建任务），
    # 不再诚实拦下「暂不支持只传勾选」。
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)

    selected_refs: list[str] = []

    class FakeLister:
        def detect(self, _url: str, _pw: str | None):
            return SimpleNamespace(provider="quark_share", share_id="q")

        def is_native(self, _detected: Any) -> bool:
            return False

        def is_bridge(self, _detected: Any) -> bool:
            return True

        def is_dynamic(self, _detected: Any) -> bool:
            return False

    class FakeFacade:
        share_lister = FakeLister()

        async def submit_selection(self, *, refs: list[str], **_kwargs: Any):
            selected_refs.extend(refs)
            return [SimpleNamespace(task_id=f"task-{i}", status="pending") for i, _ in enumerate(refs)]

    monkeypatch.setattr(service, "get_rapid_facade", lambda: FakeFacade())
    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _noop_schedule_for_id)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)
    pick_jobs.toggle_selection(token, "fa")
    pick_jobs.toggle_selection(token, "fb")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}go:{token}"))

    assert sorted(selected_refs) == ["fa", "fb"]
    assert pick_jobs.get_pick_job(token) is None
    assert any("已提交所选 2 个文件" in s for s in sends)


async def test_dall_submits_directory_for_path_ref_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    # dynamic 来源（百度/123 等）目录 ref 是挂载路径（"/" 开头）→ 整目录批量可用。
    edits: list = []
    sends: list = []

    async def _fake_answer(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_edit(chat_id: int, message_id: int, text: str, **kwargs: Any) -> None:
        edits.append((text, kwargs.get("reply_markup")))

    async def _fake_send(chat_id: int, text: str, **_kwargs: Any) -> None:
        sends.append(text)

    async def _fake_probe(raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        listing = RapidShareListing(
            entries=(RapidShareEntry(name="season1", size=0, is_dir=True, ref="/mount/season1"),),
            total=1,
        )
        return service.RapidProbeOutcome(ok=True, provider="baidu_share", listing=listing)

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "tg_send_message", _fake_send)
    monkeypatch.setattr(callbacks, "probe_rapid_share", _fake_probe)
    monkeypatch.setattr(service, "probe_rapid_share", _fake_probe)

    called = {"path": None}

    class FakeFacade:
        async def submit_openlist_directory(self, *, path: str, **_kwargs: Any):
            called["path"] = path
            return SimpleNamespace(batch_id="batch-1")

    monkeypatch.setattr(service, "get_rapid_facade", lambda: FakeFacade())
    monkeypatch.setattr(service, "schedule_rapid_batch_terminal_notification", _noop_schedule_batch)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.baidu.com/s/x", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dall:{token}:0"))

    assert called["path"] == "/mount/season1"
    assert pick_jobs.get_pick_job(token) is None
    assert any("批量秒传" in s for s in sends)


def _dynamic_listing() -> RapidShareListing:
    # dynamic 来源：ref 是挂载内 OpenList 绝对路径，可逐文件 submit_openlist_path。
    return RapidShareListing(
        entries=(
            RapidShareEntry(name="a.mkv", size=100, is_dir=False, ref="/mount/a.mkv"),
            RapidShareEntry(name="b.mkv", size=200, is_dir=False, ref="/mount/b.mkv"),
        ),
        total=2,
    )


async def test_go_submits_selected_dynamic_files_per_path(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []

    async def _fake_answer(*_a: Any, **_k: Any) -> None:
        return None

    async def _fake_edit(_c: int, _m: int, text: str, **kwargs: Any) -> None:
        edits.append((text, kwargs.get("reply_markup")))

    async def _fake_send(_c: int, text: str, **_k: Any) -> None:
        sends.append(text)

    async def _fake_probe(_raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        return service.RapidProbeOutcome(ok=True, provider="123_share", listing=_dynamic_listing())

    async def _fake_schedule_for_id(_chat_id: int, _task_id: str) -> None:
        return None

    submitted_refs: list[str] = []

    class FakeLister:
        def detect(self, _url: str, _pw: str | None):
            return SimpleNamespace(provider="123_share", share_id="pan123")

        def is_dynamic(self, _detected: Any) -> bool:
            return True

    class FakeFacade:
        share_lister = FakeLister()

        async def submit_selection(self, *, raw_url: str, password: str | None, refs: list[str], target_cid: str, target_type: str, options: Any):
            submitted_refs.extend(refs)
            return [SimpleNamespace(task_id=f"task-{i}", status="pending") for i, _ in enumerate(refs)]

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "tg_send_message", _fake_send)
    monkeypatch.setattr(callbacks, "probe_rapid_share", _fake_probe)
    monkeypatch.setattr(service, "probe_rapid_share", _fake_probe)
    monkeypatch.setattr(service, "get_rapid_facade", lambda: FakeFacade())
    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _fake_schedule_for_id)

    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://www.123pan.com/s/pan123", password=None)
    pick_jobs.toggle_selection(token, "/mount/a.mkv")
    pick_jobs.toggle_selection(token, "/mount/b.mkv")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}go:{token}"))

    assert sorted(submitted_refs) == ["/mount/a.mkv", "/mount/b.mkv"]
    assert pick_jobs.get_pick_job(token) is None  # 提交后清理 job
    assert any("已提交所选 2 个文件" in s for s in sends)
