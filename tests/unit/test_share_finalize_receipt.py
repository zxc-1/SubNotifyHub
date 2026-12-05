"""分享选择提交后的最终回执（「✅ 已创建订阅」「✅ 已选择」，原生后端快速订阅是「✅ 订阅已受理」）。

- 写完以后，排在后面的心跳 / 超预算提示不再把它改回「仍在处理中」；
- 编辑结果说不准时改发一条新回执，再删掉原消息；
- 结果页不再挂「⏳ 处理中」标题。

进度消息用真实的 TgProgressMessage，只替换 Telegram 接口和时钟。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from tg_bot.common import progress as progress_mod
from tg_bot.common.progress import TgProgressMessage
from tg_bot.features.share import callback_commit_stages as stages

pytestmark = pytest.mark.asyncio

CHAT, MID, USER = 42, 11, 7
HINT = "仍在处理中（后台执行中）…"
RESULT_KB = {"inline_keyboard": [[{"text": "📋 订阅列表", "callback_data": "subs:list"}]]}
QUICK_RECEIPT = "✅ 已创建订阅\n- TMDB：1001\n- 标题：Foo"
NATIVE_QUICK_RECEIPT = "✅ 订阅已受理\n- TMDB：1001\n- 标题：Foo"
REGULAR_RECEIPT = "✅ 已选择：Foo\n\n已加入订阅：Foo (2024)"
FINAL_MARKERS = ("✅ 已创建订阅", "✅ 已选择", "✅ 订阅已受理")


class _Tg:
    """记录编辑 / 发送 / 删除；final 决定最终回执那次编辑返回什么（None = 说不准）。

    gate 不为空时，最终回执的编辑停在 gate 上，模拟 Telegram 慢；放行时把时钟拨快 slow_ms。
    """

    def __init__(self, clock: dict[str, int], *, final: Optional[bool] = True, slow_ms: int = 0) -> None:
        self.clock = clock
        self.final = final
        self.slow_ms = slow_ms
        self.gate: Optional[asyncio.Event] = None
        self.final_entered = asyncio.Event()
        self.edits: list[tuple[str, Any]] = []
        self.sends: list[tuple[str, Any]] = []
        self.deletes: list[tuple[int, int]] = []

    async def _edit(self, text: str, reply_markup: Any) -> Optional[bool]:
        is_final = any(marker in text for marker in FINAL_MARKERS)
        if is_final:
            self.final_entered.set()
            if self.gate is not None:
                await asyncio.wait_for(self.gate.wait(), timeout=5)
            self.clock["now"] += self.slow_ms
        self.edits.append((text, reply_markup))
        return self.final if is_final else True

    async def edit_kb(self, chat_id: int, message_id: int, text: str, reply_markup: Any = None) -> Optional[bool]:
        assert (chat_id, message_id) == (CHAT, MID)
        return await self._edit(text, reply_markup)

    async def edit_clear(self, chat_id: int, message_id: int, text: str) -> Optional[bool]:
        assert (chat_id, message_id) == (CHAT, MID)
        return await self._edit(text, {"inline_keyboard": []})

    async def send_ret(self, chat_id: int, text: str, reply_markup: Any = None) -> int:
        self.sends.append((text, reply_markup))
        return 500 + len(self.sends)

    async def delete(self, chat_id: int, message_id: int) -> None:
        self.deletes.append((chat_id, message_id))


def _setup(monkeypatch: pytest.MonkeyPatch, *, final: Optional[bool] = True, slow_ms: int = 0) -> tuple[_Tg, TgProgressMessage, dict[str, int]]:
    clock = {"now": 1_000_000}
    tg = _Tg(clock, final=final, slow_ms=slow_ms)
    monkeypatch.setattr(progress_mod, "_now_ms", lambda: clock["now"])
    monkeypatch.setattr(progress_mod, "tg_edit_message_kb", tg.edit_kb)
    monkeypatch.setattr(progress_mod, "tg_edit_message_clear_kb", tg.edit_clear)
    monkeypatch.setattr(progress_mod, "tg_send_message_ret", tg.send_ret)
    monkeypatch.setattr("ports.tg_bot_api.tg_delete_message", tg.delete)

    async def _accept_native(payload: Any, **kwargs: Any) -> dict[str, str]:
        return {"uuid": "fixture-subscription"}

    monkeypatch.setattr("forward_bridge.subscription_api.ensure_native_from_payload", _accept_native)
    # 刚写过「第 5/5 步」：上一次成功编辑就在 1 秒前
    pm = TgProgressMessage(CHAT, MID, "job123", "⏳ 处理中", clock["now"] - 60_000, clock["now"] - 1_000, "", asyncio.Lock())
    return tg, pm, clock


def _quick(pm: TgProgressMessage) -> tuple[Any, Any, Any]:
    async def _payload(**kwargs: Any) -> Any:
        return SimpleNamespace(name="Foo")

    async def _create(payload: Any) -> tuple[bool, None]:
        return True, None

    # 和真实的 SharePickCommitContext 一样带上点选的人：原生后端按它记操作人，普通流程把它传给 handle_share_link
    ctx = SimpleNamespace(
        pm=pm, share_url="quick_sub:foo", tmdb_id=1001, chat_id=CHAT, user_id=USER, candidate={"title": "Foo", "media_type": "movie", "year": 2024}
    )
    state = SimpleNamespace(settings=SimpleNamespace(MEDIAHELP_TOKEN="token"), season_i=None)
    deps = SimpleNamespace(have_token=lambda: True, build_subscribe_payload=_payload, create_mediahelp_sub_task=_create)
    return ctx, state, deps


def _quick_native(pm: TgProgressMessage) -> tuple[Any, Any, Any]:
    async def _payload(**kwargs: Any) -> Any:
        return SimpleNamespace(name="Foo")

    def _no_mediahelp(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("原生后端的快速订阅不该走 MediaHelp")

    ctx = SimpleNamespace(
        pm=pm, share_url="quick_sub:foo", tmdb_id=1001, chat_id=CHAT, user_id=USER, candidate={"title": "Foo", "media_type": "movie", "year": 2024}
    )
    state = SimpleNamespace(settings=SimpleNamespace(MEDIA_SUBSCRIPTION_BACKEND="native"), season_i=None)
    deps = SimpleNamespace(have_token=_no_mediahelp, build_subscribe_payload=_payload, create_mediahelp_sub_task=_no_mediahelp)
    return ctx, state, deps


def _regular(pm: TgProgressMessage) -> tuple[Any, Any, Any]:
    async def _handle_share_link(*args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(text="已加入订阅：Foo (2024)", reply_markup=RESULT_KB)

    ctx = SimpleNamespace(
        pm=pm,
        share_url="https://115.com/s/demo",
        tmdb_id=1001,
        chat_id=CHAT,
        user_id=USER,
        candidate={"title": "Foo", "media_type": "movie", "year": 2024},
    )
    state = SimpleNamespace(season_i=None, file_sig="sig")
    deps = SimpleNamespace(handle_share_link=_handle_share_link)
    return ctx, state, deps


async def _finalize(kind: str, pm: TgProgressMessage) -> None:
    if kind in ("quick", "quick-native"):
        ctx, state, deps = _quick(pm) if kind == "quick" else _quick_native(pm)
        assert await stages.finalize_quick_subscribe(ctx, state, deps=deps) is True
        return
    ctx, state, deps = _regular(pm)
    await stages.finalize_regular_subscription(ctx, state, deps=deps)


CASES = [
    ("quick", QUICK_RECEIPT, {"inline_keyboard": []}),
    ("regular", REGULAR_RECEIPT, RESULT_KB),
    ("quick-native", NATIVE_QUICK_RECEIPT, {"inline_keyboard": []}),
]
IDS = ["quick-sub", "regular", "quick-sub-native"]


@pytest.mark.parametrize(("kind", "receipt", "markup"), CASES, ids=IDS)
async def test_receipt_is_the_whole_message_without_progress_title(monkeypatch: pytest.MonkeyPatch, kind: str, receipt: str, markup: Any) -> None:
    tg, pm, _clock = _setup(monkeypatch)

    await _finalize(kind, pm)

    assert tg.edits == [(receipt, markup)]
    assert tg.sends == [] and tg.deletes == []


@pytest.mark.parametrize(("kind", "receipt", "markup"), CASES, ids=IDS)
async def test_heartbeat_queued_behind_slow_receipt_does_not_overwrite_it(monkeypatch: pytest.MonkeyPatch, kind: str, receipt: str, markup: Any) -> None:
    """心跳已经过了「停没停」的检查、排在锁后面；回执编辑花了 1.2 秒。以前它拿到锁时节流已过，会把回执改回「仍在处理中」。"""
    tg, pm, _clock = _setup(monkeypatch, slow_ms=1_200)
    tg.gate = asyncio.Event()

    final = asyncio.create_task(_finalize(kind, pm))
    beat = None
    try:
        await asyncio.wait_for(tg.final_entered.wait(), timeout=5)
        beat = asyncio.create_task(pm.info(HINT))
        await asyncio.sleep(0)
    finally:
        tg.gate.set()
        await asyncio.wait_for(final, timeout=5)
        if beat is not None:
            await asyncio.wait_for(beat, timeout=5)

    assert tg.edits == [(receipt, markup)]


@pytest.mark.parametrize(("kind", "receipt", "markup"), CASES, ids=IDS)
async def test_progress_updates_after_receipt_leave_it_alone(monkeypatch: pytest.MonkeyPatch, kind: str, receipt: str, markup: Any) -> None:
    """清理任务还没停掉心跳 / 超预算提示时，它们之后的每一下都不再改这条消息。"""
    tg, pm, clock = _setup(monkeypatch)

    await _finalize(kind, pm)
    clock["now"] += 4_000
    await pm.info(HINT)
    clock["now"] += 20_000
    await pm.info("已超过体验预算，将继续在后台处理并在此消息更新结果…")
    await pm.step(5, 5, "正在创建/更新订阅并投递通知", throttle_ms=0)

    assert tg.edits == [(receipt, markup)]


@pytest.mark.parametrize(("kind", "receipt", "markup", "resent_markup"), [(*CASES[0], None), (*CASES[1], RESULT_KB), (*CASES[2], None)], ids=IDS)
async def test_unclear_receipt_edit_is_resent(monkeypatch: pytest.MonkeyPatch, kind: str, receipt: str, markup: Any, resent_markup: Any) -> None:
    tg, pm, clock = _setup(monkeypatch, final=None)

    await _finalize(kind, pm)
    clock["now"] += 4_000
    await pm.info(HINT)

    assert tg.edits == [(receipt, markup)]
    assert tg.sends == [(receipt, resent_markup)]
    assert tg.deletes == [(CHAT, MID)]
