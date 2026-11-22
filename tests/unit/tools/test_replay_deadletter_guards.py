"""replay_deadletter 补不了的记录不能算补发成功，要指到配置页「没发出去的通知」。

- webhook 回 200 但 status=DUPLICATE：入队去重把重放挡住了，什么都没补；以前照样算 sent。
- partial_sent 的记录（前面的部分已经发出去了）：重放整条会重复前面的部分，剩下的部分到配置页补。
- MediaHelp 直接推送的通知内容不是 Emby 回调：POST 到 /emby/webhook 补不了。

外部副作用只有 HTTP（假 httpx.Client）和通知渠道（假渠道）；选记录、计数、提示走真实代码。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

_CALLBACK = {"Event": "library.new", "Item": {"Id": "ep-1", "Name": "第 1 集"}}


def _file(tmp_path: Path, *records: dict[str, Any]) -> Path:
    path = tmp_path / "notify_deadletter_20261031.jsonl"
    path.write_text("".join(json.dumps(rec, ensure_ascii=False) + "\n" for rec in records), encoding="utf-8")
    return path


def _fake_http(monkeypatch: pytest.MonkeyPatch, body: dict[str, Any]) -> list[Any]:
    from tools import replay_deadletter

    posted: list[Any] = []

    class _Client:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_Client":
            return self

        def __exit__(self, *_exc: Any) -> None:
            return None

        def post(self, _url: str, *, json: Any) -> Any:
            posted.append(json)
            return SimpleNamespace(status_code=200, json=lambda: body)

    monkeypatch.setattr(replay_deadletter.httpx, "Client", _Client)
    return posted


_ACCEPTED = {"success": True, "data": {"status": "ACCEPTED", "item_id": "ep-1"}, "error": None}
_DUPLICATE = {"success": True, "data": {"status": "DUPLICATE", "item_id": "ep-1"}, "error": None}


def test_a_webhook_replay_stopped_by_dedup_is_not_counted_as_sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    from tools import replay_deadletter

    path = _file(tmp_path, {"ts": 1, "reason": "delivery_unknown", "trace_id": "t-dup", "kind": "webhook", "payload": _CALLBACK})
    posted = _fake_http(monkeypatch, _DUPLICATE)

    assert replay_deadletter.main(["--apply", "--file", str(path)]) == 2

    assert posted == [_CALLBACK]
    captured = capsys.readouterr()
    assert "sent=0 failed=1" in captured.out
    assert "被去重挡住了，没补发" in captured.err
    assert "没发出去的通知" in captured.err


def test_an_accepted_webhook_replay_still_counts_as_sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    from tools import replay_deadletter

    path = _file(tmp_path, {"ts": 1, "reason": "delivery_unknown", "trace_id": "t-ok", "kind": "webhook", "payload": _CALLBACK})
    _fake_http(monkeypatch, _ACCEPTED)

    assert replay_deadletter.main(["--apply", "--file", str(path)]) == 0
    assert "sent=1 failed=0" in capsys.readouterr().out


# 部分送达的死信：payload 是没确认送达的部分，original_payload 是原 payload
_REMAINDER = {"text": "剩下的第二段", "prefer_text_only": True, "display_title": "三体 S01E01"}
_PARTIAL = {
    "webhook": {
        "ts": 2,
        "reason": "handler_non_retryable",
        "trace_id": "t-part",
        "kind": "webhook",
        "partial_sent": True,
        "payload": _REMAINDER,
        "original_payload": _CALLBACK,
    },
    # 合并通知的死信是恢复格式：只有 content 换成剩下的部分
    "aggregate": {
        "ts": 3,
        "reason": "aggregate_delivery_unknown",
        "trace_id": "",
        "kind": "aggregate_notification",
        "partial_sent": True,
        "payload": {"schema": "notification_content.v1", "delivery_id": "d-1", "content": _REMAINDER},
        "original_payload": {
            "schema": "notification_content.v1",
            "delivery_id": "d-1",
            "content": {"text": "第一段\n剩下的第二段", "display_title": "三体 S01E01"},
        },
    },
}
_MODE_ARGS = {"webhook": [], "aggregate": ["--aggregated"]}


@pytest.mark.parametrize("kind", ["webhook", "aggregate"])
def test_a_partly_sent_record_is_not_replayed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys, kind: str) -> None:
    from tools import replay_deadletter

    path = _file(tmp_path, _PARTIAL[kind])
    posted = _fake_http(monkeypatch, _ACCEPTED)
    sent: list[Any] = []

    async def _send(content: Any) -> None:
        sent.append(content)

    monkeypatch.setattr(replay_deadletter, "_build_channel", lambda _settings: SimpleNamespace(send=_send))

    assert replay_deadletter.main([*_MODE_ARGS[kind], "--file", str(path)]) == 0
    assert "partial_sent=true" in capsys.readouterr().out

    assert replay_deadletter.main([*_MODE_ARGS[kind], "--apply", "--file", str(path)]) == 2

    assert posted == [] and sent == [], "前面的部分已经发出去了：重放整条会重复，也不能在这里只补剩下的"
    captured = capsys.readouterr()
    assert "sent=0 failed=0 skipped=1" in captured.out
    assert "只发出去了一部分" in captured.err
    assert "没发出去的通知" in captured.err


def test_direct_push_content_is_not_posted_to_the_webhook(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    # MediaHelp 直接推送的通知内容：死信里不是 Emby 回调，POST 过去只会被当成坏请求
    from tools import replay_deadletter

    direct = {"ts": 4, "reason": "delivery_unknown", "trace_id": "t-mh", "kind": "", "payload": {"text": "MediaHelp：订阅已添加"}}
    path = _file(tmp_path, direct, {"ts": 5, "reason": "delivery_unknown", "trace_id": "t-ok", "kind": "webhook", "payload": _CALLBACK})
    posted = _fake_http(monkeypatch, _ACCEPTED)

    assert replay_deadletter.main(["--apply", "--file", str(path)]) == 0

    assert posted == [_CALLBACK]
    captured = capsys.readouterr()
    assert "sent=1 failed=0" in captured.out
    assert "不是 Emby 回调" in captured.err
    assert "没发出去的通知" in captured.err


@pytest.mark.parametrize("event", [None, "library.new"], ids=["direct_push", "rendered_with_event"])
def test_notification_content_written_by_the_worker_is_not_posted_to_the_webhook(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys, event: str | None
) -> None:
    # worker 写死信时整个 NotificationContent 都存下来了，带着 event 等字段（直接推送的为空、渲染好的入库通知是 library.new）：
    # 有 text 就是通知内容，不是 Emby 回调。
    # POST 过去解析不出内容，webhook 照样回 200，就被算成补发成功了
    from domain.models import NotificationContent
    from notifier.worker_deadletter import safe_payload_for_deadletter
    from tools import replay_deadletter

    payload = safe_payload_for_deadletter(NotificationContent(text="MediaHelp：订阅已添加", event=event))
    assert "event" in payload, "前提：worker 记下的通知内容里有 event 这个键"
    direct = {"ts": 4, "reason": "max_retries_exceeded", "trace_id": "t-mh", "kind": "", "payload": payload}
    path = _file(tmp_path, direct, {"ts": 5, "reason": "delivery_unknown", "trace_id": "t-ok", "kind": "webhook", "payload": _CALLBACK})
    posted = _fake_http(monkeypatch, _ACCEPTED)

    assert replay_deadletter.main(["--apply", "--file", str(path)]) == 0

    assert posted == [_CALLBACK]
    captured = capsys.readouterr()
    assert "sent=1 failed=0" in captured.out
    assert "不是 Emby 回调" in captured.err
