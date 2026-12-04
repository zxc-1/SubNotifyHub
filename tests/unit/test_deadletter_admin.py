"""死信处理（services/deadletter/usecases.py + admin/routes_deadletter.py）。

送达不明、重试用完的通知写进 /data/deadletter/notify_deadletter_YYYYMMDD.jsonl；以前只能进容器跑
tools.replay_deadletter。配置页「通知器」面板列出来，逐条补发或标记已处理。
外部副作用只有发 TG：合并通知的补发渠道用假的，单条补发只看有没有进 worker 队列。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest

from core.runtime_env import get_env_path


@pytest.fixture
def dl_dir(monkeypatch) -> Path:
    from settings.runtime import reload_settings

    root = get_env_path().parent
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(root / "deadletter"))
    # 「已处理」记在 KV（SQLite）里：每个测试用自己的库
    monkeypatch.setenv("TG_BOT_DB_PATH", str(root / "tg_bot.db"))
    # 补发前要能建出能用的通知渠道：给一套假的 TG 配置（不会真的发，发送都在各用例里替换掉）
    monkeypatch.setenv("TG_BOT_TOKEN", "123456:fake-token-for-tests")
    monkeypatch.setenv("TG_CHAT_ID", "-1000000000001")
    monkeypatch.setenv("NOTIFIER_DRY_RUN", "0")
    reload_settings()
    path = root / "deadletter"
    path.mkdir()
    return path


def _write(dl_dir: Path, day: str, *records: dict[str, Any]) -> None:
    with (dl_dir / f"notify_deadletter_{day}.jsonl").open("a", encoding="utf-8") as handle:
        for rec in records:
            handle.write(json.dumps(rec, ensure_ascii=False) + "\n")


WEBHOOK = {
    "ts": 1761800000,
    "reason": "delivery_unknown",
    "trace_id": "t-webhook",
    "kind": "webhook",
    "attempts": 1,
    "item_name": "沙丘 2",
    "error": "ReadTimeout",
    "payload": {"Event": "library.new", "Item": {"Id": "42", "Name": "沙丘 2"}, "_trace_id": "t-webhook", "_kind": "webhook"},
}
# 合并通知的死信：AggregationDelivery 写的恢复格式，成品在 payload.content 里
AGGREGATE = {
    "ts": 1761803600,
    "reason": "aggregate_delivery_unknown",
    "trace_id": "",
    "kind": "aggregate_notification",
    "attempts": 2,
    "payload": {
        "schema": "notification_content.v1",
        "delivery_id": "d-agg",
        "content": {"text": "📺 三体 S01E01-E03", "display_title": "三体", "series_name": "三体"},
    },
}
DIRECT = {
    "ts": 1761801000,
    "reason": "max_retries_exceeded",
    "trace_id": "t-direct",
    "kind": "",
    "attempts": 4,
    "payload": {"text": "MediaHelp：订阅已添加"},
}


def _pending(dl_dir: Path) -> dict[str, dict[str, Any]]:
    from services.deadletter import usecases

    return {item["reason"]: item for item in usecases.list_deadletters()["items"]}


def test_list_shows_newest_first_with_readable_reasons_and_no_payload(dl_dir: Path) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261029", WEBHOOK)
    _write(dl_dir, "20261030", DIRECT, AGGREGATE)

    data = usecases.list_deadletters()

    assert [item["reason"] for item in data["items"]] == ["aggregate_delivery_unknown", "max_retries_exceeded", "delivery_unknown"]
    assert data["pending"] == 3 and data["truncated"] is False
    by_reason = {item["reason"]: item for item in data["items"]}
    assert by_reason["aggregate_delivery_unknown"]["title"] == "三体"
    assert by_reason["delivery_unknown"]["title"] == "沙丘 2"
    # 送达不明的要先去 TG 核对，免得补发出第二条
    assert by_reason["delivery_unknown"]["maybe_delivered"] is True
    assert by_reason["max_retries_exceeded"]["maybe_delivered"] is False
    assert "可能已经送到" in by_reason["delivery_unknown"]["reason_text"]
    assert {item["replay"] for item in data["items"]} == {"aggregate", "content", "webhook"}
    # 列表不带原始回调内容
    assert all("payload" not in item for item in data["items"])


def test_dismissed_record_is_hidden_unless_asked_for(dl_dir: Path) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261030", WEBHOOK, DIRECT)
    target = _pending(dl_dir)["delivery_unknown"]["id"]

    usecases.dismiss_deadletter(target, user="admin")

    assert [item["reason"] for item in usecases.list_deadletters()["items"]] == ["max_retries_exceeded"]
    everything = {item["id"]: item for item in usecases.list_deadletters(include_handled=True)["items"]}
    assert everything[target]["handled"]["action"] == "dismissed"
    assert everything[target]["handled"]["user"] == "admin"
    assert usecases.list_deadletters()["pending"] == 1


class _Worker:
    def __init__(self, accept: bool = True) -> None:
        self.requeued: list[Any] = []
        self.accept = accept

    def requeue_for_replay(self, payload: Any) -> bool:
        self.requeued.append(payload)
        return self.accept


@pytest.mark.asyncio
async def test_replaying_a_webhook_record_puts_its_payload_back_on_the_queue(dl_dir: Path) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261030", WEBHOOK)
    worker = _Worker()
    app = SimpleNamespace(state=SimpleNamespace(notifier_worker=worker))

    result = await usecases.replay_deadletter(app, _pending(dl_dir)["delivery_unknown"]["id"], user="admin")

    assert result == {"ok": True, "action": "requeued"}
    assert len(worker.requeued) == 1
    assert worker.requeued[0]["Item"] == {"Id": "42", "Name": "沙丘 2"}
    assert usecases.list_deadletters()["pending"] == 0


@pytest.mark.asyncio
async def test_direct_notification_content_is_requeued_as_content_not_as_a_webhook(dl_dir: Path) -> None:
    # MediaHelp 这类直接推送的通知：以前工具补不了；按通知内容放回队列，worker 直接发
    from domain.models import NotificationContent
    from services.deadletter import usecases

    _write(dl_dir, "20261030", DIRECT)
    worker = _Worker()
    app = SimpleNamespace(state=SimpleNamespace(notifier_worker=worker))

    await usecases.replay_deadletter(app, _pending(dl_dir)["max_retries_exceeded"]["id"], user="admin")

    assert isinstance(worker.requeued[0], NotificationContent)
    assert worker.requeued[0].text == "MediaHelp：订阅已添加"


@pytest.mark.asyncio
async def test_notification_content_written_by_the_worker_is_requeued_as_content(dl_dir: Path) -> None:
    # worker 写死信时整个 NotificationContent 都存下来了，带着值为空的 event 等字段：不能因为有 event 这个键就当成 Emby 回调，
    # 按回调补发会走解析流程、生成不出内容，悄悄丢掉还标记成已补发
    from domain.models import NotificationContent
    from notifier.worker_deadletter import write_deadletter
    from notifier.worker_types import TaskEnvelope
    from services.deadletter import usecases

    write_deadletter(reason="max_retries_exceeded", env=TaskEnvelope(payload=NotificationContent(text="MediaHelp：订阅已添加"), attempts=4))
    worker = _Worker()
    app = SimpleNamespace(state=SimpleNamespace(notifier_worker=worker))
    [item] = usecases.list_deadletters()["items"]
    assert item["replay"] == "content"

    await usecases.replay_deadletter(app, item["id"], user="admin")

    assert isinstance(worker.requeued[0], NotificationContent)
    assert worker.requeued[0].text == "MediaHelp：订阅已添加"


def test_rendered_notification_content_with_an_event_is_still_replayed_as_content(dl_dir: Path) -> None:
    # 渲染好的入库通知带着 event（library.new）和 media_key：有 text 就是通知内容，不是 Emby 回调
    from domain.models import NotificationContent
    from notifier.worker_deadletter import write_deadletter
    from notifier.worker_types import TaskEnvelope

    content = NotificationContent(text="📺 三体 S01E01", event="library.new", media_key="tv:1:1:1", display_title="三体 S01E01")
    write_deadletter(reason="max_retries_exceeded", env=TaskEnvelope(payload=content, attempts=4))

    assert _pending(dl_dir)["max_retries_exceeded"]["replay"] == "content"


def test_a_payload_whose_webhook_keys_are_all_empty_is_not_replayed_as_a_webhook(dl_dir: Path) -> None:
    # 只看「有没有这个键」：值全是空的也会被当成 Emby 回调，补发时解析不出内容
    empty = {"ts": 1761802000, "reason": "max_retries_exceeded", "kind": "", "payload": {"Item": None, "Event": "", "event": None, "NotificationType": None}}
    _write(dl_dir, "20261030", empty)

    assert _pending(dl_dir)["max_retries_exceeded"]["replay"] == "none"


@pytest.mark.asyncio
async def test_replay_refuses_when_the_queue_is_not_running_or_full(dl_dir: Path) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261030", WEBHOOK)
    target = _pending(dl_dir)["delivery_unknown"]["id"]

    with pytest.raises(usecases.DeadletterReplayError, match="通知队列"):
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_worker=None)), target, user="admin")
    with pytest.raises(usecases.DeadletterReplayError, match="队列已满"):
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_worker=_Worker(accept=False))), target, user="admin")
    # 没补发成功：仍在待处理里
    assert usecases.list_deadletters()["pending"] == 1


@pytest.mark.asyncio
async def test_merged_notification_is_resent_straight_to_the_channel(dl_dir: Path, monkeypatch) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    sent: list[str] = []

    class _Channel:
        async def send(self, content) -> None:
            sent.append(content.text)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Channel())

    result = await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_delivery_unknown"]["id"], user="admin")

    assert result == {"ok": True, "action": "resent"}
    assert sent == ["📺 三体 S01E01-E03"]
    assert usecases.list_deadletters()["pending"] == 0


@pytest.mark.asyncio
async def test_failed_resend_keeps_the_record_pending(dl_dir: Path, monkeypatch) -> None:
    from notifier.errors import RetryableNotifyError
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)

    class _Down:
        async def send(self, content) -> None:
            raise RetryableNotifyError("telegram 502", not_delivered=True)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Down())

    with pytest.raises(usecases.DeadletterReplayError, match="telegram 502"):
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_delivery_unknown"]["id"], user="admin")
    assert usecases.list_deadletters()["pending"] == 1


@pytest.mark.asyncio
async def test_resend_is_refused_in_dry_run_mode(dl_dir: Path, monkeypatch) -> None:
    # 演练模式什么都不发：照常跑会显示「已补发」，其实没发
    from services.deadletter import usecases
    from settings.runtime import reload_settings

    _write(dl_dir, "20261030", AGGREGATE)
    monkeypatch.setenv("NOTIFIER_DRY_RUN", "1")
    reload_settings()

    with pytest.raises(usecases.DeadletterReplayError, match="演练模式"):
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_delivery_unknown"]["id"], user="admin")


def test_record_with_a_unicode_line_separator_is_still_listed_and_found(dl_dir: Path) -> None:
    # 死信按 ensure_ascii=False 写：简介里带 U+2028 时原样落盘；str.splitlines() 会把这一行劈成两段坏 JSON，这条就丢了
    from services.deadletter import usecases

    odd = {**DIRECT, "payload": {"text": "MediaHelp：订阅已添加\u2028第二行"}}
    _write(dl_dir, "20261030", odd, WEBHOOK)

    data = usecases.list_deadletters()

    assert data["pending"] == 2
    target = next(item["id"] for item in data["items"] if item["reason"] == "max_retries_exceeded")
    usecases.dismiss_deadletter(target, user="admin")
    assert usecases.list_deadletters()["pending"] == 1


@pytest.mark.asyncio
async def test_resend_rejected_by_the_channel_is_a_replay_error_and_stays_pending(dl_dir: Path, monkeypatch) -> None:
    # Telegram 明确拒绝（4xx）抛的是 ExternalServiceError（不是 RuntimeError）：以前漏到全局处理器成了 502
    from core.exceptions.base import ExternalServiceError
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)

    class _Rejects:
        async def send(self, content) -> None:
            raise ExternalServiceError("Telegram sendMessage failed: Bad Request: chat not found")

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Rejects())

    with pytest.raises(usecases.DeadletterReplayError, match="chat not found") as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_delivery_unknown"]["id"], user="admin")
    assert caught.value.code == "DEADLETTER_REPLAY_FAILED"
    # 页面原样显示 DEADLETTER_REPLAY_FAILED 的消息：渠道原话前面要说清是补发失败
    assert str(caught.value).startswith("补发失败：Telegram sendMessage failed")
    assert usecases.list_deadletters()["pending"] == 1


@pytest.mark.asyncio
async def test_resend_with_an_unknown_outcome_asks_to_check_tg_before_trying_again(dl_dir: Path, monkeypatch) -> None:
    # 补发时又超时 / 5xx：可能已经到了。不能当成「没发出去」，否则再点一次不会再确认，群里出现两条
    from notifier.errors import RetryableNotifyError
    from services.deadletter import usecases

    flushed = {**AGGREGATE, "reason": "aggregate_non_retryable"}
    _write(dl_dir, "20261030", flushed)
    target = _pending(dl_dir)["aggregate_non_retryable"]["id"]
    assert _pending(dl_dir)["aggregate_non_retryable"]["maybe_delivered"] is False

    class _TimesOut:
        async def send(self, content) -> None:
            raise RetryableNotifyError("Telegram 网络异常：ReadTimeout", not_delivered=False)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _TimesOut())

    with pytest.raises(usecases.DeadletterReplayError, match="TG") as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), target, user="admin")

    assert caught.value.code == "DEADLETTER_RESEND_UNKNOWN"
    item = _pending(dl_dir)["aggregate_non_retryable"]
    assert item["handled"] is None
    assert item["maybe_delivered"] is True
    assert "补发" in item["reason_text"]


@pytest.mark.asyncio
async def test_resend_with_a_broken_channel_config_is_a_replay_error(dl_dir: Path, monkeypatch) -> None:
    from services.deadletter import usecases
    from settings.runtime import reload_settings

    _write(dl_dir, "20261030", AGGREGATE)
    monkeypatch.setenv("NOTIFIER_DRY_RUN", "0")
    monkeypatch.setenv("NOTIFIER_TYPES", "nosuchchannel")
    monkeypatch.setenv("NOTIFIER_STRICT", "1")
    reload_settings()

    with pytest.raises(usecases.DeadletterReplayError, match="nosuchchannel"):
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_delivery_unknown"]["id"], user="admin")
    assert usecases.list_deadletters()["pending"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("record", ["aggregate", "webhook"])
async def test_replay_is_refused_while_telegram_is_not_configured(dl_dir: Path, monkeypatch, record: str) -> None:
    # 以前：合并通知把渠道的英文原话透传给页面；单条通知照样排队，记成「已重新排队」，过一会儿又多一条死信
    from services.deadletter import usecases
    from settings.runtime import reload_settings

    _write(dl_dir, "20261030", AGGREGATE if record == "aggregate" else WEBHOOK)
    monkeypatch.setenv("TG_BOT_TOKEN", "")
    monkeypatch.setenv("TG_CHAT_ID", "")
    reload_settings()
    worker = _Worker()
    target = next(iter(_pending(dl_dir).values()))["id"]

    with pytest.raises(usecases.DeadletterReplayError, match="Telegram 机器人还没配好") as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_worker=worker)), target, user="admin")
    assert caught.value.code == "DEADLETTER_REPLAY_FAILED"
    assert "TG_BOT_TOKEN" in str(caught.value) and "missing" not in str(caught.value)
    assert worker.requeued == []
    assert usecases.list_deadletters()["pending"] == 1


@pytest.mark.asyncio
async def test_replay_names_only_the_telegram_setting_that_is_missing(dl_dir: Path, monkeypatch) -> None:
    from services.deadletter import usecases
    from settings.runtime import reload_settings

    _write(dl_dir, "20261030", WEBHOOK)
    monkeypatch.setenv("TG_CHAT_ID", "")
    reload_settings()
    target = _pending(dl_dir)["delivery_unknown"]["id"]

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_worker=_Worker())), target, user="admin")
    assert "缺 TG_CHAT_ID" in str(caught.value) and "TG_BOT_TOKEN" not in str(caught.value)


@pytest.mark.asyncio
async def test_requeue_is_refused_in_dry_run_mode(dl_dir: Path, monkeypatch) -> None:
    # 演练模式什么都不发：单条通知照常排队会记成「已重新排队」，其实没发
    from services.deadletter import usecases
    from settings.runtime import reload_settings

    _write(dl_dir, "20261030", WEBHOOK)
    monkeypatch.setenv("NOTIFIER_DRY_RUN", "1")
    reload_settings()
    worker = _Worker()
    target = _pending(dl_dir)["delivery_unknown"]["id"]

    with pytest.raises(usecases.DeadletterReplayError, match="演练模式"):
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace(notifier_worker=worker)), target, user="admin")
    assert worker.requeued == []
    assert usecases.list_deadletters()["pending"] == 1


@pytest.mark.asyncio
async def test_a_record_already_handled_is_not_replayed_again(dl_dir: Path, monkeypatch) -> None:
    # 两个标签页：一个已经补发，另一个还显示「补发」按钮
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    target = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]
    sent: list[str] = []

    class _Channel:
        async def send(self, content) -> None:
            sent.append(content.text)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Channel())
    app = SimpleNamespace(state=SimpleNamespace())
    await usecases.replay_deadletter(app, target, user="admin")

    with pytest.raises(usecases.DeadletterReplayError, match="已经") as caught:
        await usecases.replay_deadletter(app, target, user="admin")
    assert caught.value.code == "DEADLETTER_ALREADY_HANDLED"
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_two_replays_of_the_same_record_at_once_send_only_once(dl_dir: Path, monkeypatch) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    target = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]
    sent: list[str] = []
    release = asyncio.Event()

    class _Slow:
        async def send(self, content) -> None:
            sent.append(content.text)
            await release.wait()

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Slow())
    app = SimpleNamespace(state=SimpleNamespace())
    first = asyncio.create_task(usecases.replay_deadletter(app, target, user="admin"))
    for _ in range(50):
        if sent:
            break
        await asyncio.sleep(0.01)
    assert sent, "第一次补发没开始"

    try:
        with pytest.raises(usecases.DeadletterReplayError, match="正在补发") as caught:
            await asyncio.wait_for(usecases.replay_deadletter(app, target, user="admin"), timeout=2)
        assert caught.value.code == "DEADLETTER_REPLAY_BUSY"
    finally:
        release.set()
        await first
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_dismissing_a_record_that_was_already_resent_keeps_the_resend(dl_dir: Path, monkeypatch) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    target = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]

    class _Channel:
        async def send(self, content) -> None:
            return None

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Channel())
    await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), target, user="admin")

    usecases.dismiss_deadletter(target, user="other")

    handled = {item["id"]: item for item in usecases.list_deadletters(include_handled=True)["items"]}[target]["handled"]
    assert handled["action"] == "resent" and handled["user"] == "admin"


@pytest.mark.asyncio
async def test_a_channel_timeout_during_resend_counts_as_maybe_delivered(dl_dir: Path, monkeypatch) -> None:
    # 多渠道发送给每个渠道限时（asyncio.wait_for）：超时抛的是裸 TimeoutError，请求可能已经到了 TG
    from notifier.notifiers.composite import CompositeNotifier
    from services.deadletter import usecases

    flushed = {**AGGREGATE, "reason": "aggregate_non_retryable"}
    _write(dl_dir, "20261030", flushed)

    class _Slow:
        async def send(self, content) -> None:
            await asyncio.sleep(5)

    class _Fast:
        async def send(self, content) -> None:
            return None

    channel = CompositeNotifier([_Slow(), _Fast()], timeout_sec=0.05)
    monkeypatch.setattr(usecases, "_replay_channel", lambda app: channel)

    with pytest.raises(usecases.DeadletterReplayError, match="秒内发完") as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_non_retryable"]["id"], user="admin")
    assert caught.value.code == "DEADLETTER_RESEND_UNKNOWN"
    assert _pending(dl_dir)["aggregate_non_retryable"]["maybe_delivered"] is True


@pytest.mark.asyncio
async def test_a_resend_that_takes_too_long_stops_waiting_and_counts_as_maybe_delivered(dl_dir: Path, monkeypatch) -> None:
    # 补发有总时限：不能让这一条一直「正在补发」，前端也要在它之前拿到结果
    from services.deadletter import usecases

    flushed = {**AGGREGATE, "reason": "aggregate_non_retryable"}
    _write(dl_dir, "20261030", flushed)
    monkeypatch.setattr(usecases, "_RESEND_TIMEOUT_SEC", 0.05)

    class _Stuck:
        async def send(self, content) -> None:
            await asyncio.sleep(2)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Stuck())

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await asyncio.wait_for(
            usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_non_retryable"]["id"], user="admin"),
            timeout=1,
        )
    assert caught.value.code == "DEADLETTER_RESEND_UNKNOWN"
    assert "秒没发完" in str(caught.value) and "TimeoutError" not in str(caught.value)
    assert _pending(dl_dir)["aggregate_non_retryable"]["maybe_delivered"] is True


@pytest.mark.asyncio
async def test_resend_interrupted_midway_is_recorded_as_maybe_delivered(dl_dir: Path, monkeypatch) -> None:
    # 请求被打断（服务在停）：可能已经到了 TG，下次补发要先核对；也不能一直卡在「正在补发」
    from services.deadletter import usecases

    flushed = {**AGGREGATE, "reason": "aggregate_non_retryable"}
    _write(dl_dir, "20261030", flushed)
    target = _pending(dl_dir)["aggregate_non_retryable"]["id"]
    started = asyncio.Event()

    class _Hangs:
        async def send(self, content) -> None:
            started.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Hangs())
    app = SimpleNamespace(state=SimpleNamespace())
    task = asyncio.create_task(usecases.replay_deadletter(app, target, user="admin"))
    await asyncio.wait_for(started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    item = _pending(dl_dir)["aggregate_non_retryable"]
    assert item["handled"] is None and item["maybe_delivered"] is True

    class _Channel:
        async def send(self, content) -> None:
            return None

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Channel())
    assert await usecases.replay_deadletter(app, target, user="admin") == {"ok": True, "action": "resent"}


@pytest.mark.asyncio
async def test_after_an_unknown_resend_the_record_can_still_be_resent_or_dismissed(dl_dir: Path, monkeypatch) -> None:
    # 结果不明只是提示先核对：核对后没收到可以再补发，收到了可以标记处理
    from notifier.errors import RetryableNotifyError
    from services.deadletter import usecases

    flushed = {**AGGREGATE, "reason": "aggregate_non_retryable"}
    _write(dl_dir, "20261030", AGGREGATE, flushed)
    ids = {reason: item["id"] for reason, item in _pending(dl_dir).items()}
    sent: list[str] = []
    state = {"down": True}

    class _Flaky:
        async def send(self, content) -> None:
            if state["down"]:
                raise RetryableNotifyError("Telegram transient failure status=502", not_delivered=False)
            sent.append(content.text)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Flaky())
    app = SimpleNamespace(state=SimpleNamespace())
    for record_id in ids.values():
        with pytest.raises(usecases.DeadletterReplayError):
            await usecases.replay_deadletter(app, record_id, user="admin")
    state["down"] = False

    assert await usecases.replay_deadletter(app, ids["aggregate_delivery_unknown"], user="admin") == {"ok": True, "action": "resent"}
    usecases.dismiss_deadletter(ids["aggregate_non_retryable"], user="admin")

    assert sent == ["📺 三体 S01E01-E03"]
    assert usecases.list_deadletters()["pending"] == 0


_GATEWAY_HTML = "Telegram transient failure status=502: <html>\n<head><title>502 Bad Gateway</title></head>\n<body>502 Bad Gateway</body></html>"


def test_listed_error_drops_gateway_html(dl_dir: Path) -> None:
    # 网关回的是整页 HTML：原样显示是一串标签
    from services.deadletter import usecases

    _write(dl_dir, "20261030", {**DIRECT, "error": _GATEWAY_HTML})

    item = usecases.list_deadletters()["items"][0]

    assert "<" not in item["error"] and "\n" not in item["error"]
    assert item["error"].startswith("Telegram transient failure status=502: 502 Bad Gateway")


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["aggregate_delivery_unknown", "aggregate_non_retryable"])
async def test_unknown_resend_reads_cleanly_and_says_check_tg_once(dl_dir: Path, monkeypatch, reason: str) -> None:
    from notifier.errors import RetryableNotifyError
    from services.deadletter import usecases

    _write(dl_dir, "20261030", {**AGGREGATE, "reason": reason})
    target = _pending(dl_dir)[reason]["id"]

    class _Gateway:
        async def send(self, content) -> None:
            raise RetryableNotifyError(_GATEWAY_HTML, not_delivered=False)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Gateway())

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), target, user="admin")
    assert caught.value.code == "DEADLETTER_RESEND_UNKNOWN"
    assert "<" not in str(caught.value) and "502 Bad Gateway" in str(caught.value)
    reason_text = usecases.list_deadletters()["items"][0]["reason_text"]
    # 原因本来就写了「可能已经送到，先去 TG 核对」的，不再重复一遍
    assert reason_text.count("先去 TG 核对") == 1
    assert "上次补发结果" in reason_text and "不明" in reason_text


@pytest.mark.asyncio
async def test_failed_resend_message_drops_gateway_html(dl_dir: Path, monkeypatch) -> None:
    from notifier.errors import RetryableNotifyError
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)

    class _Down:
        async def send(self, content) -> None:
            raise RetryableNotifyError(_GATEWAY_HTML, not_delivered=True)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Down())

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), _pending(dl_dir)["aggregate_delivery_unknown"]["id"], user="admin")
    assert str(caught.value) == "补发失败：Telegram transient failure status=502: 502 Bad Gateway 502 Bad Gateway"


_PARTIAL = {
    **AGGREGATE,
    "reason": "aggregate_non_retryable",
    "partial_sent": True,
    "original_payload": {**AGGREGATE["payload"], "content": {"text": "📺 三体 S01E01-E03\n第一段\n第二段", "display_title": "三体"}},
    "payload": {**AGGREGATE["payload"], "content": {"text": "第二段", "prefer_text_only": True, "display_title": "三体"}},
}


def test_partly_sent_record_says_so_and_is_titled_from_the_remainder(dl_dir: Path) -> None:
    # notifier 写的「前面的部分已经发出去了」死信：payload 只剩没确认送达的部分
    from services.deadletter import usecases

    _write(dl_dir, "20261030", _PARTIAL, DIRECT)

    items = {item["reason"]: item for item in usecases.list_deadletters()["items"]}

    assert items["aggregate_non_retryable"]["partial_sent"] is True
    assert items["aggregate_non_retryable"]["title"] == "三体"
    assert items["max_retries_exceeded"]["partial_sent"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("not_delivered", [True, False])
async def test_resend_that_again_gets_only_partway_keeps_just_the_rest(dl_dir: Path, monkeypatch, not_delivered: bool) -> None:
    # 合并通知补发又只发出去一部分：以前只记「补发结果不明」、整条留着，再点补发会把这次发出去的部分再发一遍
    from notifier.errors import RetryableNotifyError, mark_unsent_remainder
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    old_id = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]

    class _Partway:
        async def send(self, content) -> None:
            raise mark_unsent_remainder(RetryableNotifyError("telegram 502 on part 2", not_delivered=not_delivered), text="剩下的第二段")

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Partway())

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin")
    assert caught.value.code == "DEADLETTER_PARTIALLY_RESENT"
    assert "前面的部分已经发出去了" in str(caught.value)
    assert ("先去 TG 核对" in str(caught.value)) is (not not_delivered)

    data = usecases.list_deadletters()
    assert data["pending"] == 1
    remaining = data["items"][0]
    assert remaining["id"] != old_id and remaining["partial_sent"] is True and remaining["title"] == "三体"
    assert remaining["reason"] == ("aggregate_non_retryable" if not_delivered else "aggregate_delivery_unknown")
    assert remaining["maybe_delivered"] is (not not_delivered)
    assert remaining["attempts"] == AGGREGATE["attempts"] + 1
    handled = {item["id"]: item["handled"] for item in usecases.list_deadletters(include_handled=True)["items"]}
    assert handled[old_id]["action"] == "partially_resent"

    sent: list[str] = []

    class _Ok:
        async def send(self, content) -> None:
            sent.append(content.text)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Ok())
    await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), remaining["id"], user="admin")
    # 再补发只发剩下的那段
    assert sent == ["剩下的第二段"]
    assert usecases.list_deadletters()["pending"] == 0


@pytest.mark.asyncio
async def test_original_stays_pending_when_the_rest_cannot_be_saved(dl_dir: Path, monkeypatch) -> None:
    # 剩下的部分写不进新死信：原来那条不能标成已处理，否则剩下的就丢了
    from notifier.errors import RetryableNotifyError, mark_unsent_remainder
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    old_id = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]

    class _Partway:
        async def send(self, content) -> None:
            raise mark_unsent_remainder(RetryableNotifyError("telegram 502", not_delivered=False), text="剩下的")

    def _disk_full(*_args, **_kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Partway())
    monkeypatch.setattr(usecases, "_append_record", _disk_full)

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin")
    assert caught.value.code == "DEADLETTER_RESEND_UNKNOWN"
    assert "剩下的部分没存下来" in str(caught.value)
    assert [item["id"] for item in usecases.list_deadletters()["items"]] == [old_id]


@pytest.mark.asyncio
async def test_a_failed_record_whose_rest_cannot_be_saved_asks_to_check_before_resending(dl_dir: Path, monkeypatch) -> None:
    # 原来是「肯定没发出去」的那条，补发时前面的部分发出去了、剩下的又存不下来：
    # 再补发会整条重发，要先提示去 TG 核对（不然第一段会再发一遍）
    from notifier.errors import RetryableNotifyError, mark_unsent_remainder
    from services.deadletter import usecases

    flushed = {**AGGREGATE, "reason": "aggregate_non_retryable"}
    _write(dl_dir, "20261030", flushed)
    old_id = _pending(dl_dir)["aggregate_non_retryable"]["id"]
    assert _pending(dl_dir)["aggregate_non_retryable"]["maybe_delivered"] is False

    class _Partway:
        async def send(self, content) -> None:
            raise mark_unsent_remainder(RetryableNotifyError("telegram 400 on part 2", not_delivered=True), text="剩下的")

    def _disk_full(*_args, **_kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Partway())
    monkeypatch.setattr(usecases, "_append_record", _disk_full)

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin")
    assert caught.value.code == "DEADLETTER_RESEND_UNKNOWN"
    item = _pending(dl_dir)["aggregate_non_retryable"]
    assert item["id"] == old_id and item["handled"] is None and item["maybe_delivered"] is True


class _CancelledAfterPartOne:
    # 和 telegram_send_pipeline 一样：被取消时记下剩下的部分，原样往外抛
    def __init__(self, started: "asyncio.Event | None" = None) -> None:
        self.started = started

    async def send(self, content) -> None:
        from notifier.errors import mark_unsent_remainder

        if self.started is not None:
            self.started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError as cancelled:
            mark_unsent_remainder(cancelled, text="剩下的第二段")
            raise


@pytest.mark.asyncio
async def test_resend_cut_off_by_the_time_limit_after_part_one_keeps_just_the_rest(dl_dir: Path, monkeypatch) -> None:
    # 补发总时限到了时第一段已经发出去：asyncio 把带着剩余部分的取消换成 TimeoutError（原来的在 __cause__ 里）。
    # 以前看不到剩余部分，只记「结果不明」、整条留着，再补发会把第一段再发一遍
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    old_id = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]
    monkeypatch.setattr(usecases, "_RESEND_TIMEOUT_SEC", 0.05)
    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _CancelledAfterPartOne())

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await asyncio.wait_for(usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin"), timeout=2)
    assert caught.value.code == "DEADLETTER_PARTIALLY_RESENT"
    assert "先去 TG 核对" in str(caught.value)

    remaining = usecases.list_deadletters()["items"]
    assert len(remaining) == 1 and remaining[0]["id"] != old_id
    assert remaining[0]["partial_sent"] is True and remaining[0]["maybe_delivered"] is True
    assert "秒没发完" in remaining[0]["error"]

    sent: list[str] = []

    class _Ok:
        async def send(self, content) -> None:
            sent.append(content.text)

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Ok())
    await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), remaining[0]["id"], user="admin")
    # 再补发只发剩下的那段
    assert sent == ["剩下的第二段"]


@pytest.mark.asyncio
async def test_resend_interrupted_after_part_one_keeps_just_the_rest(dl_dir: Path, monkeypatch) -> None:
    # 请求被打断（切走页面、服务在停）时第一段已经发出去：只留剩下的部分，取消照样往外抛
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    old_id = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]
    started = asyncio.Event()
    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _CancelledAfterPartOne(started))

    task = asyncio.create_task(usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin"))
    await asyncio.wait_for(started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    remaining = usecases.list_deadletters()["items"]
    assert len(remaining) == 1 and remaining[0]["id"] != old_id
    assert remaining[0]["partial_sent"] is True and remaining[0]["maybe_delivered"] is True
    assert "请求被打断" in remaining[0]["error"]
    handled = {item["id"]: item["handled"] for item in usecases.list_deadletters(include_handled=True)["items"]}
    assert handled[old_id]["action"] == "partially_resent"


@pytest.mark.asyncio
async def test_interrupted_resend_whose_rest_cannot_be_saved_stays_pending(dl_dir: Path, monkeypatch) -> None:
    # 剩下的部分写不进新死信：原来那条仍待处理、按结果不明提示先核对，取消照样往外抛
    from services.deadletter import usecases

    flushed = {**AGGREGATE, "reason": "aggregate_non_retryable"}
    _write(dl_dir, "20261030", flushed)
    old_id = _pending(dl_dir)["aggregate_non_retryable"]["id"]
    started = asyncio.Event()

    def _disk_full(*_args, **_kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _CancelledAfterPartOne(started))
    monkeypatch.setattr(usecases, "_append_record", _disk_full)

    task = asyncio.create_task(usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin"))
    await asyncio.wait_for(started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    item = _pending(dl_dir)["aggregate_non_retryable"]
    assert item["id"] == old_id and item["handled"] is None and item["maybe_delivered"] is True


@pytest.mark.asyncio
async def test_a_remainder_behind_a_channel_timeout_is_not_borrowed(dl_dir: Path, monkeypatch) -> None:
    # 不是这次补发的总时限、而是渠道自己抛的超时（比如多渠道里某一个渠道超时）：里面挂着的剩余部分只代表那一个渠道，
    # 拿来当整条的剩余，别的渠道就缺了前面的部分；按结果不明处理，整条留着
    from notifier.errors import mark_unsent_remainder
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    old_id = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]

    class _OneChannelTimedOut:
        async def send(self, content) -> None:
            inner = mark_unsent_remainder(asyncio.CancelledError(), text="只是某一个渠道剩下的")
            raise TimeoutError() from inner

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _OneChannelTimedOut())

    with pytest.raises(usecases.DeadletterReplayError) as caught:
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin")
    assert caught.value.code == "DEADLETTER_RESEND_UNKNOWN"
    assert "发送超时" in str(caught.value) and "TimeoutError" not in str(caught.value)
    assert [item["id"] for item in usecases.list_deadletters()["items"]] == [old_id]


def test_the_page_waits_longer_for_a_resend_than_the_resend_time_limit() -> None:
    # 前端先超时的话只能说「没等到结果」；按后端时限多等一会儿，总能拿到补发的真实结果
    import re

    from services.deadletter import usecases

    api_ts = Path(__file__).resolve().parents[2] / "frontend" / "src" / "features" / "config" / "api.ts"
    found = re.search(r"deadletterReplay:\s*([\d_]+)", api_ts.read_text(encoding="utf-8"))
    assert found, "CONFIG_TIMEOUTS.deadletterReplay 不见了"
    assert int(found.group(1).replace("_", "")) >= (usecases._RESEND_TIMEOUT_SEC + 10) * 1000


def test_unknown_or_changed_record_ids_are_not_found(dl_dir: Path) -> None:
    from services.deadletter import usecases

    _write(dl_dir, "20261030", WEBHOOK)
    real = _pending(dl_dir)["delivery_unknown"]["id"]
    day, line, digest = real.split(":")

    for bad in ("../../etc/passwd", f"{day}:{line}:{'0' * len(digest)}", f"{day}:99:{digest}", "20261031:0:abcdef012345"):
        with pytest.raises(usecases.DeadletterNotFoundError):
            usecases.dismiss_deadletter(bad, user="admin")


@pytest.mark.asyncio
async def test_worker_requeue_for_replay_skips_the_enqueue_dedup(monkeypatch, tmp_path: Path) -> None:
    # 原来那次入队已经记了去重：照常入队会被当成重复丢掉。人工确认没收到后补发，不能再被去重挡住
    from notifier.worker import NotificationWorker
    from ports.worker import EnqueueStatus
    from settings.runtime import reload_settings

    handled: list[dict[str, Any]] = []
    done = asyncio.Event()

    async def handler(payload: dict[str, Any]) -> None:
        handled.append(payload)
        if len(handled) == 2:
            done.set()

    monkeypatch.setenv("NOTIFIER_WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletter"))
    reload_settings()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    payload = {"Event": "library.new", "Item": {"Id": "42", "Name": "沙丘 2", "Type": "Movie"}}
    try:
        first = await worker.enqueue(dict(payload))
        again = await worker.enqueue(dict(payload))
        assert worker.requeue_for_replay({**payload, "_trace_id": "old"}) is True
        await asyncio.wait_for(done.wait(), timeout=2)
    finally:
        await worker.stop()

    assert first.status == EnqueueStatus.OK
    assert again.status == EnqueueStatus.DUPLICATE
    assert [p["Item"]["Id"] for p in handled] == ["42", "42"]
    # 补发是新的一次处理，不沿用死信里旧的 trace_id
    assert handled[1].get("_trace_id") != "old"


def _route_app(monkeypatch, *, admin: bool):
    import admin.routes_deadletter as routes_deadletter
    from core.bootstrap import create_app

    app = create_app()
    if admin:
        app.dependency_overrides[routes_deadletter.get_admin_user] = lambda: "admin"
    return app


def test_deadletter_routes_need_an_admin_session(dl_dir: Path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    client = TestClient(_route_app(monkeypatch, admin=False), raise_server_exceptions=False)

    assert client.get("/admin/api/deadletters").status_code == 401
    assert client.post("/admin/api/deadletters/20261030:0:abcdef012345/dismiss").status_code in (401, 403)


def test_deadletter_routes_list_dismiss_and_report_errors(dl_dir: Path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    _write(dl_dir, "20261030", WEBHOOK, DIRECT)
    # 不进 lifespan：通知队列没启动
    client = TestClient(_route_app(monkeypatch, admin=True), raise_server_exceptions=False)

    listed = client.get("/admin/api/deadletters").json()["data"]
    assert listed["pending"] == 2
    target = next(item["id"] for item in listed["items"] if item["reason"] == "delivery_unknown")

    replay = client.post(f"/admin/api/deadletters/{target}/replay")
    assert replay.status_code == 409
    assert replay.json()["error"]["code"] == "DEADLETTER_REPLAY_FAILED"
    assert "通知队列" in replay.json()["error"]["message"]

    # 前端 encodeURIComponent 后发的是 %3A
    dismissed = client.post(f"/admin/api/deadletters/{quote(target, safe='')}/dismiss")
    assert dismissed.status_code == 200 and dismissed.json()["success"] is True
    assert client.get("/admin/api/deadletters").json()["data"]["pending"] == 1
    # 另一个标签页已经处理过：仍是 409，但错误码不同，前端据此刷新列表而不是报「补发失败」
    again = client.post(f"/admin/api/deadletters/{target}/replay")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "DEADLETTER_ALREADY_HANDLED"
    missing = client.post("/admin/api/deadletters/20261030:9:abcdef012345/dismiss")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DEADLETTER_NOT_FOUND"


@pytest.mark.parametrize(
    ("reason", "attempts", "maybe"),
    [("aggregate_cancelled", 0, False), ("aggregate_cancelled", 1, True), ("aggregate_shutdown", 0, False), ("aggregate_shutdown", 2, True)],
)
def test_a_merged_notification_stopped_by_shutdown_may_be_delivered_only_once_sending_started(dl_dir: Path, reason: str, attempts: int, maybe: bool) -> None:
    # 服务停止时合并通知的死信：attempts=0 是还在等窗口、没发；已经开始发的说不准有没有送到
    from services.deadletter import usecases

    _write(dl_dir, "20261030", {**AGGREGATE, "reason": reason, "attempts": attempts})

    [item] = usecases.list_deadletters()["items"]
    assert item["maybe_delivered"] is maybe
    assert ("先去 TG 核对" in item["reason_text"]) is maybe
    assert item["title"] == "三体"
    assert item["replay"] == "aggregate"


@pytest.mark.asyncio
async def test_the_rest_is_kept_even_if_todays_file_ends_with_a_torn_line(dl_dir: Path, monkeypatch) -> None:
    # 当天的死信文件最后一行没写完（进程被杀）：另记剩下的部分时要另起一行，接在半行后面会变成一行坏 JSON，剩下的部分就丢了
    import time

    from notifier.errors import RetryableNotifyError, mark_unsent_remainder
    from services.deadletter import usecases

    _write(dl_dir, "20261030", AGGREGATE)
    old_id = _pending(dl_dir)["aggregate_delivery_unknown"]["id"]
    with (dl_dir / f"notify_deadletter_{time.strftime('%Y%m%d')}.jsonl").open("a", encoding="utf-8") as handle:
        handle.write('{"ts": 1, "reason": "torn')

    class _Partway:
        async def send(self, content) -> None:
            raise mark_unsent_remainder(RetryableNotifyError("telegram 502 on part 2", not_delivered=False), text="剩下的第二段")

    monkeypatch.setattr(usecases, "_replay_channel", lambda app: _Partway())
    with pytest.raises(usecases.DeadletterReplayError):
        await usecases.replay_deadletter(SimpleNamespace(state=SimpleNamespace()), old_id, user="admin")

    [item] = usecases.list_deadletters()["items"]
    assert item["id"] != old_id and item["partial_sent"] is True and item["title"] == "三体"


def test_the_reason_a_merged_notification_was_rejected_is_listed(dl_dir: Path) -> None:
    # 合并通知的死信不抄异常正文，只留发送层拼的 Telegram 拒绝原因：列表「错误」一栏要显示它，不然只看得到「没发出去」
    from services.deadletter import usecases

    rejected = {
        **AGGREGATE,
        "reason": "aggregate_non_retryable",
        "payload": {
            **AGGREGATE["payload"],
            "failure": {
                "error_type": "ExternalServiceError",
                "error_category": "unknown",
                "message": "Telegram sendMessage failed: Bad Request: chat not found",
            },
        },
    }
    _write(dl_dir, "20261030", rejected)

    [item] = usecases.list_deadletters()["items"]
    assert item["error"] == "Telegram sendMessage failed: Bad Request: chat not found"
