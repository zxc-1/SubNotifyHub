from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import tg_bot.app.router as router

MODULE_PATH = Path(router.__file__).resolve()


class _FakeTask:
    def cancel(self) -> None:
        return None


class _FakeStop:
    def set(self) -> None:
        return None


class _FakeProgress:
    def __init__(self) -> None:
        self.message_id = 1

    @classmethod
    async def ensure(cls, *args, **kwargs):
        return cls()

    async def step(self, *args, **kwargs) -> None:
        return None

    async def done_ok(self, *args, **kwargs) -> None:
        return None

    async def done_fail(self, *args, **kwargs) -> None:
        return None

    def start_heartbeat(self, *, hint: str):
        return _FakeTask(), _FakeStop()


def _noop_logger():
    return SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )


def _summary_box() -> dict[str, object]:
    return {
        "summary": SimpleNamespace(
            share_n=0,
            offline_n=0,
            hdhive_n=0,
            type_count=0,
            has_share=False,
            has_offline=False,
            has_hdhive=False,
        )
    }


async def _noop_async(*args, **kwargs):
    return None


def _stage_timer_factory() -> SimpleNamespace:
    return SimpleNamespace(
        mark=lambda *args, **kwargs: None,
        total_ms=lambda: 0,
        top_slow=lambda: [],
        stage_ms={},
    )


def _patch_router_owner_names(monkeypatch) -> dict[str, object]:
    state = _summary_box()

    async def _resolve_telegra_and_normalize_url_sets(*, share_urls, telegra_urls, offline_urls):
        return list(share_urls), list(offline_urls), [], None

    async def _spawn_bg_task(coro, *args, **kwargs):
        return await coro

    monkeypatch.setattr(router, "biz", _noop_logger())
    monkeypatch.setattr(router, "StageTimer", _stage_timer_factory)
    monkeypatch.setattr(router, "_new_job_id", lambda: "job-test")
    monkeypatch.setattr(router, "tg_send_message", _noop_async)
    monkeypatch.setattr(router, "spawn_bg_task", _spawn_bg_task)
    monkeypatch.setattr(router, "TgProgressMessage", _FakeProgress)
    monkeypatch.setattr(router, "handle_plain_text_pending_password", _noop_async)
    monkeypatch.setattr(router, "prepare_pending_password_assist", _noop_async)
    monkeypatch.setattr(router, "run_share_urls", _noop_async)
    monkeypatch.setattr(router, "run_cloud115_offline_submit", _noop_async)
    monkeypatch.setattr(router, "resolve_telegra_and_normalize_url_sets", _resolve_telegra_and_normalize_url_sets)
    monkeypatch.setattr(router, "summarize_action_types", lambda **kwargs: state["summary"])
    monkeypatch.setattr(router, "build_url_handlers", lambda: [])
    monkeypatch.setattr(router, "dispatch_and_consume_urls", _noop_async)
    monkeypatch.setattr(router, "handle_hdhive_link", _noop_async)
    monkeypatch.setattr(router, "send_type_hub_summary", _noop_async)
    return state


def test_router_handle_plain_text_uses_owner_module_handler_name(monkeypatch) -> None:
    _patch_router_owner_names(monkeypatch)
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def _plain_v2(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(router, "handle_plain_text_pending_password", _plain_v2)

    asyncio.run(router.handle_plain_text(chat_id=1, user_id=2, text="pwd"))

    assert calls == [
        (
            (),
            {"chat_id": 1, "user_id": 2, "text": "pwd"},
        )
    ]


def test_router_multi_type_branch_uses_owner_module_delegate_name(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def _type_hub_v2(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(router, "send_type_hub_summary", _type_hub_v2)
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
            chat_id=11,
            user_id=22,
            chat_type="private",
            parsed={"share_urls": ["share-1"], "hdhive_urls": ["hd-1"]},
        )
    )

    assert len(calls) == 1
    assert calls[0][1]["chat_id"] == 11
    assert calls[0][1]["user_id"] == 22
    assert calls[0][1]["share_urls"] == ["share-1"]
    assert calls[0][1]["hdhive_urls"] == ["hd-1"]


def test_router_hdhive_branch_uses_owner_module_delegate_name(monkeypatch) -> None:
    state = _patch_router_owner_names(monkeypatch)
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def _hdhive_v2(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr(router, "handle_hdhive_link", _hdhive_v2)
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
            chat_id=7,
            user_id=8,
            chat_type="private",
            parsed={"hdhive_urls": ["https://hd.example/item"]},
        )
    )

    assert calls == [
        (
            (),
            {
                "chat_id": 7,
                "user_id": 8,
                "chat_type": "private",
                "url": "https://hd.example/item",
                "edit_message_id": None,
            },
        )
    ]


def test_router_source_does_not_keep_static_delegate_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "router_deps" not in source
    assert "def __getattr__(name: str):" not in source
