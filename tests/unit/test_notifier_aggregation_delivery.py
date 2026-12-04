from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

import bootstrap.lifecycle_hooks  # noqa: F401  见下
import services.runtime.usecases  # noqa: F401  见下
from core.task_registry import TaskRegistry
from domain.events import NotificationJob, SourceEvent
from domain.models import NotificationContent
from notifier import worker_deadletter
from notifier.errors import PermanentNotifyError, RetryableNotifyError
from notifier.notifiers import aggregator

# 上面两个模块（连同它们导入的 notifier.worker 等）在导入时就把 get_settings 绑定到自己的命名空间：
# 收集阶段先导入，免得第一次导入发生在把 runtime.get_settings 换成假配置的用例里，假配置留给后面的测试文件


@pytest.fixture
def settings(tmp_path, monkeypatch):
    from settings import runtime

    value = SimpleNamespace(
        NOTIFIER_AGGREGATE_WINDOW=0.005,
        NOTIFIER_AGGREGATE_MAX_ITEMS=20,
        NOTIFIER_MAX_RETRY=2,
        NOTIFIER_RETRY_BACKOFF_BASE=0,
        NOTIFIER_RETRY_BACKOFF_MAX_SEC=1,
        NOTIFIER_RETRY_JITTER_RATIO=0,
        NOTIFIER_DEADLETTER_DIR=str(tmp_path / "deadletter"),
    )
    monkeypatch.setattr(aggregator, "get_settings", lambda: value)
    monkeypatch.setattr(runtime, "get_settings", lambda: value)
    monkeypatch.setattr(worker_deadletter, "get_settings", lambda: value)
    return value


def episode(number=1, **values):
    return NotificationJob(
        text=values.pop("text", f"Synthetic episode {number}"),
        media_type="Episode",
        library_id="library-1",
        series_id="series-1",
        series_name="Synthetic Series",
        season_number=1,
        episode_number=number,
        item_id=f"item-{number}",
        **values,
    )


def deadletters(settings):
    from pathlib import Path

    return [json.loads(line) for path in Path(settings.NOTIFIER_DEADLETTER_DIR).glob("*.jsonl") for line in path.read_text().splitlines()]


async def wait_for_flush(notifier):
    tasks = tuple(notifier._local_tasks)
    if tasks:
        await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=2)


@pytest.mark.asyncio
async def test_timer_retries_transient_send_and_delivers_once(settings):
    class Channel:
        def __init__(self):
            self.calls = []
            self.delivered = []

        async def send(self, content):
            self.calls.append(content)
            if len(self.calls) == 1:
                # 确定没送达（429、建连失败）才重试
                raise RetryableNotifyError("synthetic upstream unavailable", not_delivered=True)
            self.delivered.append(content)

    channel = Channel()
    notifier = aggregator.AggregatingNotifier(channel)
    content = episode()
    await notifier.send(content)
    await wait_for_flush(notifier)

    assert channel.calls == [content, content]
    assert channel.delivered == [content]
    assert deadletters(settings) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error,attempts",
    [
        (RetryableNotifyError("synthetic outage", not_delivered=True), 3),
        # 送达说不准（5xx、读超时）：不重试，第一次失败就存完整内容
        (RetryableNotifyError("synthetic upstream timeout"), 1),
        (PermanentNotifyError("synthetic invalid request"), 1),
    ],
)
async def test_terminal_send_failure_saves_complete_replayable_content(settings, error, attempts):
    class Channel:
        calls = 0

        async def send(self, _content):
            self.calls += 1
            raise error

    channel = Channel()
    notifier = aggregator.AggregatingNotifier(channel)
    content = episode(text="完整通知正文" * 700, source_event=SourceEvent(raw={"token": "synthetic-secret"}))
    await notifier.send(content)
    await wait_for_flush(notifier)

    records = deadletters(settings)
    assert len(records) == 1
    assert channel.calls == attempts
    assert records[0]["attempts"] == attempts
    assert records[0]["kind"] == "aggregate_notification"
    assert records[0]["payload"]["schema"] == "notification_content.v1"
    restored = NotificationContent.model_validate(records[0]["payload"]["content"])
    assert restored.text == content.text
    assert restored.item_id == content.item_id
    assert "source_event" not in records[0]["payload"]["content"]
    assert "synthetic-secret" not in json.dumps(records[0])


