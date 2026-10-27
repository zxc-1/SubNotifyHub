from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from domain.models import NotificationContent
from notifier import worker_deadletter
from notifier.worker_types import TaskEnvelope
from tools import replay_deadletter


@pytest.fixture
def deadletter_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_deadletter, "get_settings", lambda: SimpleNamespace(NOTIFIER_DEADLETTER_DIR=str(tmp_path)))
    return tmp_path


def envelope():
    return TaskEnvelope(
        kind="aggregate_notification",
        payload={"schema": "notification_content.v1", "content": NotificationContent(text="消息" * 2000).model_dump(mode="json")},
    )


@pytest.mark.asyncio
async def test_strict_deadletter_preserves_notification_for_actual_replay(deadletter_dir, monkeypatch):
    await worker_deadletter.write_deadletter_async(reason="aggregate_cancelled", env=envelope(), strict=True, preserve_payload=True)
    path = next(deadletter_dir.glob("*.jsonl"))
    record = next(replay_deadletter._iter_jsonl(path))
    assert record["payload"]["content"]["text"] == "消息" * 2000
    sent = []

    class Channel:
        async def send(self, content):
            sent.append(content)

    await replay_deadletter.replay_aggregation_record(record, notifier=Channel())
    assert sent == [NotificationContent(text="消息" * 2000)]


@pytest.mark.asyncio
async def test_strict_deadletter_write_failure_is_visible(tmp_path, monkeypatch):
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("occupied")
    monkeypatch.setattr(worker_deadletter, "get_settings", lambda: SimpleNamespace(NOTIFIER_DEADLETTER_DIR=str(blocked)))
    with pytest.raises(OSError):
        await worker_deadletter.write_deadletter_async(reason="aggregate_cancelled", env=envelope(), strict=True, preserve_payload=True)


def test_aggregation_replay_requires_explicit_mode_and_apply(deadletter_dir, monkeypatch, capsys):
    path = deadletter_dir / "notify_deadletter_test.jsonl"
    path.write_text(json.dumps({"kind": envelope().kind, "payload": envelope().payload}) + "\n")

    def unexpected_client(*_args, **_kwargs):
        pytest.fail("preview must not initialize any send transport")

    monkeypatch.setattr(replay_deadletter.httpx, "Client", unexpected_client)
    assert replay_deadletter.main(["--file", str(path)]) == 0
    assert "matched=0" in capsys.readouterr().out
    assert replay_deadletter.main(["--file", str(path), "--aggregated"]) == 0
    assert "matched=1" in capsys.readouterr().out


def test_aggregation_apply_sends_saved_content_without_webhook(deadletter_dir, monkeypatch, capsys):
    from notifier.notifiers.registry import default_registry
    from settings import runtime

    sent = []

    class Channel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def send(self, content):
            sent.append(content)

    settings = SimpleNamespace(NOTIFIER_TYPES="audit_test", NOTIFIER_STRICT=True, NOTIFIER_DRY_RUN=False, TG_BOT_TOKEN="")
    monkeypatch.setattr(runtime, "get_settings", lambda: settings)
    monkeypatch.setitem(default_registry._registry, "audit_test", Channel)
    path = deadletter_dir / "notify_deadletter_test.jsonl"
    record = {"kind": envelope().kind, "payload": envelope().payload}
    path.write_text(json.dumps(record) + "\n")

    def unexpected_http_client(*_args, **_kwargs):
        pytest.fail("aggregate replay must not POST notification content into a webhook")

    monkeypatch.setattr(replay_deadletter.httpx, "Client", unexpected_http_client)
    assert replay_deadletter.main(["--file", str(path), "--aggregated", "--apply"]) == 0
    assert sent == [NotificationContent(text="消息" * 2000)]
    assert "sent=1 failed=0" in capsys.readouterr().out


@pytest.mark.asyncio
async def test_aggregation_replay_rejects_unknown_schema_before_sending():
    class Channel:
        async def send(self, _content):
            pytest.fail("invalid recovery record must not be sent")

    record = {"kind": "aggregate_notification", "payload": {"schema": "unsupported", "content": {"text": "synthetic"}}}
    with pytest.raises(ValueError, match="unsupported"):
        await replay_deadletter.replay_aggregation_record(record, notifier=Channel())


