"""一条通知分几次发（图片+说明算一次，每段文字算一次）：前面已经发出去、后面一段失败时，死信只留没确认送达的部分。

以前后面一段被 Telegram 明确拒绝（4xx）时抛 ExternalServiceError，「前面已经发出去」的信息丢了：
死信看起来像整条没发，补发会把前面那几段再发一遍。现在死信记录带 partial_sent=true，
original_payload 存原 payload，payload 换成没确认送达的部分（NotificationContent 形状：text=剩余文字、
prefer_text_only=True，带原通知的 display_title/series_name），配置页补发只发剩下的。

外部副作用只有 Telegram：用按顺序返回结果的假 caller；发送管线、worker、合并、死信、配置页补发都走真实代码。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from core.exceptions.base import ExternalServiceError
from domain.models import NotificationContent
from notifier.errors import RetryableNotifyError, is_delivery_unknown, unsent_remainder
from notifier.notifiers.base import Notifier
from notifier.telegram.telegram_notifier import TelegramNotifier

# 形状和 integrations.telegram_client.tg_call_json 的返回一致
_OK = {"ok": True, "result": {"message_id": 1}, "_status": 200}
_REJECTED = {"ok": False, "error_code": 400, "description": "Bad Request: message is too long", "_status": 400}
_BAD_GATEWAY = {"ok": False, "description": "Bad Gateway", "_status": 502, "_delivery_unknown": True}

# 每段 3000 个字、用换行隔开：超过单条上限（3900），按换行切成一段一段
PART_A = "甲" * 3000
PART_B = "乙" * 3000
PART_C = "丙" * 3000
TWO_PARTS = f"{PART_A}\n{PART_B}"
THREE_PARTS = f"{PART_A}\n{PART_B}\n{PART_C}"
# 第二段带「📎 外链」：发送前 [文字](链接) 转成文字+链接实体，剩下的部分要能还原出链接
LINK_LINE = "📎 外链：[TMDB](https://www.themoviedb.org/tv/1)"
TWO_PARTS_WITH_LINK = f"{PART_A}\n{PART_B}\n{LINK_LINE}"


class _FakeTelegram:
    """假 Telegram：按顺序返回预设结果，用完就一直成功；记下每次调用。"""

    def __init__(self, *results: dict[str, Any]) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call_json(self, method: str, *, params: Any = None, files: Any = None) -> dict[str, Any]:
        self.calls.append((method, dict(params or {})))
        return dict(self.results.pop(0) if self.results else _OK)

    def texts(self) -> list[str]:
        return [str(params.get("text") or params.get("caption") or "") for _, params in self.calls]

    def link_urls(self, since: int = 0) -> list[str]:
        return [str(e.get("url")) for _, params in self.calls[since:] for e in (params.get("entities") or []) if e.get("type") == "text_link"]


def _notifier(tg: _FakeTelegram) -> TelegramNotifier:
    settings = SimpleNamespace(TG_BOT_TOKEN="synthetic-token", TG_CHAT_ID="-100123", TG_PARSE_MODE="")
    return TelegramNotifier(settings=settings, deps={"tg": tg})


def _content(text: str, **fields: Any) -> NotificationContent:
    return NotificationContent(text=text, display_title="三体 S01E01", series_name="三体", media_type="episode", **fields)


# ---- 发送管线：哪些算部分送达、剩下的是哪些 ----


@pytest.mark.asyncio
@pytest.mark.parametrize("prefer_text_only", [True, False], ids=["text_only", "text_fallback"])
async def test_a_later_part_rejected_keeps_only_the_unsent_part(prefer_text_only: bool) -> None:
    # 第二段被 Telegram 明确拒绝（4xx）：第一段已经在群里了，补发只能发第二段
    tg = _FakeTelegram(_OK, _REJECTED)

    with pytest.raises(ExternalServiceError) as caught:
        await _notifier(tg).send(_content(TWO_PARTS, prefer_text_only=prefer_text_only))

    assert len(tg.calls) == 2
    assert "前面的部分已经发出去了" in str(caught.value)
    remainder = unsent_remainder(caught.value)
    assert remainder is not None
    assert remainder["text"].strip() == PART_B
    assert remainder["prefer_text_only"] is True
    assert remainder["display_title"] == "三体 S01E01" and remainder["series_name"] == "三体"
    # 剩下的部分补发时不能再被合并通知攒进别的组
    assert "media_type" not in remainder


@pytest.mark.asyncio
async def test_photo_with_caption_counts_as_one_part() -> None:
    # 图片和说明一起发出去了，后面的文字被拒：剩下的只有那段文字
    tg = _FakeTelegram(_OK, _REJECTED)
    text = f"📺 三体 S01E01\n{PART_B}"

    with pytest.raises(ExternalServiceError) as caught:
        await _notifier(tg).send(_content(text, cover_url="https://img.example.org/poster.jpg"))

    assert [method for method, _ in tg.calls] == ["sendPhoto", "sendMessage"]
    remainder = unsent_remainder(caught.value)
    assert remainder is not None
    assert remainder["text"] == PART_B


@pytest.mark.asyncio
async def test_a_maybe_delivered_part_counts_as_not_confirmed() -> None:
    # 第二段 5xx：说不准到没到，也算没确认送达，留在剩余部分里由人核对后补发
    tg = _FakeTelegram(_OK, _BAD_GATEWAY)

    with pytest.raises(RetryableNotifyError) as caught:
        await _notifier(tg).send(_content(TWO_PARTS, prefer_text_only=True))

    assert is_delivery_unknown(caught.value)
    remainder = unsent_remainder(caught.value)
    assert remainder is not None
    assert remainder["text"].strip() == PART_B


@pytest.mark.asyncio
async def test_everything_from_the_failed_part_on_is_kept() -> None:
    tg = _FakeTelegram(_OK, _REJECTED)

    with pytest.raises(ExternalServiceError) as caught:
        await _notifier(tg).send(_content(THREE_PARTS, prefer_text_only=True))

    remainder = unsent_remainder(caught.value)
    assert remainder is not None
    assert PART_A not in remainder["text"]
    assert remainder["text"].strip() == f"{PART_B}\n{PART_C}"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [_REJECTED, _BAD_GATEWAY], ids=["rejected", "bad_gateway"])
async def test_the_rest_keeps_its_links(failure: dict[str, Any]) -> None:
    # 「📎 外链」那行的 [文字](链接) 发送前已经转成文字+链接实体：剩下的部分还原成原文写法，补发时重新转成链接
    tg = _FakeTelegram(_OK, failure)

    with pytest.raises((ExternalServiceError, RetryableNotifyError)) as caught:
        await _notifier(tg).send(_content(TWO_PARTS_WITH_LINK, prefer_text_only=True))

    remainder = unsent_remainder(caught.value)
    assert remainder is not None
    assert remainder["text"].strip() == f"{PART_B}\n{LINK_LINE}"
    assert tg.link_urls() == ["https://www.themoviedb.org/tv/1"], "第二段发的时候带着链接实体"


def test_restoring_links_round_trips_with_the_external_link_line() -> None:
    from notifier.telegram.telegram_format import extract_md_text_links_external_only, restore_md_text_links

    original = "📺 三体\n📎 外链：[TMDB](https://www.themoviedb.org/tv/1) · [维基](https://zh.wikipedia.org/wiki/三体_(电视剧))"
    plain, ents = extract_md_text_links_external_only(original)

    assert restore_md_text_links(plain, ents) == original
    assert extract_md_text_links_external_only(restore_md_text_links(plain, ents)) == (plain, ents)
    # 从链接文字中间切开时，那一个链接不还原（文字照留），后面的照样还原
    cut = plain.index("TMDB") + 2
    assert restore_md_text_links(plain, ents, start=cut) == "DB · [维基](https://zh.wikipedia.org/wiki/三体_(电视剧))"


@pytest.mark.asyncio
@pytest.mark.parametrize("first", [_REJECTED, _BAD_GATEWAY], ids=["rejected", "bad_gateway"])
async def test_a_failure_on_the_first_part_is_not_partial(first: dict[str, Any]) -> None:
    # 什么都没发出去：死信照旧存整条
    tg = _FakeTelegram(first)

    with pytest.raises((ExternalServiceError, RetryableNotifyError)) as caught:
        await _notifier(tg).send(_content(TWO_PARTS, prefer_text_only=True))

    assert len(tg.calls) == 1
    assert unsent_remainder(caught.value) is None


# ---- 死信：worker 和合并通知写下的记录 ----

# 一条 Emby 回调；_render 代替解析→渲染（不是这里要测的），得到要发的通知内容
_CALLBACK = {"Event": "library.new", "Item": {"Id": "ep-1", "Name": "第 1 集", "Type": "Episode"}}


def _render(payload: dict[str, Any], text: str = TWO_PARTS) -> NotificationContent:
    return _content(text, prefer_text_only=True, item_id=str(payload["Item"]["Id"]))


@pytest.fixture
def dl_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from settings.runtime import reload_settings

    path = tmp_path / "deadletter"
    for key, value in {
        "NOTIFIER_DEADLETTER_DIR": str(path),
        # 配置页「已处理」记在 KV（SQLite）里：每个测试用自己的库
        "TG_BOT_DB_PATH": str(tmp_path / "tg_bot.db"),
        "TG_BOT_TOKEN": "synthetic-token",
        "TG_CHAT_ID": "-100123",
        "NOTIFIER_DRY_RUN": "false",
        "NOTIFIER_TYPES": "telegram",
        "NOTIFIER_WORKER_CONCURRENCY": "1",
        "NOTIFIER_ENQUEUE_TIMEOUT": "0",
        "NOTIFIER_MAX_RETRY": "2",
        "NOTIFIER_RETRY_BACKOFF_BASE": "0.01",
        "NOTIFIER_RETRY_BACKOFF_MAX_SEC": "0.02",
        "NOTIFIER_RETRY_JITTER_RATIO": "0",
    }.items():
        monkeypatch.setenv(key, value)
    reload_settings()
    return path


def _deadletters(dl_dir: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for p in sorted(dl_dir.glob("*.jsonl")) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


async def _wait_until(predicate: Callable[[], bool], *, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("等待超时：条件一直没满足")
        await asyncio.sleep(0.01)


def _worker(notifier: Notifier, text: str = TWO_PARTS) -> Any:
    """真实 worker；handler 和生产一样：通知内容直接发，Emby 回调先生成通知内容再发。"""
    from notifier.worker import NotificationWorker

    async def handler(payload: Any) -> None:
        await notifier.send(payload if isinstance(payload, NotificationContent) else _render(payload, text))

    return NotificationWorker(handler=handler)


async def _deadletter_one_callback(dl_dir: Path, worker: Any) -> None:
    assert (await worker.enqueue(dict(_CALLBACK))).ok is True
    await _wait_until(lambda: bool(_deadletters(dl_dir)))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("second", "reason"),
    [(_REJECTED, "handler_non_retryable"), (_BAD_GATEWAY, "delivery_unknown")],
    ids=["rejected", "bad_gateway"],
)
async def test_worker_deadletter_keeps_only_the_unsent_part(dl_dir: Path, caplog: pytest.LogCaptureFixture, second: dict[str, Any], reason: str) -> None:
    tg = _FakeTelegram(_OK, second)
    worker = _worker(_notifier(tg))
    await worker.start()
    try:
        await _deadletter_one_callback(dl_dir, worker)
    finally:
        await worker.stop()

    assert len(tg.calls) == 2, "前面那段已经发出去了，不能自动重发"
    [record] = _deadletters(dl_dir)
    assert record["reason"] == reason
    assert record["partial_sent"] is True
    # 原回调留着核对；标识字段照旧取自原回调
    assert record["original_payload"]["Item"]["Id"] == "ep-1"
    assert record["item_id"] == "ep-1"
    assert record["payload"]["text"].strip() == PART_B
    assert record["payload"]["prefer_text_only"] is True
    assert record["payload"]["display_title"] == "三体 S01E01"
    assert "前面的部分已经发出去了" in record["error"]
    # 告警指向配置页补发剩下的部分
    assert any("没发出去的通知" in r.getMessage() and "剩下的部分" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_worker_deadletter_keeps_the_whole_callback_when_nothing_was_sent(dl_dir: Path) -> None:
    worker = _worker(_notifier(_FakeTelegram(_REJECTED)))
    await worker.start()
    try:
        await _deadletter_one_callback(dl_dir, worker)
    finally:
        await worker.stop()

    [record] = _deadletters(dl_dir)
    assert record["reason"] == "handler_non_retryable"
    assert "partial_sent" not in record and "original_payload" not in record
    assert record["payload"]["Item"]["Id"] == "ep-1"


def _episode(number: int) -> NotificationContent:
    # 类型、演员两行很长：合并后的那条超过单条上限，在演员这一行前面切成两段
    text = f"📺 三体 S01E0{number}\n🎭 类型：{'科幻' * 1500}\n👥 演员：{'演员' * 1500}"
    return NotificationContent(text=text, media_type="episode", series_name="三体", series_id="s-1", season_number=1, episode_number=number)


async def _deadletter_one_merged_notification(dl_dir: Path, tg: _FakeTelegram) -> None:
    from core.task_registry import TaskRegistry
    from notifier.notifiers.aggregator import AggregatingNotifier

    registry = TaskRegistry()
    aggregator = AggregatingNotifier(_notifier(tg), task_registry=registry)
    try:
        await aggregator.send(_episode(1))
        await aggregator.send(_episode(2))
        # 不等合并窗口：关闭时立即把攒着的这一组发出去
        await aggregator.aclose(timeout=2)
    finally:
        await registry.shutdown(timeout=2)


@pytest.mark.asyncio
async def test_merged_notification_deadletter_keeps_only_the_unsent_part(dl_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    tg = _FakeTelegram(_OK, _BAD_GATEWAY)

    await _deadletter_one_merged_notification(dl_dir, tg)

    assert len(tg.calls) == 2, "前面那段已经发出去了，不能自动重发"
    [record] = _deadletters(dl_dir)
    assert record["reason"] == "aggregate_delivery_unknown"
    assert record["kind"] == "aggregate_notification"
    assert record["partial_sent"] is True
    # 恢复格式不变：schema / delivery_id 照旧，只有 content 换成剩下的部分；整条成品在 original_payload
    rest, whole = record["payload"], record["original_payload"]
    assert rest["schema"] == whole["schema"] == "notification_content.v1"
    assert rest["delivery_id"] == whole["delivery_id"]
    assert "批量入库" in whole["content"]["text"]
    assert "批量入库" not in rest["content"]["text"]
    assert "👥 演员" in rest["content"]["text"]
    assert rest["content"]["display_title"] == whole["content"]["display_title"]
    assert rest["content"]["prefer_text_only"] is True
    assert any("没发出去的通知" in r.getMessage() and "剩下的部分" in r.getMessage() for r in caplog.records)


# ---- 配置页补发（services.deadletter.usecases 的公开函数）：只发剩下的部分 ----


@pytest.mark.asyncio
async def test_resending_a_partly_delivered_callback_sends_only_the_rest(dl_dir: Path) -> None:
    from services.deadletter import usecases

    tg = _FakeTelegram(_OK, _REJECTED)
    worker = _worker(_notifier(tg))
    await worker.start()
    try:
        await _deadletter_one_callback(dl_dir, worker)
        [item] = usecases.list_deadletters()["items"]
        assert item["replay"] == "content"
        assert item["title"] == "三体 S01E01"
        sent_before = len(tg.calls)

        result = await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_worker=worker)), item["id"], user="admin")
        await _wait_until(lambda: len(tg.calls) > sent_before)
    finally:
        await worker.stop()

    assert result == {"ok": True, "action": "requeued"}
    assert [text.strip() for text in tg.texts()[sent_before:]] == [PART_B], "第一段已经在群里了，补发只发第二段"


@pytest.mark.asyncio
async def test_resending_the_rest_keeps_its_links(dl_dir: Path) -> None:
    # 配置页补发剩下的部分：「📎 外链」那行照样是可点的链接，不是只剩文字
    from services.deadletter import usecases

    tg = _FakeTelegram(_OK, _REJECTED)
    worker = _worker(_notifier(tg), text=TWO_PARTS_WITH_LINK)
    await worker.start()
    try:
        await _deadletter_one_callback(dl_dir, worker)
        [item] = usecases.list_deadletters()["items"]
        sent_before = len(tg.calls)
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_worker=worker)), item["id"], user="admin")
        await _wait_until(lambda: len(tg.calls) > sent_before)
    finally:
        await worker.stop()

    assert [text.strip() for text in tg.texts()[sent_before:]] == [f"{PART_B}\n📎 外链：TMDB"]
    assert tg.link_urls(since=sent_before) == ["https://www.themoviedb.org/tv/1"]


@pytest.mark.asyncio
async def test_resending_a_partly_delivered_merged_notification_sends_only_the_rest(dl_dir: Path) -> None:
    from notifier.notifiers.registry import NotifierRegistry
    from services.deadletter import usecases

    tg = _FakeTelegram(_OK, _BAD_GATEWAY)
    await _deadletter_one_merged_notification(dl_dir, tg)
    [item] = usecases.list_deadletters()["items"]
    assert item["replay"] == "aggregate"
    assert item["maybe_delivered"] is True
    sent_before = len(tg.calls)

    # 配置页补发按当前配置建渠道：注册表里注入同一个假 Telegram
    registry = NotifierRegistry()
    registry.set_deps(tg=tg)
    result = await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_registry=registry)), item["id"], user="admin")

    assert result == {"ok": True, "action": "resent"}
    resent = tg.texts()[sent_before:]
    assert len(resent) == 1
    assert "👥 演员" in resent[0] and "批量入库" not in resent[0]


# ---- 发送途中被取消（服务退出、强制停止）：前面的部分已经发出去了也只记剩下的部分；取消原样往外抛 ----


class _HangingTelegram(_FakeTelegram):
    """第一段照常成功，后面的一直等（被取消时正在发）。"""

    async def call_json(self, method: str, *, params: Any = None, files: Any = None) -> dict[str, Any]:
        if self.calls:
            self.calls.append((method, dict(params or {})))
            await asyncio.Event().wait()
        return await super().call_json(method, params=params, files=files)


class _CancelledTelegram(_FakeTelegram):
    """第一段照常成功，第二段发到一半被取消：Task.cancel 就是把 CancelledError 抛进正在等的这一步。"""

    async def call_json(self, method: str, *, params: Any = None, files: Any = None) -> dict[str, Any]:
        if self.calls:
            self.calls.append((method, dict(params or {})))
            raise asyncio.CancelledError()
        return await super().call_json(method, params=params, files=files)


@pytest.mark.asyncio
async def test_a_send_cancelled_after_the_first_part_keeps_the_rest_and_propagates() -> None:
    tg = _CancelledTelegram()

    with pytest.raises(asyncio.CancelledError) as caught:
        await _notifier(tg).send(_content(TWO_PARTS, prefer_text_only=True))

    assert len(tg.calls) == 2
    remainder = unsent_remainder(caught.value)
    assert remainder is not None
    assert remainder["text"].strip() == PART_B
    assert remainder["display_title"] == "三体 S01E01"


@pytest.mark.asyncio
async def test_merged_notification_cancelled_mid_send_keeps_only_the_rest(dl_dir: Path) -> None:
    # 退出时 aclose 有时限（bootstrap 8 秒）：到点取消正在发的这一组，前面的分段已经在群里了
    from core.task_registry import TaskRegistry
    from notifier.notifiers.aggregator import AggregatingNotifier

    tg = _HangingTelegram()
    registry = TaskRegistry()
    aggregator = AggregatingNotifier(_notifier(tg), task_registry=registry)
    try:
        await aggregator.send(_episode(1))
        await aggregator.send(_episode(2))
        await asyncio.wait_for(aggregator.aclose(timeout=0.2), timeout=2)
    finally:
        await registry.shutdown(timeout=2)

    assert len(tg.calls) == 2
    [record] = _deadletters(dl_dir)
    # 正在发的那一段说不准到没到：按送达不明记，补发前要先去 TG 核对
    assert record["reason"] == "aggregate_delivery_unknown"
    assert record["partial_sent"] is True
    # 合并通知的死信不抄异常正文，只记类型
    assert record["payload"]["failure"]["error_type"] == "RetryableNotifyError"
    assert "批量入库" in record["original_payload"]["content"]["text"]
    assert "批量入库" not in record["payload"]["content"]["text"] and "👥 演员" in record["payload"]["content"]["text"]


@pytest.mark.asyncio
async def test_worker_cancelled_mid_send_keeps_only_the_rest(dl_dir: Path) -> None:
    # 强制停止（stop() 放不进停止信号时、进程退出时）会直接取消 worker 任务：正在发的这条前面已经出去了，剩下的要记进死信
    tg = _HangingTelegram()
    worker = _worker(_notifier(tg))
    await worker.start()
    assert (await worker.enqueue(dict(_CALLBACK))).ok is True
    await _wait_until(lambda: len(tg.calls) == 2)

    for task in worker._workers:
        task.cancel()
    # 取消被吞掉的话 worker 会回去等下一条，这里就会超时
    await asyncio.wait_for(asyncio.gather(*worker._workers, return_exceptions=True), timeout=5)

    assert all(task.cancelled() for task in worker._workers), "取消要原样往外抛，worker 任务应以取消结束"
    [record] = _deadletters(dl_dir)
    assert record["reason"] == "delivery_unknown"
    assert record["partial_sent"] is True
    assert "被取消" in record["error"]
    assert record["original_payload"]["Item"]["Id"] == "ep-1"
    assert record["payload"]["text"].strip() == PART_B
    assert record["payload"]["display_title"] == "三体 S01E01"


@pytest.mark.asyncio
@pytest.mark.parametrize("parallel", [False, True], ids=["sequential", "parallel"])
async def test_worker_cancelled_mid_send_next_to_dry_run_keeps_only_the_rest(dl_dir: Path, parallel: bool) -> None:
    # NOTIFIER_TYPES=telegram,dummy：dummy 只写日志，结果要和只配 telegram 一样。
    # 并行时 gather 往外抛的是它新建的 CancelledError，telegram 挂在原来那个上的「剩下的部分」不能丢
    from notifier.notifiers.base import DummyNotifier
    from notifier.notifiers.composite import CompositeNotifier

    tg = _HangingTelegram()
    telegram = _notifier(tg)
    telegram._notifier_type = "telegram"  # type: ignore[attr-defined]
    dry_run = DummyNotifier()
    dry_run._notifier_type = "dummy"  # type: ignore[attr-defined]
    worker = _worker(CompositeNotifier([telegram, dry_run], parallel=parallel, require_all=True, timeout_sec=30))
    await worker.start()
    assert (await worker.enqueue(dict(_CALLBACK))).ok is True
    await _wait_until(lambda: len(tg.calls) == 2)

    for task in worker._workers:
        task.cancel()
    await asyncio.wait_for(asyncio.gather(*worker._workers, return_exceptions=True), timeout=5)

    assert all(task.cancelled() for task in worker._workers), "取消要原样往外抛，worker 任务应以取消结束"
    [record] = _deadletters(dl_dir)
    assert record["reason"] == "delivery_unknown"
    assert record["partial_sent"] is True
    assert record["original_payload"]["Item"]["Id"] == "ep-1"
    assert record["payload"]["text"].strip() == PART_B
    assert record["payload"]["display_title"] == "三体 S01E01"
