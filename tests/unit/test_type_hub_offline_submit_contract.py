from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.unit.test_type_hub_usecase_live_prefix_pr85 import _load_type_hub_usecase_with_fake_prefix_modules


class _Task:
    def cancel(self) -> None:
        return None


class _Stop:
    def set(self) -> None:
        return None


class _FakeProgress:
    def __init__(self, *, message_id: int, seen: list[tuple[str, object]]) -> None:
        self.message_id = message_id
        self._seen = seen

    async def step(self, *args, **kwargs) -> None:
        self._seen.append(("step", (args, kwargs)))

    async def done_ok(self, *args, **kwargs) -> None:
        self._seen.append(("done_ok", args[0] if args else None))

    async def done_fail(self, *args, **kwargs) -> None:
        self._seen.append(("done_fail", args[0] if args else None))

    def start_heartbeat(self, *, hint: str):
        self._seen.append(("heartbeat", hint))
        return _Task(), _Stop()


def _make_logger(seen: list[tuple[str, object]]) -> SimpleNamespace:
    return SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: seen.append(("ok", args[0] if args else None)),
        warn=lambda *args, **kwargs: seen.append(("warn", args[0] if args else None)),
        fail=lambda *args, **kwargs: seen.append(("fail", args[0] if args else None)),
        info=lambda *args, **kwargs: seen.append(("info", args[0] if args else None)),
    )


@pytest.mark.asyncio
async def test_type_hub_offline_flow_keeps_progress_message_when_submit_is_non_terminal(monkeypatch) -> None:
    usecase, _prefixes, _answers, _sent, _cleared, _edited, _popped, _sessions = _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _offline_submit(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        return {
            "job_id": "job-1",
            "error_code": None,
            "messages": [],
            "processing_message_id": 88,
            "terminal": False,
        }

    monkeypatch.setattr(usecase, "run_cloud115_offline_submit", _offline_submit)
    usecase.biz = _make_logger(seen)

    await usecase._run_action_job(
        action="offline",
        pm=_FakeProgress(message_id=88, seen=seen),
        chat_id=1,
        user_id=2,
        chat_type="private",
        share_urls=[],
        offline_urls=["magnet:?xt=urn:btih:abc"],
        hdhive_urls=[],
        wp_path_id=None,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        job_id="job-1",
        tok="tok-1",
    )

    assert ("done_ok", "离线提交流程已结束（如上方显示了提交回执，则以回执为准）。") not in seen
    assert ("ok", "✅ [类型汇总]离线后台任务已完成") not in seen
    assert ("info", "ℹ️ [类型汇总]离线提交流程已转入用户后续操作：当前等待目录选择，不追加完成提示。") in seen


@pytest.mark.asyncio
async def test_type_hub_offline_flow_does_not_log_ok_when_submit_returns_error_code(monkeypatch) -> None:
    usecase, _prefixes, _answers, _sent, _cleared, _edited, _popped, _sessions = _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _offline_submit(**kwargs):
        return {
            "job_id": "job-2",
            "error_code": "timeout",
            "messages": [],
            "processing_message_id": 99,
            "terminal": True,
        }

    monkeypatch.setattr(usecase, "run_cloud115_offline_submit", _offline_submit)
    usecase.biz = _make_logger(seen)

    await usecase._run_action_job(
        action="offline",
        pm=_FakeProgress(message_id=99, seen=seen),
        chat_id=3,
        user_id=4,
        chat_type="private",
        share_urls=[],
        offline_urls=["magnet:?xt=urn:btih:def"],
        hdhive_urls=[],
        wp_path_id=None,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        job_id="job-2",
        tok="tok-2",
    )

    assert ("done_ok", "离线提交流程已结束（如上方显示了提交回执，则以回执为准）。") not in seen
    assert ("ok", "✅ [类型汇总]离线后台任务已完成") not in seen
    assert ("warn", "⚠️ [类型汇总]离线提交流程返回非空错误码：保留底层回执，不再追加成功提示。") in seen


@pytest.mark.asyncio
async def test_type_hub_offline_flow_passes_progress_message_and_job_id_to_submit_entry(monkeypatch) -> None:
    usecase, _prefixes, _answers, _sent, _cleared, _edited, _popped, _sessions = _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch)
    seen: list[tuple[str, object]] = []
    observed: dict[str, object] = {}

    async def _offline_submit(**kwargs):
        observed.update(dict(kwargs))
        return {
            "job_id": "job-3",
            "error_code": None,
            "messages": [],
            "processing_message_id": 66,
            "terminal": False,
        }

    monkeypatch.setattr(usecase, "run_cloud115_offline_submit", _offline_submit)
    usecase.biz = _make_logger(seen)

    await usecase._run_action_job(
        action="offline",
        pm=_FakeProgress(message_id=66, seen=seen),
        chat_id=5,
        user_id=6,
        chat_type="private",
        share_urls=[],
        offline_urls=["magnet:?xt=urn:btih:ghi"],
        hdhive_urls=[],
        wp_path_id=7,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        job_id="job-3",
        tok="tok-3",
    )

    on_anchor_handoff = observed.pop("on_anchor_handoff")
    assert callable(on_anchor_handoff)
    assert observed == {
        "chat_id": 5,
        "user_id": 6,
        "urls": ["magnet:?xt=urn:btih:ghi"],
        "wp_path_id_override": 7,
        "edit_message_id": 66,
        "job_id": "job-3",
    }