@pytest.mark.asyncio
async def test_registry_cancellation_preserves_inflight_send_exactly_once(settings):
    started = asyncio.Event()

    class Channel:
        async def send(self, _content):
            started.set()
            await asyncio.Event().wait()

    registry = TaskRegistry()
    notifier = aggregator.AggregatingNotifier(Channel(), task_registry=registry)
    await notifier.send(episode())
    await asyncio.wait_for(started.wait(), timeout=1)
    await registry.shutdown(timeout=1)
    await registry.shutdown(timeout=1)

    records = deadletters(settings)
    assert len(records) == 1
    assert records[0]["reason"] == "aggregate_cancelled"
    assert records[0]["payload"]["content"]["item_id"] == "item-1"


@pytest.mark.asyncio
async def test_registry_cancellation_during_window_preserves_unsent_group(settings):
    settings.NOTIFIER_AGGREGATE_WINDOW = 60

    class Channel:
        async def send(self, _content):
            pytest.fail("cancelled window must not send")

    registry = TaskRegistry()
    notifier = aggregator.AggregatingNotifier(Channel(), task_registry=registry)
    await notifier.send(episode())
    await asyncio.sleep(0)
    await registry.shutdown(timeout=1)

    assert len(deadletters(settings)) == 1
    assert deadletters(settings)[0]["attempts"] == 0
    assert notifier._groups == {}


@pytest.mark.asyncio
async def test_shutdown_flushes_window_before_registry_cancellation(settings):
    from bootstrap.lifecycle_hooks import shutdown_hooks

    settings.NOTIFIER_AGGREGATE_WINDOW = 60
    sent = []

    class Channel:
        async def send(self, content):
            sent.append(content)

    registry = TaskRegistry()
    notifier = aggregator.AggregatingNotifier(Channel(), task_registry=registry)
    content = episode()
    app = SimpleNamespace(state=SimpleNamespace(notifier=notifier, task_registry=registry))
    bag = SimpleNamespace(notifier=notifier)
    await notifier.send(content)
    try:
        hooks = shutdown_hooks()
        names = [hook.name for hook in hooks]
        assert "notifier: close" in names
        assert names.index("worker: stop") < names.index("notifier: close") < names.index("task_registry: shutdown")
        assert names.index("notifier: close") < names.index("recent_store: stop_accepting")
        for hook in hooks:
            if hook.name in {"notifier: close", "task_registry: shutdown"}:
                await hook.fn(app, bag)
        assert sent == [content]
        assert deadletters(settings) == []
        assert not notifier._local_tasks
    finally:
        await registry.shutdown(timeout=1)


