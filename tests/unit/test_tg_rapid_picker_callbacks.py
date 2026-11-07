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


async def _noop_schedule_for_id(_chat_id: int, _task_id: str, **_kwargs: Any) -> None:
    return None


async def _noop_schedule_batch(_chat_id: int, _batch_id: str, **_kwargs: Any) -> None:
    return None


async def _noop_schedule_multi(_chat_id: int, _task_ids: list[str], **_kwargs: Any) -> None:
    return None


def _patch_common(monkeypatch: pytest.MonkeyPatch, edits: list, sends: list) -> None:
    async def _fake_answer(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_edit(chat_id: int, message_id: int, text: str, **kwargs: Any) -> bool:
        edits.append((text, kwargs.get("reply_markup")))
        return True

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


async def test_file_selection_keeps_picker_target_override(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)
    calls: list[dict[str, Any]] = []

    class Facade:
        share_lister = SimpleNamespace(detect=lambda url, password: object(), is_native=lambda detected: True)

        async def submit_selection(self, **kwargs: Any):
            calls.append(kwargs)
            return [SimpleNamespace(task_id="target-task", status="pending")]

    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _noop_schedule_for_id)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)
    job = pick_jobs.get_pick_job(token)
    job.target_cid_override = "3547616818325620298"
    pick_jobs.toggle_selection(token, "fa")
    await service.submit_rapid_selection(token, facade=Facade())

    assert calls[0]["target_cid"] == "3547616818325620298"


async def test_directory_preview_and_confirmation_keep_picker_target(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)
    calls: list[dict[str, Any]] = []

    class Facade:
        share_lister = SimpleNamespace(detect=lambda url, password: object(), is_native=lambda detected: True)

        async def preview_selection(self, **kwargs: Any):
            return SimpleNamespace(file_count=2, total_bytes=300, truncated=False)

        async def submit_directory(self, **kwargs: Any):
            calls.append(kwargs)
            return SimpleNamespace(batch_id="target-batch")

    monkeypatch.setattr(service, "schedule_rapid_batch_terminal_notification", _noop_schedule_batch)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)
    job = pick_jobs.get_pick_job(token)
    job.target_cid_override = "3547616818325620298"
    facade = Facade()
    prompt, keyboard = await service.preview_or_submit_rapid_directory(token, 2, facade=facade)
    assert "3547616818325620298" in prompt
    assert keyboard
    await service.submit_confirmed_rapid_directory(token, facade=facade)
    assert calls[0]["target_cid"] == "3547616818325620298"


def _bridge_facade(
    called: dict,
    selected_refs: list[str],
    *,
    preview: tuple[int, int] = (11, 3 * 1024 * 1024 * 1024),
    provider: str = "quark_share",
):
    class FakeLister:
        def detect(self, _url: str, _pw: str | None):
            return SimpleNamespace(provider=provider, share_id="share-id")

        def is_bridge(self, _detected: Any) -> bool:
            return True

        def is_dynamic(self, _detected: Any) -> bool:
            return False

    class FakeFacade:
        share_lister = FakeLister()

        async def preview_bridge_selection(self, *, raw_url: str, password: str | None, refs: list[str]):
            called["preview_refs"] = list(refs)
            return preview

        async def submit_openlist_directory(self, **_kwargs: Any):
            called["directory"] = True
            return SimpleNamespace(batch_id="batch-1")

        async def submit_selection(self, *, refs: list[str], **_kwargs: Any):
            selected_refs.extend(refs)
            return [SimpleNamespace(task_id=f"task-{i}", status="pending") for i, _ in enumerate(refs)]

    return FakeFacade()


async def test_dall_quark_directory_previews_before_submit(monkeypatch: pytest.MonkeyPatch) -> None:
    # 夸克/UC 目录「整传」不再盲提交：先只读递归展开，编辑出「展开后 N 个文件」+ 确认键盘，
    # 此刻不调用 submit_selection，等用户点确认。
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)  # _mixed_listing 的目录 ref="ds"

    called = {"directory": False}
    selected_refs: list[str] = []
    monkeypatch.setattr(service, "get_rapid_facade", lambda: _bridge_facade(called, selected_refs))
    monkeypatch.setattr(service, "schedule_rapid_multi_task_terminal_notification", _noop_schedule_multi)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dall:{token}:2"))

    # 只预览、不提交：展开数交给用户确认。
    assert called["preview_refs"] == ["ds"]
    assert selected_refs == []
    assert called["directory"] is False
    assert edits  # 确认提示编辑进原消息
    prompt_text, prompt_kb = edits[-1]
    assert "整传确认" in prompt_text
    assert "11 个文件" in prompt_text
    # 确认键盘带 dcfm/dcxl，pick job 仍在（记住待确认目录）。
    assert "dcfm" in str(prompt_kb)
    job = pick_jobs.get_pick_job(token)
    assert job is not None
    assert job.pending_dir_ref == "ds"


