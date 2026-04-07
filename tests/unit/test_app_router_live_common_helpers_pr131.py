from __future__ import annotations

import asyncio
from types import SimpleNamespace

from tests.unit.test_app_router_live_delegates_pr100 import (
    MODULE_PATH,
    _load_router_with_fake_modules,
)


class _FakeTask:
    def cancel(self) -> None:
        return None


class _FakeStop:
    def set(self) -> None:
        return None


def test_router_share_branch_uses_live_progress_and_bg_task_modules(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    class _ProgressV2:
        def __init__(self) -> None:
            self.message_id = 88

        @classmethod
        async def ensure(cls, *args, **kwargs):
            seen.append(("ensure_cls", cls))
            seen.append(("ensure_title", kwargs.get("title")))
            return cls()

        async def step(self, *args, **kwargs) -> None:
            seen.append(("step", (args, kwargs)))

        async def done_ok(self, *args, **kwargs) -> None:
            seen.append(("done_ok", args[0] if args else None))

        async def done_fail(self, *args, **kwargs) -> None:
            seen.append(("done_fail", args[0] if args else None))

        def start_heartbeat(self, *, hint: str):
            seen.append(("heartbeat", hint))
            return _FakeTask(), _FakeStop()

    async def _spawn_v2(coro, *args, **kwargs):
        seen.append(("spawn_action", kwargs.get("action")))
        await coro

    async def _prepare_v2(*args, **kwargs):
        seen.append(("prepare_share_urls", list(kwargs.get("share_urls") or [])))

    async def _run_share_v2(*args, **kwargs):
        seen.append(("run_share_urls", list(kwargs.get("share_urls") or [])))

    modules["tg_bot.common.progress"].TgProgressMessage = _ProgressV2
    modules["tg_bot.common.bg_tasks"].spawn_bg_task = _spawn_v2
    modules["tg_bot.app.handlers_share"].prepare_pending_password_assist = _prepare_v2
    modules["tg_bot.app.handlers_share"].run_share_urls = _run_share_v2
    state["summary"] = SimpleNamespace(
        share_n=1,
        offline_n=0,
        hdhive_n=0,
        type_count=1,
        has_share=True,
        has_offline=False,
        has_hdhive=False,
    )

    asyncio.run(
        router.handle_url_sets(
            chat_id=21,
            user_id=22,
            chat_type="private",
            parsed={"share_urls": ["share-v2"]},
        )
    )

    assert router.TgProgressMessage is _ProgressV2
    assert seen == [
        ("prepare_share_urls", ["share-v2"]),
        ("ensure_cls", _ProgressV2),
        ("ensure_title", "⏳ 115 分享处理中"),
        ("step", ((1, 2, "已收到分享链接"), {"ok": True})),
        ("spawn_action", "share"),
        ("heartbeat", "正在解析分享链接并匹配 TMDB/创建订阅…"),
        ("step", ((2, 2, "正在后台处理（重活不阻塞 update）"), {})),
        ("run_share_urls", ["share-v2"]),
        ("done_ok", "后台处理完成：结果已通过聊天消息发送（如有候选选择，请在新消息中操作）。"),
    ]


def test_router_source_does_not_keep_static_common_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.common.bg_tasks import spawn_bg_task" not in source
    assert "from tg_bot.common.progress import TgProgressMessage" not in source


def test_router_offline_branch_keeps_progress_message_when_submit_is_non_terminal(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    class _Task:
        def cancel(self) -> None:
            seen.append(("cancel", None))

    class _Stop:
        def set(self) -> None:
            seen.append(("stop", None))

    class _ProgressV2:
        def __init__(self) -> None:
            self.message_id = 88

        @classmethod
        async def ensure(cls, *args, **kwargs):
            return cls()

        async def step(self, *args, **kwargs) -> None:
            seen.append(("step", (args, kwargs)))

        async def done_ok(self, *args, **kwargs) -> None:
            seen.append(("done_ok", args[0] if args else None))

        async def done_fail(self, *args, **kwargs) -> None:
            seen.append(("done_fail", args[0] if args else None))

        def start_heartbeat(self, *, hint: str):
            seen.append(("heartbeat", hint))
            return _Task(), _Stop()

    async def _offline_v2(**kwargs):
        seen.append(("offline_submit", dict(kwargs)))
        return {
            "job_id": "job-1",
            "error_code": None,
            "messages": [],
            "processing_message_id": 88,
            "terminal": False,
        }

    modules["tg_bot.common.progress"].TgProgressMessage = _ProgressV2
    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _offline_v2
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )
    router.biz = SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: seen.append(("info", args[0] if args else None)),
        warn_once=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: seen.append(("warn", args[0] if args else None)),
        ok=lambda *args, **kwargs: seen.append(("ok", args[0] if args else None)),
        fail=lambda *args, **kwargs: seen.append(("fail", args[0] if args else None)),
    )

    asyncio.run(
        router.handle_url_sets(
            chat_id=31,
            user_id=32,
            chat_type="private",
            parsed={"offline_urls": ["magnet:?xt=urn:btih:abc"]},
        )
    )

    assert ("done_ok", "离线提交流程已结束（如上方显示了提交回执，则以回执为准）。") not in seen
    assert ("ok", "✅ [URL路由]离线后台任务完成") not in seen
    assert ("info", "ℹ️ [URL路由]离线提交流程已转入用户后续操作：当前等待目录选择，不追加完成提示。") in seen


def test_router_offline_branch_does_not_log_ok_when_submit_returns_error_code(monkeypatch) -> None:
    router, modules, state = _load_router_with_fake_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    class _Task:
        def cancel(self) -> None:
            return None

    class _Stop:
        def set(self) -> None:
            return None

    class _ProgressV2:
        def __init__(self) -> None:
            self.message_id = 99

        @classmethod
        async def ensure(cls, *args, **kwargs):
            return cls()

        async def step(self, *args, **kwargs) -> None:
            return None

        async def done_ok(self, *args, **kwargs) -> None:
            seen.append(("done_ok", args[0] if args else None))

        async def done_fail(self, *args, **kwargs) -> None:
            seen.append(("done_fail", args[0] if args else None))

        def start_heartbeat(self, *, hint: str):
            return _Task(), _Stop()

    async def _offline_v2(**kwargs):
        return {
            "job_id": "job-2",
            "error_code": "timeout",
            "messages": [],
            "processing_message_id": 99,
            "terminal": True,
        }

    modules["tg_bot.common.progress"].TgProgressMessage = _ProgressV2
    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _offline_v2
    state["summary"] = SimpleNamespace(
        share_n=0,
        offline_n=1,
        hdhive_n=0,
        type_count=1,
        has_share=False,
        has_offline=True,
        has_hdhive=False,
    )
    router.biz = SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: seen.append(("info", args[0] if args else None)),
        warn_once=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: seen.append(("warn", args[0] if args else None)),
        ok=lambda *args, **kwargs: seen.append(("ok", args[0] if args else None)),
        fail=lambda *args, **kwargs: seen.append(("fail", args[0] if args else None)),
    )

    asyncio.run(
        router.handle_url_sets(
            chat_id=41,
            user_id=42,
            chat_type="private",
            parsed={"offline_urls": ["magnet:?xt=urn:btih:abc"]},
        )
    )

    assert ("done_ok", "离线提交流程已结束（如上方显示了提交回执，则以回执为准）。") not in seen
    assert ("ok", "✅ [URL路由]离线后台任务完成") not in seen
    assert ("warn", "⚠️ [URL路由]离线提交流程返回非空错误码：保留底层回执，不再追加成功提示。") in seen