@pytest.mark.asyncio
async def test_old_group_timer_does_not_flush_new_group(settings):
    settings.NOTIFIER_AGGREGATE_WINDOW = 0.025
    settings.NOTIFIER_AGGREGATE_MAX_ITEMS = 2
    first_batch_sent = asyncio.Event()
    sent = []

    class Channel:
        async def send(self, content):
            sent.append(content)
            first_batch_sent.set()

    notifier = aggregator.AggregatingNotifier(Channel())
    await notifier.send(episode(1))
    await asyncio.sleep(0)
    await notifier.send(episode(2))
    await asyncio.wait_for(first_batch_sent.wait(), timeout=1)
    settings.NOTIFIER_AGGREGATE_WINDOW = 60
    await notifier.send(episode(3))
    try:
        await asyncio.sleep(0.06)
        assert len(sent) == 1
        assert len(notifier._groups) == 1
    finally:
        tasks = tuple(notifier._local_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_reload_retains_old_notifier_if_recovery_storage_is_unwritable(settings, tmp_path, monkeypatch):
    # 热重载不关旧聚合器、只换下游渠道（叠栈 #298 的 retarget）：重载本身不用写恢复存储，
    # 没存下来的组照样留在原聚合器里，存储恢复后退出时再存
    from services.runtime import usecases

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory")
    settings.NOTIFIER_DEADLETTER_DIR = str(blocked)

    class Channel:
        async def send(self, _content):
            raise PermanentNotifyError("synthetic invalid request")

    old = aggregator.AggregatingNotifier(Channel())
    await old.send(episode())
    await wait_for_flush(old)
    new_channel = Channel()
    monkeypatch.setattr(usecases, "build_base_notifier", lambda _settings, **_kwargs: new_channel)
    app = SimpleNamespace(state=SimpleNamespace(notifier=old))
    log = SimpleNamespace(warn=lambda *_args, **_kwargs: None)
    await usecases._rebuild_notifier(app, settings, ["NOTIFIER_TYPES"], log=log)
    assert app.state.notifier is old
    assert old._base._base is new_channel
    assert old._pending
    settings.NOTIFIER_DEADLETTER_DIR = str(tmp_path / "recovered")
    await old.aclose()
    assert len(deadletters(settings)) == 1
    assert not old._pending


@pytest.mark.asyncio
async def test_cancellation_while_registering_timer_preserves_accepted_item(settings):
    class Channel:
        async def send(self, _content):
            pytest.fail("registration cancellation must not start delivery")

    registry = TaskRegistry()
    notifier = aggregator.AggregatingNotifier(Channel(), task_registry=registry)
    await registry._lock.acquire()
    submit = asyncio.create_task(notifier.send(episode()))
    try:
        await asyncio.sleep(0)
        submit.cancel()
        with pytest.raises(asyncio.CancelledError):
            await submit
        assert len(deadletters(settings)) == 1
        assert not notifier._pending
        assert not notifier._groups
    finally:
        registry._lock.release()
        await registry.shutdown(timeout=1)


@pytest.mark.asyncio
async def test_strict_recovery_record_does_not_copy_credential_bearing_errors(settings):
    class Channel:
        async def send(self, _content):
            raise PermanentNotifyError("request failed token=synthetic-token cookie=synthetic-cookie")

    notifier = aggregator.AggregatingNotifier(Channel())
    await notifier.send(episode())
    await wait_for_flush(notifier)
    serialized = json.dumps(deadletters(settings))
    assert "synthetic-token" not in serialized
    assert "synthetic-cookie" not in serialized
    assert "PermanentNotifyError" in serialized


@pytest.mark.asyncio
async def test_repeated_cancellation_waits_for_one_deadletter_append(settings, monkeypatch):
    import threading

    started = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    original_write = worker_deadletter.write_deadletter

    def slow_write(**kwargs):
        loop.call_soon_threadsafe(started.set)
        if not release.wait(timeout=2):
            raise TimeoutError("test deadletter release timed out")
        return original_write(**kwargs)

    monkeypatch.setattr(worker_deadletter, "write_deadletter", slow_write)

    class Channel:
        async def send(self, _content):
            raise PermanentNotifyError("synthetic invalid request")

    notifier = aggregator.AggregatingNotifier(Channel())
    await notifier.send(episode())
    await asyncio.wait_for(started.wait(), timeout=1)
    task = next(iter(notifier._local_tasks))
    try:
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    assert len(deadletters(settings)) == 1
    await notifier.aclose()
    assert len(deadletters(settings)) == 1


@pytest.mark.asyncio
async def test_merged_notification_recovery_contains_all_episodes(settings):
    settings.NOTIFIER_AGGREGATE_WINDOW = 60
    settings.NOTIFIER_AGGREGATE_MAX_ITEMS = 2
    attempted = []

    class Channel:
        async def send(self, content):
            attempted.append(content)
            raise PermanentNotifyError("synthetic invalid request")

    notifier = aggregator.AggregatingNotifier(Channel())
    await notifier.send(episode(2))
    await notifier.send(episode(1))
    records = deadletters(settings)
    assert len(records) == 1
    restored = NotificationContent.model_validate(records[0]["payload"]["content"])
    assert restored.text == attempted[0].text
    assert "共 2 集" in restored.text
    assert "S01E01-S01E02" in restored.text
    assert restored.media_key == attempted[0].media_key
    await notifier.aclose()
    assert len(deadletters(settings)) == 1


@pytest.mark.asyncio
async def test_close_waits_for_immediate_fallback_delivery_before_declaring_it_deadletter(settings, monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()
    sent = []

    class Channel:
        async def send(self, content):
            started.set()
            await release.wait()
            sent.append(content)

    def fail_task(*_args, **_kwargs):
        raise RuntimeError("synthetic timer creation failure")

    monkeypatch.setattr(aggregator, "create_task_logged", fail_task)
    notifier = aggregator.AggregatingNotifier(Channel())
    submit = asyncio.create_task(notifier.send(episode()))
    await asyncio.wait_for(started.wait(), timeout=1)
    close = asyncio.create_task(notifier.aclose(timeout=1))
    try:
        await asyncio.sleep(0.02)
        assert not close.done()
        assert deadletters(settings) == []
    finally:
        release.set()
        await asyncio.gather(submit, close)
    assert len(sent) == 1
    assert deadletters(settings) == []


@pytest.mark.asyncio
async def test_close_timeout_saves_pending_send_and_repeated_close_does_not_duplicate(settings):
    class Channel:
        async def send(self, _content):
            await asyncio.Event().wait()

    settings.NOTIFIER_AGGREGATE_WINDOW = 60
    notifier = aggregator.AggregatingNotifier(Channel())
    await notifier.send(episode())
    try:
        assert callable(getattr(notifier, "aclose", None)), "aggregator must expose graceful close"
        await notifier.aclose(timeout=0.01)
        await notifier.aclose(timeout=0.01)
        assert len(deadletters(settings)) == 1
        assert not notifier._local_tasks
        assert not notifier._groups
    finally:
        tasks = tuple(notifier._local_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_hot_reload_keeps_window_and_sends_buffer_to_new_channel(settings, monkeypatch):
    # 11-10 定的取舍（叠栈 #298 的 retarget）：重载不提前发、不另起聚合器。
    # 提前发会把一组拆成两条，发到旧渠道则改了 TG_CHAT_ID 还发到旧群；攒着的这组留在原聚合器里，发的时候走新渠道
    from services.runtime import usecases

    settings.NOTIFIER_AGGREGATE_WINDOW = 60

    class Channel:
        def __init__(self):
            self.sent = []

        async def send(self, content):
            self.sent.append(content)

    old_channel, new_channel = Channel(), Channel()
    old = aggregator.AggregatingNotifier(old_channel)
    content = episode()
    await old.send(content)
    monkeypatch.setattr(usecases, "build_base_notifier", lambda _settings, **_kwargs: new_channel)
    app = SimpleNamespace(state=SimpleNamespace(notifier=old))
    log = SimpleNamespace(warn=lambda *_args, **_kwargs: None)
    try:
        await usecases._rebuild_notifier(app, settings, ["NOTIFIER_TYPES"], log=log)
        assert app.state.notifier is old
        assert old_channel.sent == [] and new_channel.sent == []
        assert old._groups and old._local_tasks
        await old.aclose()
        assert old_channel.sent == []
        assert new_channel.sent == [content]
        assert not old._groups and not old._pending
        assert deadletters(settings) == []
    finally:
        tasks = tuple(old._local_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_retarget_during_send_routes_the_retry_to_new_channel(settings):
    # 正在发的那一次还走旧渠道；它确定没送达、要重试时，重试走换上来的新渠道
    started = asyncio.Event()
    release = asyncio.Event()

    class OldChannel:
        def __init__(self):
            self.calls = []

        async def send(self, content):
            self.calls.append(content)
            started.set()
            await release.wait()
            raise RetryableNotifyError("synthetic 429", not_delivered=True)

    class NewChannel:
        def __init__(self):
            self.sent = []

        async def send(self, content):
            self.sent.append(content)

    old_channel, new_channel = OldChannel(), NewChannel()
    notifier = aggregator.AggregatingNotifier(old_channel)
    content = episode()
    await notifier.send(content)
    await asyncio.wait_for(started.wait(), timeout=2)
    notifier.retarget(new_channel)
    release.set()
    await wait_for_flush(notifier)

    assert old_channel.calls == [content]
    assert new_channel.sent == [content]
    assert deadletters(settings) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("require_all", [True, False])
async def test_close_reaps_real_composite_channel_tasks_before_recovery(settings, require_all):
    from notifier.notifiers.composite import CompositeNotifier

    started = asyncio.Queue()
    release = asyncio.Event()
    delivered = []

    class Channel:
        async def send(self, content):
            started.put_nowait(asyncio.current_task())
            await release.wait()
            delivered.append(content)

    notifier = aggregator.AggregatingNotifier(CompositeNotifier([Channel(), Channel()], parallel=True, require_all=require_all, timeout_sec=0))
    await notifier.send(episode())
    first = await asyncio.wait_for(started.get(), timeout=1)
    second = await asyncio.wait_for(started.get(), timeout=1)
    try:
        await notifier.aclose(timeout=0.01)
        assert first.done() and second.done(), "recovery must not be committed while channel tasks remain live"
        assert len(deadletters(settings)) == 1
        release.set()
        await asyncio.gather(first, second, return_exceptions=True)
        assert delivered == []
    finally:
        first.cancel()
        second.cancel()
        release.set()
        await asyncio.gather(first, second, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("complete_send", [True, False])
async def test_inline_close_waits_for_delivery_only_and_never_cancels_callers_later_work(settings, monkeypatch, complete_send):
    started, release, unrelated = asyncio.Event(), asyncio.Event(), asyncio.Event()
    send_completed = asyncio.Event()

    class Channel:
        async def send(self, _content):
            started.set()
            await release.wait()

    def fail_task(*_args, **_kwargs):
        raise RuntimeError("synthetic scheduler failure")

    monkeypatch.setattr(aggregator, "create_task_logged", fail_task)
    notifier = aggregator.AggregatingNotifier(Channel())

    async def long_lived_caller():
        await notifier.send(episode())
        send_completed.set()
        await unrelated.wait()

    caller = asyncio.create_task(long_lived_caller())
    await asyncio.wait_for(started.wait(), timeout=1)
    close = asyncio.create_task(notifier.aclose(timeout=0.03))
    await asyncio.sleep(0)
    if complete_send:
        release.set()
    try:
        await asyncio.wait_for(close, timeout=1)
        assert not caller.cancelled(), "closing the notifier must not cancel its caller"
        assert send_completed.is_set()
        assert not caller.done()
        assert len(deadletters(settings)) == (0 if complete_send else 1)
    finally:
        release.set()
        unrelated.set()
        caller.cancel()
        await asyncio.gather(caller, return_exceptions=True)


@pytest.mark.asyncio
async def test_partial_composite_task_creation_failure_reaps_already_started_channels(monkeypatch):
    from notifier.notifiers import composite

    created = []
    original_create = composite.create_task_logged

    class Channel:
        async def send(self, _content):
            await asyncio.Event().wait()

    def fail_second_task(coro, **kwargs):
        if created:
            coro.close()
            raise RuntimeError("synthetic second channel schedule failure")
        task = original_create(coro, **kwargs)
        created.append(task)
        return task

    monkeypatch.setattr(composite, "create_task_logged", fail_second_task)
    notifier = composite.CompositeNotifier([Channel(), Channel()], parallel=True, require_all=True, timeout_sec=0)
    try:
        with pytest.raises(RuntimeError, match="second channel"):
            await notifier.send(episode())
        assert len(created) == 1
        assert created[0].done()
    finally:
        for task in created:
            task.cancel()
        await asyncio.gather(*created, return_exceptions=True)


@pytest.mark.asyncio
async def test_repeated_parent_cancellation_does_not_interrupt_channel_cleanup():
    from notifier.notifiers.composite import CompositeNotifier

    started, cleaning = asyncio.Queue(), asyncio.Queue()
    release = asyncio.Event()
    cleaned = []

    class Channel:
        async def send(self, _content):
            task = asyncio.current_task()
            started.put_nowait(task)
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.put_nowait(task)
                await release.wait()
                cleaned.append(task)

    notifier = CompositeNotifier([Channel(), Channel()], parallel=True, require_all=True, timeout_sec=0)
    parent = asyncio.create_task(notifier.send(episode()))
    children = [await asyncio.wait_for(started.get(), 1), await asyncio.wait_for(started.get(), 1)]
    parent.cancel()
    await asyncio.wait_for(cleaning.get(), 1)
    await asyncio.wait_for(cleaning.get(), 1)
    try:
        parent.cancel()
        await asyncio.sleep(0)
        assert not parent.done()
    finally:
        release.set()
        await asyncio.gather(parent, *children, return_exceptions=True)
    assert parent.cancelled()
    assert set(cleaned) == set(children)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "reason"),
    [
        # 后面一段确定没送达（429、建连失败），但前面的分段已经在群里了：整条重发会重复前面的部分
        (RetryableNotifyError("synthetic later part unavailable", not_delivered=True), "aggregate_delivery_unknown"),
        (PermanentNotifyError("synthetic later part rejected"), "aggregate_non_retryable"),
    ],
    ids=["later_part_not_delivered", "later_part_rejected"],
)
async def test_partly_sent_group_is_not_resent_and_keeps_only_the_rest(settings, caplog, error, reason):
    from notifier.errors import mark_unsent_remainder

    class Channel:
        calls = 0

        async def send(self, _content):
            self.calls += 1
            raise mark_unsent_remainder(error, text="synthetic second part")

    channel = Channel()
    notifier = aggregator.AggregatingNotifier(channel)
    await notifier.send(episode(text="synthetic first part\nsynthetic second part"))
    await wait_for_flush(notifier)

    assert channel.calls == 1, "前面的分段已经发出去了，不能整条重发"
    [record] = deadletters(settings)
    assert record["reason"] == reason
    assert record["partial_sent"] is True
    # 恢复格式不变，只有 content 换成剩下的部分；整条成品挪到 original_payload
    assert record["payload"]["schema"] == record["original_payload"]["schema"] == "notification_content.v1"
    assert record["payload"]["delivery_id"] == record["original_payload"]["delivery_id"]
    assert NotificationContent.model_validate(record["payload"]["content"]).text == "synthetic second part"
    assert record["original_payload"]["content"]["text"] == "synthetic first part\nsynthetic second part"
    assert any("只发出去了一部分" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_group_cancelled_mid_send_after_its_first_part_keeps_only_the_rest(settings):
    from notifier.errors import mark_unsent_remainder

    started = asyncio.Event()

    class Channel:
        async def send(self, _content):
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError as cancelled:
                # 和发送管线一样：被取消时记下剩下的部分，原样往外抛
                mark_unsent_remainder(cancelled, text="synthetic second part")
                raise

    notifier = aggregator.AggregatingNotifier(Channel())
    await notifier.send(episode(text="synthetic first part\nsynthetic second part"))
    await asyncio.wait_for(started.wait(), timeout=1)
    await notifier.aclose(timeout=0.01)

    [record] = deadletters(settings)
    # 正在发的那一段说不准到没到：按送达不明记，补发前先去 TG 核对
    assert record["reason"] == "aggregate_delivery_unknown"
    assert record["partial_sent"] is True
    assert record["payload"]["content"]["text"] == "synthetic second part"
    assert record["payload"]["failure"]["error_type"] == "RetryableNotifyError"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "expected"),
    [
        # 发送层拼的 Telegram 拒绝原因：配置页靠它看出为什么没发出去（机器人不在群里、格式不对……）
        ("Telegram sendMessage failed: Bad Request: chat not found", "Telegram sendMessage failed: Bad Request: chat not found"),
        # 地址里的 bot token 照样遮掉
        (
            "Telegram 网络异常：ConnectError: https://api.telegram.org/bot123456:synthetic-bot-secret/sendMessage",
            "Telegram 网络异常：ConnectError: https://api.telegram.org/bot***/sendMessage",
        ),
    ],
    ids=["rejected", "bot_token_in_url"],
)
async def test_telegram_failure_reason_is_kept_for_the_config_page(settings, caplog, message, expected):
    from core.exceptions.base import ExternalServiceError

    class Channel:
        async def send(self, _content):
            raise ExternalServiceError(message)

    notifier = aggregator.AggregatingNotifier(Channel())
    await notifier.send(episode())
    await wait_for_flush(notifier)

    [record] = deadletters(settings)
    assert record["payload"]["failure"]["message"] == expected
    assert "synthetic-bot-secret" not in json.dumps(record)
    # 告警里也带上原因，不用再去复现
    assert any((getattr(r, "kv", None) or {}).get("错误") == expected for r in caplog.records)