@pytest.mark.parametrize(
    ("provider", "url"),
    [
        ("quark_share", "https://pan.quark.cn/s/q"),
        ("uc_share", "https://drive.uc.cn/s/u"),
    ],
)
async def test_dcfm_confirms_bridge_directory_and_submits(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    url: str,
) -> None:
    # 用户点「确认整传」→ 把待确认目录 ref 交给 submit_selection 真正提交，随后清理 pick job。
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)

    called = {"directory": False}
    selected_refs: list[str] = []
    monkeypatch.setattr(service, "get_rapid_facade", lambda: _bridge_facade(called, selected_refs, provider=provider))
    monkeypatch.setattr(service, "schedule_rapid_multi_task_terminal_notification", _noop_schedule_multi)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url=url, password=None)
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dcfm:{token}"))

    assert selected_refs == ["ds"]
    assert pick_jobs.get_pick_job(token) is None
    # 结果写进确认提示那条消息（成功失败都是真实结果），不再先写「✅ 已确认整传」再另发一条
    assert any("已提交所选" in text for text, _kb in edits)
    assert sends == []


async def test_guangya_probe_preserves_password_and_directory_ref() -> None:
    calls: list[dict[str, str | None]] = []

    class FakeFacade:
        async def probe_share(self, **kwargs: Any) -> RapidShareListing:
            calls.append(kwargs)
            return _mixed_listing()

    outcome = await service.probe_rapid_share(
        "https://www.guangyapan.com/s/gy-share",
        facade=FakeFacade(),
        password="gy-pw",
        cid="/mount/Season",
    )

    assert outcome.ok is True
    assert outcome.provider == "guangya_share"
    assert outcome.listing == _mixed_listing()
    assert calls == [
        {
            "raw_url": "https://www.guangyapan.com/s/gy-share",
            "password": "gy-pw",
            "cid": "/mount/Season",
        }
    ]


async def test_guangya_picker_drills_into_dynamic_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    probe_cids: list[str] = []

    async def _fake_answer(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_edit(_chat_id: int, _message_id: int, text: str, **kwargs: Any) -> bool:
        edits.append((text, kwargs.get("reply_markup")))
        return True

    async def _fake_probe(_raw_url: str, *, cid: str = "0", **_kwargs: Any) -> service.RapidProbeOutcome:
        probe_cids.append(cid)
        listing = RapidShareListing(
            entries=(RapidShareEntry(name="Season", size=0, is_dir=True, ref="/mount/Season"),),
            total=1,
        )
        if cid == "/mount/Season":
            listing = RapidShareListing(
                entries=(RapidShareEntry(name="Movie.mkv", size=100, is_dir=False, ref="/mount/Season/Movie.mkv"),),
                total=1,
            )
        return service.RapidProbeOutcome(ok=True, provider="guangya_share", listing=listing)

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "probe_rapid_share", _fake_probe)
    token = pick_jobs.create_pick_job(
        chat_id=1001,
        user_id=2002,
        url="https://www.guangyapan.com/s/gy-share",
        password="gy-pw",
    )

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}din:{token}:0"))

    job = pick_jobs.get_pick_job(token)
    assert job is not None
    assert job.cwd_ref == "/mount/Season"
    assert job.breadcrumb == [("0", "根目录")]
    assert probe_cids == ["0", "/mount/Season"]
    assert edits


async def test_guangya_picker_submits_one_selected_file(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    submissions: list[dict[str, Any]] = []
    scheduled: list[tuple[int, str, str | None]] = []

    async def _fake_answer(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_edit(_chat_id: int, _message_id: int, text: str, **kwargs: Any) -> bool:
        edits.append((text, kwargs.get("reply_markup")))
        return True

    async def _fake_schedule(chat_id: int, task_id: str, **kwargs: Any) -> None:
        scheduled.append((chat_id, task_id, kwargs.get("provider")))

    class FakeLister:
        def detect(self, _url: str, _password: str | None) -> SimpleNamespace:
            return SimpleNamespace(provider="guangya_share", share_id="gy-share")

        def is_dynamic(self, _detected: Any) -> bool:
            return True

    class FakeFacade:
        share_lister = FakeLister()

        async def submit_selection(self, **kwargs: Any) -> list[SimpleNamespace]:
            submissions.append(kwargs)
            return [SimpleNamespace(task_id="task-gy", status="pending")]

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(service, "get_rapid_facade", lambda: FakeFacade())
    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _fake_schedule)
    token = pick_jobs.create_pick_job(
        chat_id=1001,
        user_id=2002,
        url="https://www.guangyapan.com/s/gy-share",
        password="gy-pw",
    )
    pick_jobs.toggle_selection(token, "/mount/Season/Movie.mkv")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}go:{token}"))

    assert submissions == [
        {
            "raw_url": "https://www.guangyapan.com/s/gy-share",
            "password": "gy-pw",
            "refs": ["/mount/Season/Movie.mkv"],
            "target_cid": "0",
            "target_type": "115_normal",
        }
    ]
    assert scheduled == [(1001, "task-gy", "guangya_share")]
    assert pick_jobs.get_pick_job(token) is None
    assert any("已提交所选 1 个文件" in text for text, _keyboard in edits)


