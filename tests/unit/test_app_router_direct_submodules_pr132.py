from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import tg_bot.app.router as router
from tests.unit.test_app_router_live_delegates_pr100 import MODULE_PATH, _patch_router_owner_names


def test_router_handle_plain_text_uses_owner_module_name_instead_of_submodule_seam(monkeypatch) -> None:
    _patch_router_owner_names(monkeypatch)
    seen: list[str] = []

    async def _live_plain(*args, **kwargs):
        seen.append("live-share")

    monkeypatch.setattr(router, "handle_plain_text_pending_password", _live_plain)

    asyncio.run(router.handle_plain_text(chat_id=1, user_id=2, text="pwd"))

    assert seen == ["live-share"]


def test_router_offline_branch_uses_owner_module_name_instead_of_submodule_seam(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[str] = []

    async def _live_offline(*args, **kwargs):
        seen.append("live-offline")

    monkeypatch.setattr(router, "run_cloud115_offline_submit", _live_offline)
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )

    asyncio.run(
        router.handle_url_sets(
            chat_id=11,
            user_id=22,
            chat_type="private",
            parsed={"offline_urls": ["magnet:?xt=urn:btih:abc"]},
        )
    )

    assert seen == ["live-offline"]


def test_router_multi_type_branch_uses_owner_module_name_instead_of_submodule_seam(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[str] = []

    async def _live_type_hub(*args, **kwargs):
        seen.append("live-type-hub")

    monkeypatch.setattr(router, "send_type_hub_summary", _live_type_hub)
    state["summary"] = SimpleNamespace(
        share_n=1,
        offline_n=0,
        hdhive_n=1,
        type_count=2,
        has_share=False,
        has_offline=False,
        has_hdhive=False,
    )

    asyncio.run(
        router.handle_url_sets(
            chat_id=31,
            user_id=32,
            chat_type="private",
            parsed={"share_urls": ["share-1"], "hdhive_urls": ["hd-1"]},
        )
    )

    assert seen == ["live-type-hub"]


def test_router_hdhive_branch_uses_owner_module_name_instead_of_submodule_seam(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[str] = []

    async def _live_hdhive(*args, **kwargs):
        seen.append("live-hdhive")

    monkeypatch.setattr(router, "handle_hdhive_link", _live_hdhive)
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=1,
        type_count=1,
        has_share=False,
        has_offline=False,
        has_hdhive=True,
    )

    asyncio.run(
        router.handle_url_sets(
            chat_id=41,
            user_id=42,
            chat_type="private",
            parsed={"hdhive_urls": ["https://hd.example/item"]},
        )
    )

    assert seen == ["live-hdhive"]


def test_router_source_does_not_keep_package_root_submodule_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from . import handlers_share" not in source
    assert "from . import handlers_cloud115" not in source
    assert "from tg_bot.features.hdhive import handlers" not in source
    assert "from tg_bot.features.type_hub import type_hub_usecase" not in source
    assert "router_deps" not in source


class _SeenTask:
    def cancel(self) -> None:
        return None


class _SeenStop:
    def set(self) -> None:
        return None


class _SeenProgress:
    def __init__(self, *, seen: list[tuple[str, object]]) -> None:
        self.message_id = 91
        self._seen = seen

    @classmethod
    async def ensure(cls, *args, **kwargs):
        seen = kwargs.pop("seen")
        return cls(seen=seen)

    async def step(self, *args, **kwargs) -> None:
        self._seen.append(("step", (args, kwargs)))

    async def done_ok(self, *args, **kwargs) -> None:
        self._seen.append(("done_ok", args[0] if args else None))

    async def done_fail(self, *args, **kwargs) -> None:
        self._seen.append(("done_fail", args[0] if args else None))

    async def info(self, *args, **kwargs) -> None:
        self._seen.append(("progress_info", args[0] if args else None))

    def start_heartbeat(self, *, hint: str):
        self._seen.append(("heartbeat", hint))
        return _SeenTask(), _SeenStop()


def _make_router_logger(seen: list[tuple[str, object]]) -> SimpleNamespace:
    return SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: seen.append(("info", args[0] if args else None)),
        warn_once=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: seen.append(("warn", args[0] if args else None)),
        ok=lambda *args, **kwargs: seen.append(("ok", args[0] if args else None)),
        fail=lambda *args, **kwargs: seen.append(("fail", args[0] if args else None)),
    )


