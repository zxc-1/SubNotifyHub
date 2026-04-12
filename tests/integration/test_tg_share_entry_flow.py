from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest

import tg_bot.app.handlers_share as handlers_share
from tg_bot.features.share import callbacks, resolve_no_tmdb


class _GuardContext:
    def __init__(self, ok: bool = True) -> None:
        self.ok = ok

    async def __aenter__(self) -> bool:
        return self.ok

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None


@pytest.mark.asyncio
async def test_share_entry_flow_matches_workflow_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    trace = callbacks.build_share_entry_trace(tmdb_id=None)
    observed_steps = ["route"]
    emitted: list[str] = []

    async def _fake_prepare_processing_message(chat_id: int, edit_message_id: int | None) -> int:
        observed_steps.append("submit")
        assert chat_id == 1001
        assert edit_message_id is None
        return 501

    async def _fake_run_share_resolution(**kwargs):
        assert kwargs["share_url"] == "https://115.com/s/demo"
        return {"ok": False, "reason": "no_tmdb_api_key"}

    async def _fake_emit_share_message(*, chat_id: int, processing_id: int | None, msg, reply_markup=None, final: bool = False) -> None:
        observed_steps.append("fallback")
        assert chat_id == 1001
        assert processing_id == 501
        emitted.append(str(msg))

    monkeypatch.setattr(resolve_no_tmdb, "SINGLEFLIGHT", SimpleNamespace(guard=lambda *_args, **_kwargs: _GuardContext()))
    monkeypatch.setattr(resolve_no_tmdb, "_prepare_processing_message", _fake_prepare_processing_message)
    monkeypatch.setattr(resolve_no_tmdb, "_run_share_resolution", _fake_run_share_resolution)
    monkeypatch.setattr(resolve_no_tmdb, "_emit_share_message", _fake_emit_share_message)

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="Dune",
    )

    assert observed_steps == trace["steps"]
    assert len(emitted) == 1
    assert "TMDB_API_KEY" in emitted[0]


@pytest.mark.asyncio
async def test_share_entry_flow_reuses_existing_processing_message_for_merged_request(monkeypatch: pytest.MonkeyPatch) -> None:
    edited: list[tuple[int, int, str, dict[str, object] | None]] = []
    sent: list[tuple[int, str, dict[str, object] | None]] = []
    tg_api = importlib.import_module("ports.tg_bot_api")

    async def _fake_edit(chat_id: int, message_id: int, text: str, reply_markup: dict[str, object] | None = None) -> None:
        edited.append((chat_id, message_id, text, reply_markup))

    async def _fake_send(chat_id: int, text: str, reply_markup: dict[str, object] | None = None) -> None:
        sent.append((chat_id, text, reply_markup))

    async def _unexpected_prepare_processing_message(*_args, **_kwargs) -> int:
        raise AssertionError("merged-request 命中后不该再创建新的 processing message")

    async def _unexpected_run_share_resolution(**_kwargs):
        raise AssertionError("merged-request 命中后不该再继续 share resolution")

    monkeypatch.setattr(resolve_no_tmdb, "SINGLEFLIGHT", SimpleNamespace(guard=lambda *_args, **_kwargs: _GuardContext(ok=False)))
    monkeypatch.setattr(resolve_no_tmdb, "_extract_guard_share_code", lambda _share_url: "sc123")
    monkeypatch.setattr(resolve_no_tmdb, "_prepare_processing_message", _unexpected_prepare_processing_message)
    monkeypatch.setattr(resolve_no_tmdb, "_run_share_resolution", _unexpected_run_share_resolution)
    monkeypatch.setattr(tg_api, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(tg_api, "tg_send_message", _fake_send)

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="https://115.com/s/demo\nDune",
        edit_message_id=501,
    )

    assert sent == []
    assert edited == [
        (
            1001,
            501,
            "⏳ 检测到同一个分享码正在识别中：为了避免重复扫描/重复订阅，本次请求已合并。\n请稍等片刻：识别完成后会更新原先那条处理中消息。",
            None,
        )
    ]


@pytest.mark.asyncio
async def test_share_entry_flow_reuses_edit_message_id_before_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    trace = callbacks.build_share_entry_trace(tmdb_id=None)
    observed_steps = ["route"]
    observed: dict[str, object] = {}
    emitted: list[str] = []

    async def _fake_prepare_processing_message(chat_id: int, edit_message_id: int | None) -> int:
        observed_steps.append("submit")
        assert chat_id == 1001
        assert edit_message_id == 501
        return 501

    async def _fake_run_share_resolution(**kwargs):
        assert kwargs["share_url"] == "https://115.com/s/demo"
        return {"ok": False, "reason": "no_tmdb_api_key"}

    async def _fake_emit_share_message(*, chat_id: int, processing_id: int | None, msg, reply_markup=None, final: bool = False) -> None:
        observed_steps.append("fallback")
        assert chat_id == 1001
        emitted.append(str(msg))
        observed.update(
            {
                "processing_id": processing_id,
                "final": final,
                "reply_markup": reply_markup,
                "channel": ("edit" if processing_id == 501 else "send"),
            }
        )

    monkeypatch.setattr(resolve_no_tmdb, "SINGLEFLIGHT", SimpleNamespace(guard=lambda *_args, **_kwargs: _GuardContext()))
    monkeypatch.setattr(resolve_no_tmdb, "_prepare_processing_message", _fake_prepare_processing_message)
    monkeypatch.setattr(resolve_no_tmdb, "_run_share_resolution", _fake_run_share_resolution)
    monkeypatch.setattr(resolve_no_tmdb, "_emit_share_message", _fake_emit_share_message)

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="https://115.com/s/demo\nDune",
        edit_message_id=501,
    )

    assert observed_steps == trace["steps"]
    assert observed == {
        "processing_id": 501,
        "final": False,
        "reply_markup": None,
        "channel": "edit",
    }
    assert len(emitted) == 1
    assert "TMDB_API_KEY" in emitted[0]