async def test_dcxl_cancels_pending_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)

    called = {"directory": False}
    selected_refs: list[str] = []
    monkeypatch.setattr(service, "get_rapid_facade", lambda: _bridge_facade(called, selected_refs))
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dcxl:{token}"))

    assert selected_refs == []
    job = pick_jobs.get_pick_job(token)
    assert job is not None
    assert job.pending_dir_ref is None
    # 回到选择清单：清单文字和按钮都在，不再只剩「❌ 已取消整传。」
    assert edits == [(callbacks.build_picker_text(job, _mixed_listing()), callbacks.build_picker_keyboard(job, _mixed_listing()))]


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
    monkeypatch.setattr(service, "schedule_rapid_multi_task_terminal_notification", _noop_schedule_multi)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)
    pick_jobs.toggle_selection(token, "fa")
    pick_jobs.toggle_selection(token, "fb")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}go:{token}"))

    assert sorted(selected_refs) == ["fa", "fb"]
    assert pick_jobs.get_pick_job(token) is None
    assert any("已提交所选 2 个文件" in text for text, _keyboard in edits)
    assert sends == []


async def test_go_failure_replaces_picker_with_failure_without_false_success(monkeypatch: pytest.MonkeyPatch) -> None:
    edits: list = []
    sends: list = []
    _patch_common(monkeypatch, edits, sends)

    failure = "❌ 秒传所选文件失败\n错误码：QUARK_SHARE_RESPONSE_INVALID\n原因：同名冲突"

    async def _failed_submit(_token: str, *, dir_index: int | None = None) -> str:
        assert dir_index is None
        return failure

    monkeypatch.setattr(service, "submit_rapid_selection", _failed_submit)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.quark.cn/s/q", password=None)
    pick_jobs.toggle_selection(token, "fa")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}go:{token}"))

    assert edits == [(failure, None)]
    assert sends == []
    assert pick_jobs.get_pick_job(token) is None


async def test_dall_submits_directory_for_path_ref_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    # dynamic 来源（百度/123 等）目录 ref 是挂载路径（"/" 开头）→ 整目录批量可用。
    edits: list = []
    sends: list = []

    async def _fake_answer(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fake_edit(chat_id: int, message_id: int, text: str, **kwargs: Any) -> bool:
        edits.append((text, kwargs.get("reply_markup")))
        return True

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
        async def submit_dynamic_directory(self, *, path: str, **_kwargs: Any):
            called["path"] = path
            return SimpleNamespace(batch_id="batch-1")

    monkeypatch.setattr(service, "get_rapid_facade", lambda: FakeFacade())
    monkeypatch.setattr(service, "schedule_rapid_batch_terminal_notification", _noop_schedule_batch)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.baidu.com/s/x", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dall:{token}:0"))

    assert called["path"] == "/mount/season1"
    assert pick_jobs.get_pick_job(token) is None
    assert any("批量秒传" in text for text, _kb in edits)
    assert sends == []


def _dynamic_dir_facade(
    called: dict,
    *,
    preview: tuple[int, int, bool] = (7, 5 * 1024 * 1024 * 1024, False),
    provider: str = "baidu_share",
):
    class FakeLister:
        def detect(self, _url: str, _pw: str | None):
            return SimpleNamespace(provider=provider, share_id="x")

        def is_bridge(self, _detected: Any) -> bool:
            return False

        def is_dynamic(self, _detected: Any) -> bool:
            return True

    class FakeFacade:
        share_lister = FakeLister()

        async def preview_dynamic_directory(self, *, raw_url: str, password: str | None, path: str):
            called["preview_path"] = path
            return preview

        async def submit_dynamic_directory(self, *, path: str, **kwargs: Any):
            called["submit_path"] = path
            called["submission"] = {"path": path, **kwargs}
            return SimpleNamespace(batch_id="batch-9")

    return FakeFacade()


