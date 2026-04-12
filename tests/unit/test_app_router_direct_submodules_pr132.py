from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tests.unit.test_app_router_live_delegates_pr100 import (
    MODULE_PATH,
    _load_router_with_fake_modules,
)


def test_router_handle_plain_text_uses_direct_handlers_share_submodule(monkeypatch) -> None:
    router, modules, _state = _load_router_with_fake_modules(monkeypatch)
    seen: list[str] = []

    async def _stale_plain(*args, **kwargs):
        seen.append("stale-share")

    async def _live_plain(*args, **kwargs):
        seen.append("live-share")

    modules["tg_bot.app"].handlers_share = SimpleNamespace(handle_plain_text_pending_password=_stale_plain)
    modules["tg_bot.app.handlers_share"].handle_plain_text_pending_password = _live_plain

    asyncio.run(router.handle_plain_text(chat_id=1, user_id=2, text="pwd"))

    assert seen == ["live-share"]


def test_router_offline_branch_uses_direct_handlers_cloud115_submodule(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
    seen: list[str] = []

    async def _stale_offline(*args, **kwargs):
        seen.append("stale-offline")

    async def _live_offline(*args, **kwargs):
        seen.append("live-offline")

    modules["tg_bot.app"].handlers_cloud115 = SimpleNamespace(run_cloud115_offline_submit=_stale_offline)
    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _live_offline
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


def test_router_multi_type_branch_uses_direct_type_hub_submodule(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
    seen: list[str] = []

    async def _stale_type_hub(*args, **kwargs):
        seen.append("stale-type-hub")

    async def _live_type_hub(*args, **kwargs):
        seen.append("live-type-hub")

    modules["tg_bot.features.type_hub"].type_hub_usecase = SimpleNamespace(send_type_hub_summary=_stale_type_hub)
    modules["tg_bot.features.type_hub.type_hub_usecase"].send_type_hub_summary = _live_type_hub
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


def test_router_hdhive_branch_uses_direct_hdhive_handlers_submodule(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
    seen: list[str] = []

    async def _stale_hdhive(*args, **kwargs):
        seen.append("stale-hdhive")

    async def _live_hdhive(*args, **kwargs):
        seen.append("live-hdhive")

    modules["tg_bot.features.hdhive"].handlers = SimpleNamespace(handle_hdhive_link=_stale_hdhive)
    modules["tg_bot.features.hdhive.handlers"].handle_hdhive_link = _live_hdhive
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
async def test_router_offline_branch_reuses_handlers_entry_contract(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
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

    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _live_offline
    router.TgProgressMessage = SimpleNamespace(ensure=_ensure)
    router.biz = _make_router_logger(seen)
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
async def test_router_offline_branch_does_not_append_success_when_error_code_exists(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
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

    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _live_offline
    router.TgProgressMessage = SimpleNamespace(ensure=_ensure)
    router.biz = _make_router_logger(seen)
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