@pytest.mark.asyncio
async def test_router_offline_branch_reuses_owner_module_entry_contract(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _live_offline(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        return {
            "job_id": "job-router",
            "error_code": None,
            "messages": [],
            "processing_message_id": 91,
            "terminal": False,
        }

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "run_cloud115_offline_submit", _live_offline)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )

    await router.handle_url_sets(
        chat_id=11,
        user_id=22,
        chat_type="private",
        parsed={"offline_urls": ["magnet:?xt=urn:btih:abc"], "wp_path_id": 7},
    )

    assert ("step", ((1, 2, "已收到离线链接"), {"ok": True})) in seen
    assert ("done_ok", "离线提交流程已结束（如上方显示了提交回执，则以回执为准）。") not in seen
    assert ("ok", "✅ [URL路由]离线后台任务完成") not in seen
    assert ("info", "ℹ️ [URL路由]离线提交流程已转入用户后续操作：当前等待目录选择，不追加完成提示。") in seen
    offline_submit = next(value for kind, value in seen if kind == "offline_submit")
    assert offline_submit["chat_id"] == 11
    assert offline_submit["user_id"] == 22
    assert offline_submit["urls"] == ["magnet:?xt=urn:btih:abc"]
    assert offline_submit["wp_path_id_override"] == 7
    assert offline_submit["edit_message_id"] == 91
    assert isinstance(offline_submit["job_id"], str)
    assert offline_submit["job_id"]


@pytest.mark.asyncio
async def test_router_offline_branch_does_not_append_success_when_owner_module_error_code_exists(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _live_offline(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        return {
            "job_id": "job-timeout",
            "error_code": "timeout",
            "messages": [],
            "processing_message_id": 91,
            "terminal": True,
        }

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "run_cloud115_offline_submit", _live_offline)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )

    await router.handle_url_sets(
        chat_id=31,
        user_id=32,
        chat_type="private",
        parsed={"offline_urls": ["magnet:?xt=urn:btih:def"]},
    )

    assert ("done_ok", "离线提交流程已结束（如上方显示了提交回执，则以回执为准）。") not in seen
    assert ("ok", "✅ [URL路由]离线后台任务完成") not in seen
    assert ("warn", "⚠️ [URL路由]离线提交流程返回非空错误码：保留底层回执，不再追加成功提示。") in seen


@pytest.mark.asyncio
async def test_router_offline_terminal_success_hands_off_progress_without_overwriting_receipt(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _live_offline(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        return {
            "job_id": "job-success",
            "error_code": None,
            "messages": ["owner receipt"],
            "processing_message_id": 91,
            "terminal": True,
        }

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "run_cloud115_offline_submit", _live_offline)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "_stop_heartbeat", lambda *_args: seen.append(("stop_heartbeat", None)))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )

    await router.handle_url_sets(
        chat_id=31,
        user_id=32,
        chat_type="private",
        parsed={"offline_urls": ["magnet:?xt=urn:btih:success"]},
    )

    first_stop = next(i for i, event in enumerate(seen) if event[0] == "stop_heartbeat")
    submit = next(i for i, event in enumerate(seen) if event[0] == "offline_submit")
    assert first_stop < submit
    assert not any(kind == "done_ok" for kind, _value in seen)
    assert ("ok", "✅ [URL路由]离线后台任务完成") in seen


@pytest.mark.asyncio
async def test_router_offline_exception_after_handoff_does_not_overwrite_owner_message(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _owner_then_raise(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        kwargs["on_anchor_handoff"](kwargs["edit_message_id"])
        seen.append(("owner_rendered", kwargs["edit_message_id"]))
        raise RuntimeError("failed after owner render")

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "run_cloud115_offline_submit", _owner_then_raise)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "_stop_heartbeat", lambda *_args: seen.append(("stop_heartbeat", None)))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )

    await router.handle_url_sets(
        chat_id=31,
        user_id=32,
        chat_type="private",
        parsed={"offline_urls": ["magnet:?xt=urn:btih:owner"]},
    )

    assert ("owner_rendered", 91) in seen
    assert not any(kind == "done_fail" for kind, _value in seen)