async def test_dall_dynamic_directory_previews_before_submit(monkeypatch: pytest.MonkeyPatch) -> None:
    # dynamic（百度/123 等）目录整传也先只读递归预览，弹确认键盘，暂不建批任务。
    edits: list = []
    sends: list = []

    async def _fake_answer(*_a: Any, **_k: Any) -> None:
        return None

    async def _fake_edit(_c: int, _m: int, text: str, **kwargs: Any) -> bool:
        edits.append((text, kwargs.get("reply_markup")))
        return True

    async def _fake_send(_c: int, text: str, **_k: Any) -> None:
        sends.append(text)

    async def _fake_probe(_raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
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

    called: dict = {}
    monkeypatch.setattr(service, "get_rapid_facade", lambda: _dynamic_dir_facade(called))
    monkeypatch.setattr(service, "schedule_rapid_batch_terminal_notification", _noop_schedule_batch)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://pan.baidu.com/s/x", password=None)

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dall:{token}:0"))

    # 只预览、不建批任务；确认键盘编辑进原消息，pick job 记住待确认目录。
    assert called["preview_path"] == "/mount/season1"
    assert "submit_path" not in called
    prompt_text, prompt_kb = edits[-1]
    assert "整传确认" in prompt_text
    assert "7 个文件" in prompt_text
    assert "dcfm" in str(prompt_kb)
    job = pick_jobs.get_pick_job(token)
    assert job is not None
    assert job.pending_dir_ref == "/mount/season1"


@pytest.mark.parametrize(
    ("provider", "url", "password"),
    [
        ("baidu_share", "https://pan.baidu.com/s/x", "bd-pw"),
        ("189_share", "https://cloud.189.cn/t/share?code=x", "189-pw"),
        ("thunder_share", "https://pan.xunlei.com/s/x", "xl-pw"),
        ("guangya_share", "https://www.guangyapan.com/s/x", "gy-pw"),
    ],
)
async def test_dcfm_routes_dynamic_providers_through_managed_directory_submit(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    url: str,
    password: str,
) -> None:
    # 确认后 dynamic 走 submit_dynamic_directory 建受管批任务（batch watcher），非逐文件聚合。
    edits: list = []
    sends: list = []

    async def _fake_answer(*_a: Any, **_k: Any) -> None:
        return None

    async def _fake_edit(_c: int, _m: int, text: str, **kwargs: Any) -> bool:
        edits.append((text, kwargs.get("reply_markup")))
        return True

    async def _fake_send(_c: int, text: str, **_k: Any) -> None:
        sends.append(text)

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "tg_send_message", _fake_send)

    called: dict = {}
    monkeypatch.setattr(service, "get_rapid_facade", lambda: _dynamic_dir_facade(called, provider=provider))
    monkeypatch.setattr(service, "schedule_rapid_batch_terminal_notification", _noop_schedule_batch)
    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url=url, password=password)
    pick_jobs.set_pending_dir(token, "/mount/season1", label="season1")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}dcfm:{token}"))

    assert called["submit_path"] == "/mount/season1"
    assert called["submission"] == {
        "raw_url": url,
        "password": password,
        "path": "/mount/season1",
        "target_cid": "0",
        "target_type": "115_normal",
        "options": service.RapidBatchOptions(recursive=True),
    }
    assert pick_jobs.get_pick_job(token) is None
    assert any("批量秒传" in text for text, _kb in edits)
    assert sends == []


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

    async def _fake_edit(_c: int, _m: int, text: str, **kwargs: Any) -> bool:
        edits.append((text, kwargs.get("reply_markup")))
        return True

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

        async def submit_selection(self, *, raw_url: str, password: str | None, refs: list[str], target_cid: str, target_type: str):
            submitted_refs.extend(refs)
            return [SimpleNamespace(task_id=f"task-{i}", status="pending") for i, _ in enumerate(refs)]

    monkeypatch.setattr(callbacks, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(callbacks, "tg_send_message", _fake_send)
    monkeypatch.setattr(callbacks, "probe_rapid_share", _fake_probe)
    monkeypatch.setattr(service, "probe_rapid_share", _fake_probe)
    monkeypatch.setattr(service, "get_rapid_facade", lambda: FakeFacade())
    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _fake_schedule_for_id)

    async def _fake_schedule_multi(_chat_id: int, _task_ids: list[str], **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(service, "schedule_rapid_multi_task_terminal_notification", _fake_schedule_multi)

    token = pick_jobs.create_pick_job(chat_id=1001, user_id=2002, url="https://www.123pan.com/s/pan123", password=None)
    pick_jobs.toggle_selection(token, "/mount/a.mkv")
    pick_jobs.toggle_selection(token, "/mount/b.mkv")

    await callbacks.process_rapid_callback(_cb(f"{_prefix()}go:{token}"))

    assert sorted(submitted_refs) == ["/mount/a.mkv", "/mount/b.mkv"]
    assert pick_jobs.get_pick_job(token) is None  # 提交后清理 job
    assert any("已提交所选 2 个文件" in text for text, _keyboard in edits)
    assert sends == []
