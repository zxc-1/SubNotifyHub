from __future__ import annotations

from typing import Any

import pytest

import tg_bot.app.router as router
from tg_bot.app.router import _RouteContext


class _FakeTask:
    def cancel(self) -> None:  # pragma: no cover - trivial
        pass


class _FakeEvent:
    def set(self) -> None:  # pragma: no cover - trivial
        pass


def _install_fakes(monkeypatch, *, pm_message_id: int = 4321):
    seen: list[tuple[str, Any]] = []

    class _FakePM:
        message_id = pm_message_id

        async def step(self, *args, **kwargs) -> None:
            seen.append(("step", args, kwargs))

        async def done_ok(self, *args, **kwargs) -> None:
            seen.append(("done_ok", args[0] if args else None))

        async def done_fail(self, *args, **kwargs) -> None:
            seen.append(("done_fail", args[0] if args else None))

        def start_heartbeat(self, *, hint: str):
            seen.append(("hb", hint))
            return (_FakeTask(), _FakeEvent())

    async def _fake_ensure(**kwargs):
        seen.append(("ensure_title", kwargs.get("title")))
        return _FakePM()

    async def _fake_run_share_urls(**kwargs):
        seen.append(("run_share_urls", kwargs.get("edit_message_id")))

    async def _fake_prepare_nop(**kwargs):
        return None

    async def _fake_spawn(coro, **kwargs):
        # Run the background job inline so we can assert its effects.
        await coro

    monkeypatch.setattr(router, "TgProgressMessage", type("P", (), {"ensure": staticmethod(_fake_ensure)}))
    monkeypatch.setattr(router, "run_share_urls", _fake_run_share_urls)
    monkeypatch.setattr(router, "prepare_pending_password_assist", _fake_prepare_nop)
    monkeypatch.setattr(router, "spawn_bg_task", _fake_spawn)
    return seen


def _ctx(share_urls: list[str]) -> _RouteContext:
    return _RouteContext(
        share_urls=list(share_urls),
        telegra_urls=[],
        offline_urls=[],
        hdhive_urls=[],
        http_other_urls=[],
        ctx_map={},
        wp_override=None,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        telegra_tip=None,
    )


@pytest.mark.asyncio
async def test_single_share_reuses_progress_message_no_second_bar(monkeypatch) -> None:
    """H9: 单条 115 分享应复用同一条进度消息（run_share_urls 收到 pm.message_id），
    router 不再启心跳、不再 done_ok（避免第二条进度条 + 空壳完成）。"""
    seen = _install_fakes(monkeypatch, pm_message_id=4321)

    await router._handle_share_route(chat_id=10, user_id=20, route_ctx=_ctx(["https://115.com/s/xxx"]))

    # Progress message reused by the workflow (single message end-to-end).
    assert ("run_share_urls", 4321) in seen
    # No heartbeat and no shell "完成" from the router on the single-link happy path.
    assert not any(k == "hb" for k, *_ in seen), f"single link must not start router heartbeat: {seen}"
    assert not any(k == "done_ok" for k, *_ in seen), f"single link must not emit router done_ok shell: {seen}"


@pytest.mark.asyncio
async def test_multi_share_keeps_queue_progress(monkeypatch) -> None:
    """回归：多条分享时每条各自独立处理，router 保留心跳 + done_ok 作为队列进度，
    且不把某一条的复用 message_id 传给工作流。"""
    seen = _install_fakes(monkeypatch, pm_message_id=4321)

    await router._handle_share_route(chat_id=10, user_id=20, route_ctx=_ctx(["https://115.com/s/a", "https://115.com/s/b"]))

    assert ("run_share_urls", None) in seen
    assert any(k == "hb" for k, *_ in seen), f"multi link should keep queue heartbeat: {seen}"
    assert any(k == "done_ok" for k, *_ in seen), f"multi link should keep queue done_ok: {seen}"


@pytest.mark.asyncio
async def test_single_share_with_blank_entries_still_treated_as_single(monkeypatch) -> None:
    """H9 边界：share_urls 含空串时，router 的 single 判定与传给 run_share_urls 的列表
    必须口径一致（都用过滤空串后的 clean_urls），否则会退回双消息死路。"""
    seen = _install_fakes(monkeypatch, pm_message_id=4321)

    await router._handle_share_route(chat_id=10, user_id=20, route_ctx=_ctx(["", "https://115.com/s/only", "   "]))

    # Only one real link -> reuse pm message, no heartbeat, no shell done_ok.
    assert ("run_share_urls", 4321) in seen
    assert not any(k == "hb" for k, *_ in seen), f"blank+single must not start heartbeat: {seen}"
    assert not any(k == "done_ok" for k, *_ in seen), f"blank+single must not emit done_ok: {seen}"