@pytest.mark.asyncio
async def test_router_offline_exception_before_handoff_marks_progress_failed(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _raise_before_owner(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        raise RuntimeError("failed before owner render")

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "run_cloud115_offline_submit", _raise_before_owner)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "_stop_heartbeat", lambda *_args: seen.append(("stop_heartbeat", None)))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )

    await router.handle_url_sets(
        chat_id=31,
        user_id=32,
        chat_type="private",
        parsed={"offline_urls": ["magnet:?xt=urn:btih:owner"]},
    )

    assert any(kind == "done_fail" and "failed before owner render" in str(value) for kind, value in seen)


@pytest.mark.asyncio
async def test_router_single_share_exception_after_handoff_does_not_overwrite_owner_message(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _owner_then_raise(**kwargs):
        seen.append(("share_flow", dict(kwargs)))
        seen.append(("owner_rendered", kwargs["edit_message_id"]))
        raise RuntimeError("failed after owner render")

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "run_share_urls", _owner_then_raise)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=1,
        offline_n=0,
        hdhive_n=0,
        type_count=1,
        has_share=True,
        has_offline=False,
        has_hdhive=False,
    )

    await router.handle_url_sets(
        chat_id=31,
        user_id=32,
        chat_type="private",
        parsed={"share_urls": ["https://115.com/s/owner"]},
    )

    assert ("owner_rendered", 91) in seen
    assert not any(kind == "done_fail" for kind, _value in seen)


@pytest.mark.asyncio
async def test_router_hdhive_branch_counts_false_handler_result_as_failure(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _failed_hdhive(**kwargs):
        seen.append(("hdhive", dict(kwargs)))
        return False

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "handle_hdhive_link", _failed_hdhive)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=1,
        type_count=1,
        has_share=False,
        has_offline=False,
        has_hdhive=True,
    )

    await router.handle_url_sets(
        chat_id=41,
        user_id=42,
        chat_type="private",
        parsed={"hdhive_urls": ["https://hd.example/item"]},
    )

    hdhive_call = next(value for kind, value in seen if kind == "hdhive")
    assert hdhive_call["edit_message_id"] == 91
    assert not any(kind == "done_ok" for kind, _value in seen)
    assert not any(kind == "done_fail" for kind, _value in seen)


@pytest.mark.asyncio
async def test_router_hdhive_branch_treats_security_challenge_as_action_required(monkeypatch) -> None:
    from tg_bot.features.hdhive import handlers

    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _action_required(**kwargs):
        seen.append(("hdhive", dict(kwargs)))
        return handlers.HDHiveHandleStatus.ACTION_REQUIRED

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "handle_hdhive_link", _action_required)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "_stop_heartbeat", lambda *_args: seen.append(("stop_heartbeat", None)))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=1,
        type_count=1,
        has_share=False,
        has_offline=False,
        has_hdhive=True,
    )

    await router.handle_url_sets(
        chat_id=41,
        user_id=42,
        chat_type="private",
        parsed={"hdhive_urls": ["https://hd.example/item"]},
    )

    first_stop = next(i for i, event in enumerate(seen) if event[0] == "stop_heartbeat")
    handler_call = next(i for i, event in enumerate(seen) if event[0] == "hdhive")
    assert first_stop < handler_call
    hdhive_call = next(value for kind, value in seen if kind == "hdhive")
    assert hdhive_call["edit_message_id"] == 91
    assert not any(kind == "done_fail" for kind, _value in seen)
    assert not any(kind == "done_ok" for kind, _value in seen)
    assert not any("全部链接均失败" in str(value) for _kind, value in seen)
    assert not any(kind == "progress_info" for kind, _value in seen)