@pytest.mark.asyncio
async def test_partial_deadletter_write_rolls_back_only_current_record_before_retry(deadletter_dir, monkeypatch):
    import errno

    from notifier.aggregation_delivery import AggregationDelivery

    worker_deadletter.write_deadletter(reason="previous", env=TaskEnvelope(payload={"Event": "previous"}))
    path = next(deadletter_dir.glob("*.jsonl"))
    previous = path.read_bytes()
    delivery = AggregationDelivery(None, NotificationContent(text="synthetic content"), group_key="synthetic")
    original_open = Path.open

    class PartialFile:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.stream.close()

        def write(self, text):
            self.stream.write(text[:80])
            self.stream.flush()
            raise OSError(errno.ENOSPC, "synthetic disk full")

    def partial_open(selected, *args, **kwargs):
        stream = original_open(selected, *args, **kwargs)
        return PartialFile(stream) if selected.suffix == ".jsonl" and args and args[0] == "a" else stream

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", partial_open)
        with pytest.raises(OSError):
            await delivery.preserve(reason="aggregate_cancelled")
    assert not delivery.resolved
    assert path.read_bytes() == previous
    await delivery.preserve(reason="aggregate_shutdown")
    records = list(replay_deadletter._iter_jsonl(path))
    assert delivery.resolved
    assert len(records) == 2
    assert records[0]["reason"] == "previous"
    assert records[1]["payload"]["content"]["text"] == "synthetic content"


@pytest.mark.asyncio
async def test_failed_rollback_does_not_let_retry_acknowledge_corrupt_jsonl(deadletter_dir, monkeypatch):
    import errno

    from notifier.aggregation_delivery import AggregationDelivery

    delivery = AggregationDelivery(None, NotificationContent(text="synthetic content"), group_key="synthetic")
    original_open = Path.open

    class PartialFile:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.stream.close()

        def write(self, text):
            self.stream.write(text[:80])
            self.stream.flush()
            raise OSError(errno.ENOSPC, "synthetic disk full")

    def broken_open(path, *args, **kwargs):
        if path.suffix == ".jsonl" and args and args[0] == "r+b":
            raise OSError(errno.EACCES, "synthetic rollback blocked")
        stream = original_open(path, *args, **kwargs)
        return PartialFile(stream) if path.suffix == ".jsonl" and args and args[0] == "a" else stream

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", broken_open)
        with pytest.raises(OSError):
            await delivery.preserve(reason="aggregate_cancelled")
    await delivery.preserve(reason="aggregate_shutdown")
    records = [record for path in deadletter_dir.glob("*.jsonl") for record in replay_deadletter._iter_jsonl(path)]
    assert delivery.resolved
    assert len(records) == 1
    assert records[0]["payload"]["content"]["text"] == "synthetic content"


@pytest.mark.asyncio
async def test_partial_utf8_deadletter_does_not_hide_later_complete_recovery(deadletter_dir, monkeypatch, capsys):
    import errno
    import os

    from notifier.aggregation_delivery import AggregationDelivery

    content = NotificationContent(text="合成恢复通知")
    delivery = AggregationDelivery(None, content, group_key="synthetic")
    original_open = Path.open

    class PartialUtf8File:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.stream.close()

        def write(self, text):
            data = text.encode("utf-8")
            offset = data.index("合".encode("utf-8"))
            os.write(self.stream.fileno(), data[: offset + 1])
            raise OSError(errno.ENOSPC, "synthetic partial UTF-8 write")

    def broken_open(path, *args, **kwargs):
        if path.suffix == ".jsonl" and args and args[0] == "r+b":
            raise OSError(errno.EACCES, "synthetic rollback blocked")
        stream = original_open(path, *args, **kwargs)
        return PartialUtf8File(stream) if path.suffix == ".jsonl" and args and args[0] == "a" else stream

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", broken_open)
        with pytest.raises(OSError):
            await delivery.preserve(reason="aggregate_cancelled")
    assert not delivery.resolved
    await delivery.preserve(reason="aggregate_shutdown")
    path = next(deadletter_dir.glob("*.jsonl"))
    records = list(replay_deadletter._iter_jsonl(path))
    assert delivery.resolved
    assert len(records) == 1
    assert records[0]["payload"]["content"]["text"] == content.text
    error = capsys.readouterr().err
    assert "line=1" in error
    assert "invalid_utf8" in error
    assert "payload" not in error
    assert "合成恢复通知" not in error


def test_malformed_json_line_is_reported_without_exposing_content(deadletter_dir, capsys):
    path = deadletter_dir / "notify_deadletter_test.jsonl"
    path.write_bytes(b'{"private": "sensitive-fixture"\n' + json.dumps({"kind": "valid", "payload": {"text": "complete"}}).encode() + b"\n")
    assert list(replay_deadletter._iter_jsonl(path)) == [{"kind": "valid", "payload": {"text": "complete"}}]
    error = capsys.readouterr().err
    assert "line=1" in error
    assert "invalid_json_object" in error
    assert "sensitive-fixture" not in error
