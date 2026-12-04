"""合并通知死信的重放。

合并通知的死信里存的是渲染好的通知内容，不是 Emby 回调；以前工具把每条死信都 POST 到
/emby/webhook，合并通知的死信重放不了。死信格式和选择参数用 main 上 #306 的：
kind=aggregate_notification、payload={schema, content}，用 --aggregated 选中。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from domain.models import NotificationContent


def _episode(n: int) -> NotificationContent:
    return NotificationContent(text=f"ep{n}", media_type="Episode", series_name="Demo", series_id="series-1", season_number=1, episode_number=n)


def _write_aggregate_deadletter(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, trace_id: str = "t-agg") -> Path:
    """用聚合器真实的合并结果和 AggregationDelivery 的死信写入生成一条记录。"""
    from notifier import worker_deadletter
    from notifier.aggregation_delivery import AggregationDelivery
    from notifier.notifiers.aggregator import _merge_group_items

    monkeypatch.setattr(worker_deadletter, "get_settings", lambda: SimpleNamespace(NOTIFIER_DEADLETTER_DIR=str(tmp_path)))
    delivery = AggregationDelivery(None, _merge_group_items([_episode(1), _episode(2)]), group_key="episode::series-1")
    delivery.envelope.trace_id = trace_id
    delivery.envelope.attempts = 1
    asyncio.run(delivery.preserve(reason="aggregate_delivery_unknown"))
    return next(tmp_path.glob("notify_deadletter_*.jsonl"))


def _append(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


_EMBY_RECORD = {"ts": 1, "reason": "max_retry", "trace_id": "t-emby", "kind": "emby", "payload": {"Event": "library.new"}}


class _Channel:
    def __init__(self, *, fail_first: int = 0) -> None:
        self.sent: list[NotificationContent] = []
        self._fail_first = fail_first

    async def send(self, content: NotificationContent) -> None:
        if self._fail_first > 0:
            self._fail_first -= 1
            raise RuntimeError("chat not found")
        self.sent.append(content)


def test_aggregate_preview_lists_records_without_sending(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    from tools import replay_deadletter

    path = _write_aggregate_deadletter(monkeypatch, tmp_path)
    _append(path, _EMBY_RECORD)

    def _unexpected(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("preview mode must not build a channel or HTTP client")

    monkeypatch.setattr(replay_deadletter, "_build_channel", _unexpected)
    monkeypatch.setattr(replay_deadletter.httpx, "Client", _unexpected)

    assert replay_deadletter.main(["--aggregated", "--file", str(path)]) == 0

    out = capsys.readouterr().out
    # 后台任务里 trace_id 可能为空，预览要给出 --since 能用的原始 ts
    ts = json.loads(path.read_text(encoding="utf-8").splitlines()[0])["ts"]
    assert f"ts={ts}" in out
    assert "aggregate_delivery_unknown" in out
    assert "Demo S01E01-S01E02" in out
    assert "t-emby" not in out
    assert "matched=1 apply=false" in out


def test_aggregate_apply_resends_merged_notification_through_channel(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    from tools import replay_deadletter

    path = _write_aggregate_deadletter(monkeypatch, tmp_path)
    _append(path, _EMBY_RECORD)
    channel = _Channel()
    monkeypatch.setattr(replay_deadletter, "_build_channel", lambda _settings: channel)

    assert replay_deadletter.main(["--aggregated", "--apply", "--file", str(path)]) == 0

    assert len(channel.sent) == 1
    sent = channel.sent[0]
    assert "共 2 集" in sent.text
    assert sent.display_title == "Demo S01E01-S01E02"
    assert sent.media_type == "Episode"
    assert "sent=1 failed=0" in capsys.readouterr().out


def test_aggregate_apply_reports_failures(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    from tools import replay_deadletter

    path = _write_aggregate_deadletter(monkeypatch, tmp_path, trace_id="t-first")
    first = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    _append(path, {**first, "trace_id": "t-second"})
    channel = _Channel(fail_first=1)
    monkeypatch.setattr(replay_deadletter, "_build_channel", lambda _settings: channel)

    assert replay_deadletter.main(["--aggregated", "--apply", "--file", str(path)]) == 2

    captured = capsys.readouterr()
    assert "sent=1 failed=1" in captured.out
    assert "t-first" in captured.err
    assert len(channel.sent) == 1


def test_aggregate_apply_refuses_dry_run_channel(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    from notifier.notifiers.base import DummyNotifier
    from tools import replay_deadletter

    path = _write_aggregate_deadletter(monkeypatch, tmp_path)
    monkeypatch.setattr(replay_deadletter, "_build_channel", lambda _settings: DummyNotifier())

    # DummyNotifier 什么都不发，照常跑会报 sent=1，看起来像补发成功了
    assert replay_deadletter.main(["--aggregated", "--apply", "--file", str(path)]) == 2
    assert "NOTIFIER_DRY_RUN" in capsys.readouterr().err


def test_build_channel_uses_current_telegram_settings() -> None:
    from integrations.telegram_client import TelegramBotCaller
    from tools import replay_deadletter

    settings = SimpleNamespace(TG_BOT_TOKEN="token-1", TG_CHAT_ID="-1001", TG_PARSE_MODE="HTML", NOTIFIER_TYPES="", NOTIFIER_DRY_RUN=False)

    channel = replay_deadletter._build_channel(settings)

    assert channel._chat_id == "-1001"
    assert isinstance(channel._tg, TelegramBotCaller)
    assert channel._tg._token == "token-1"


def test_webhook_mode_skips_aggregate_records(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    from tools import replay_deadletter

    path = _write_aggregate_deadletter(monkeypatch, tmp_path)
    _append(path, _EMBY_RECORD)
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
            return SimpleNamespace(status_code=200)

    monkeypatch.setattr(replay_deadletter.httpx, "Client", _Client)

    assert replay_deadletter.main(["--apply", "--file", str(path)]) == 0

    # 合并通知不是 Emby 回调，POST 到 /emby/webhook 只会被当成坏请求
    assert posted == [{"Event": "library.new"}]
    captured = capsys.readouterr()
    assert "sent=1 failed=0" in captured.out
    assert "--aggregated" in captured.err


def test_aggregate_deadletter_keeps_long_text(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from notifier import worker_deadletter
    from notifier.aggregation_delivery import AggregationDelivery
    from notifier.worker_types import TaskEnvelope

    monkeypatch.setattr(worker_deadletter, "get_settings", lambda: SimpleNamespace(NOTIFIER_DEADLETTER_DIR=str(tmp_path)))
    long_text = "x" * 5000
    asyncio.run(AggregationDelivery(None, NotificationContent(text=long_text), group_key="g").preserve(reason="aggregate_shutdown"))
    worker_deadletter.write_deadletter(reason="unit", env=TaskEnvelope(payload=NotificationContent(text=long_text), kind="emby"))

    path = next(tmp_path.glob("notify_deadletter_*.jsonl"))
    records = {r["kind"]: r for r in map(json.loads, path.read_text(encoding="utf-8").splitlines())}
    # 合并通知的死信存的是要原样补发的成品，截断会把 HTML 标签切坏
    assert records["aggregate_notification"]["payload"]["content"]["text"] == long_text
    # 其他死信是原始回调，长字段照旧截断
    assert records["emby"]["payload"]["text"].endswith("…(truncated)")