@pytest.mark.asyncio
async def test_router_single_hdhive_success_keeps_handler_result_in_progress_message(monkeypatch) -> None:
    from tg_bot.features.hdhive import handlers

    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _success(**kwargs):
        seen.append(("hdhive", dict(kwargs)))
        return handlers.HDHiveHandleStatus.SUCCESS

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "handle_hdhive_link", _success)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=1,
        type_count=1,
        has_share=False,
        has_offline=False,
        has_hdhive=True,
    )

    await router.handle_url_sets(
        chat_id=41,
        user_id=42,
        chat_type="private",
        parsed={"hdhive_urls": ["https://hd.example/item"]},
    )

    hdhive_call = next(value for kind, value in seen if kind == "hdhive")
    assert hdhive_call["edit_message_id"] == 91
    assert not any(kind in {"done_ok", "done_fail", "progress_info"} for kind, _value in seen)


@pytest.mark.asyncio
async def test_router_single_hdhive_exception_after_handoff_does_not_overwrite_owner_message(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _owner_then_raise(**kwargs):
        seen.append(("hdhive", dict(kwargs)))
        seen.append(("owner_rendered", kwargs["edit_message_id"]))
        raise RuntimeError("failed after owner render")

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "handle_hdhive_link", _owner_then_raise)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "_stop_heartbeat", lambda *_args: seen.append(("stop_heartbeat", None)))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=1,
        type_count=1,
        has_share=False,
        has_offline=False,
        has_hdhive=True,
    )

    await router.handle_url_sets(
        chat_id=41,
        user_id=42,
        chat_type="private",
        parsed={"hdhive_urls": ["https://hd.example/item"]},
    )

    assert ("owner_rendered", 91) in seen
    assert not any(kind in {"done_ok", "done_fail", "progress_info"} for kind, _value in seen)


@pytest.mark.asyncio
async def test_router_multiple_hdhive_links_reuse_anchor_once_without_stale_summary(monkeypatch) -> None:
    from tg_bot.features.hdhive import handlers

    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []
    results = iter([handlers.HDHiveHandleStatus.ACTION_REQUIRED, handlers.HDHiveHandleStatus.SUCCESS])

    async def _mixed_hdhive(**kwargs):
        seen.append(("hdhive", dict(kwargs)))
        return next(results)

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "handle_hdhive_link", _mixed_hdhive)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "_stop_heartbeat", lambda *_args: seen.append(("stop_heartbeat", None)))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=2,
        type_count=1,
        has_share=False,
        has_offline=False,
        has_hdhive=True,
    )

    await router.handle_url_sets(
        chat_id=41,
        user_id=42,
        chat_type="private",
        parsed={"hdhive_urls": ["https://hd.example/one", "https://hd.example/two"]},
    )

    calls = [value for kind, value in seen if kind == "hdhive"]
    assert [call["edit_message_id"] for call in calls] == [91, None]
    assert not any(kind in {"done_ok", "done_fail", "progress_info"} for kind, _value in seen)


@pytest.mark.asyncio
async def test_router_hdhive_branch_keeps_mixed_results_on_per_link_cards(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []
    results = iter([True, False])

    async def _mixed_hdhive(**kwargs):
        seen.append(("hdhive", dict(kwargs)))
        return next(results)

    async def _ensure(*args, **kwargs):
        return await _SeenProgress.ensure(*args, seen=seen, **kwargs)

    monkeypatch.setattr(router, "handle_hdhive_link", _mixed_hdhive)
    monkeypatch.setattr(router, "TgProgressMessage", SimpleNamespace(ensure=_ensure))
    monkeypatch.setattr(router, "biz", _make_router_logger(seen))
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=2,
        type_count=1,
        has_share=False,
        has_offline=False,
        has_hdhive=True,
    )

    await router.handle_url_sets(
        chat_id=41,
        user_id=42,
        chat_type="private",
        parsed={"hdhive_urls": ["https://hd.example/one", "https://hd.example/two"]},
    )

    calls = [value for kind, value in seen if kind == "hdhive"]
    assert [call["edit_message_id"] for call in calls] == [91, None]
    assert any(kind == "warn" and "单链接解析返回失败状态" in str(value) for kind, value in seen)
    assert not any(kind in {"done_ok", "done_fail", "progress_info"} for kind, _value in seen)