@pytest.mark.asyncio
async def test_type_hub_offline_terminal_success_hands_off_without_overwriting_receipt(monkeypatch) -> None:
    usecase, _prefixes, _answers, _sent, _cleared, _edited, _popped, _sessions = _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _offline_submit(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        return {
            "job_id": "job-4",
            "error_code": None,
            "messages": ["owner receipt"],
            "processing_message_id": 77,
            "terminal": True,
        }

    monkeypatch.setattr(usecase, "run_cloud115_offline_submit", _offline_submit)
    monkeypatch.setattr(
        usecase,
        "_quiesce_heartbeat",
        lambda *_args: seen.append(("quiesce_heartbeat", None)),
    )
    usecase.biz = _make_logger(seen)

    await usecase._run_action_job(
        action="offline",
        pm=_FakeProgress(message_id=77, seen=seen),
        chat_id=7,
        user_id=8,
        chat_type="private",
        share_urls=[],
        offline_urls=["magnet:?xt=urn:btih:success"],
        hdhive_urls=[],
        wp_path_id=None,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        job_id="job-4",
        tok="tok-4",
    )

    quiesce_events = [i for i, event in enumerate(seen) if event[0] == "quiesce_heartbeat"]
    assert quiesce_events
    quiesce = quiesce_events[0]
    submit = next(i for i, event in enumerate(seen) if event[0] == "offline_submit")
    assert quiesce < submit
    assert not any(kind == "done_ok" for kind, _value in seen)
    assert ("ok", "✅ [类型汇总]离线后台任务已完成") in seen


@pytest.mark.asyncio
async def test_type_hub_offline_exception_after_handoff_does_not_overwrite_owner_message(monkeypatch) -> None:
    usecase, _prefixes, _answers, _sent, _cleared, _edited, _popped, _sessions = _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _owner_then_raise(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        kwargs["on_anchor_handoff"](kwargs["edit_message_id"])
        seen.append(("owner_rendered", kwargs["edit_message_id"]))
        raise RuntimeError("failed after owner render")

    monkeypatch.setattr(usecase, "run_cloud115_offline_submit", _owner_then_raise)
    usecase.biz = _make_logger(seen)

    await usecase._run_action_job(
        action="offline",
        pm=_FakeProgress(message_id=77, seen=seen),
        chat_id=7,
        user_id=8,
        chat_type="private",
        share_urls=[],
        offline_urls=["magnet:?xt=urn:btih:owner"],
        hdhive_urls=[],
        wp_path_id=None,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        job_id="job-owner",
        tok="tok-owner",
    )

    assert ("owner_rendered", 77) in seen
    assert not any(kind == "done_fail" for kind, _value in seen)


@pytest.mark.asyncio
async def test_type_hub_offline_exception_before_handoff_marks_progress_failed(monkeypatch) -> None:
    usecase, _prefixes, _answers, _sent, _cleared, _edited, _popped, _sessions = _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _raise_before_owner(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        raise RuntimeError("failed before owner render")

    monkeypatch.setattr(usecase, "run_cloud115_offline_submit", _raise_before_owner)
    usecase.biz = _make_logger(seen)

    await usecase._run_action_job(
        action="offline",
        pm=_FakeProgress(message_id=77, seen=seen),
        chat_id=7,
        user_id=8,
        chat_type="private",
        share_urls=[],
        offline_urls=["magnet:?xt=urn:btih:owner"],
        hdhive_urls=[],
        wp_path_id=None,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        job_id="job-owner",
        tok="tok-owner",
    )

    assert any(kind == "done_fail" and "failed before owner render" in str(value) for kind, value in seen)
