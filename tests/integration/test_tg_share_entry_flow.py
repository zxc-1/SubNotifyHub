from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import pytest

import tg_bot.app.handlers_share as handlers_share
from tg_bot.features.share import callbacks, resolve_no_tmdb


@dataclass
class _ShareEntryFakePorts:
    guard_ok: bool = True
    resolution_result: dict[str, Any] = field(default_factory=lambda: {"ok": False, "reason": "no_tmdb_api_key"})
    processing_updates: list[tuple[int, int | None]] = field(default_factory=list)
    emitted_messages: list[dict[str, Any]] = field(default_factory=list)
    resolution_calls: list[dict[str, Any]] = field(default_factory=list)
    merged_requests: list[dict[str, Any]] = field(default_factory=list)

    def extract_guard_share_code(self, share_url: str) -> str:
        assert share_url == "https://115.com/s/demo"
        return "sc123"

    @asynccontextmanager
    async def singleflight_guard(self, guard_key: str, *, ttl_sec: float):
        assert guard_key == "share_resolve:sc123"
        assert ttl_sec == 600.0
        yield self.guard_ok

    async def notify_merged_request(self, *, ctx, share_code: str) -> None:  # type: ignore[no-untyped-def]
        self.merged_requests.append(
            {
                "chat_id": ctx.chat_id,
                "user_id": ctx.user_id,
                "share_code": share_code,
                "edit_message_id": ctx.edit_message_id,
            }
        )

    async def prepare_processing_message(self, *, ctx) -> int | None:  # type: ignore[no-untyped-def]
        self.processing_updates.append((ctx.chat_id, ctx.edit_message_id))
        return int(ctx.edit_message_id) if ctx.edit_message_id else 501

    async def run_share_resolution(self, *, ctx) -> dict[str, Any]:  # type: ignore[no-untyped-def]
        self.resolution_calls.append(
            {
                "chat_id": ctx.chat_id,
                "user_id": ctx.user_id,
                "share_url": ctx.share_url,
                "hint_text": ctx.hint_text,
                "hint_text_raw": ctx.hint_text_raw,
                "season_hint": ctx.season_hint,
            }
        )
        return dict(self.resolution_result)

    def build_no_tmdb_fallback_payload(self, reason: str, res: dict[str, Any]) -> dict[str, str]:
        return resolve_no_tmdb.build_share_no_tmdb_fallback_payload(reason, res)

    async def emit_share_message(
        self,
        *,
        chat_id: int,
        processing_id: int | None,
        msg: Any,
        reply_markup: dict[str, Any] | None = None,
        final: bool = False,
    ) -> None:
        self.emitted_messages.append(
            {
                "chat_id": chat_id,
                "processing_id": processing_id,
                "text": str(msg),
                "reply_markup": reply_markup,
                "final": final,
            }
        )


@pytest.mark.asyncio
async def test_share_entry_chain_uses_public_entry_and_only_fakes_ports(monkeypatch: pytest.MonkeyPatch) -> None:
    trace = callbacks.build_share_entry_trace(tmdb_id=None)
    fake_ports = _ShareEntryFakePorts()

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="https://115.com/s/demo\nDune",
        share_submit_gateway=fake_ports,
    )

    assert trace["route"] == "share_entry"
    assert trace["submit_owner"] == "share_submit_workflow"
    assert trace["fallback_reply_code"] == "share_no_tmdb_fallback"
    assert trace["steps"] == ["route", "submit", "fallback"]
    assert fake_ports.processing_updates == [(1001, None)]
    assert fake_ports.resolution_calls == [
        {
            "chat_id": 1001,
            "user_id": 2002,
            "share_url": "https://115.com/s/demo",
            "hint_text": "Dune",
            "hint_text_raw": "https://115.com/s/demo\nDune",
            "season_hint": None,
        }
    ]
    assert fake_ports.merged_requests == []
    assert fake_ports.emitted_messages
    assert fake_ports.emitted_messages[-1]["processing_id"] == 501
    assert fake_ports.emitted_messages[-1]["final"] is False
    assert "TMDB_API_KEY" in fake_ports.emitted_messages[-1]["text"]


@pytest.mark.asyncio
async def test_share_entry_chain_reuses_existing_processing_message_on_public_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ports = _ShareEntryFakePorts()

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="https://115.com/s/demo\nDune",
        edit_message_id=501,
        share_submit_gateway=fake_ports,
    )

    assert fake_ports.processing_updates == [(1001, 501)]
    assert fake_ports.resolution_calls == [
        {
            "chat_id": 1001,
            "user_id": 2002,
            "share_url": "https://115.com/s/demo",
            "hint_text": "Dune",
            "hint_text_raw": "https://115.com/s/demo\nDune",
            "season_hint": None,
        }
    ]
    assert fake_ports.emitted_messages
    assert fake_ports.emitted_messages[-1]["processing_id"] == 501
    assert "TMDB_API_KEY" in fake_ports.emitted_messages[-1]["text"]


@pytest.mark.asyncio
async def test_share_entry_chain_short_circuits_merged_request_via_public_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_ports = _ShareEntryFakePorts(guard_ok=False)

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="https://115.com/s/demo\nDune",
        edit_message_id=501,
        share_submit_gateway=fake_ports,
    )

    assert fake_ports.processing_updates == []
    assert fake_ports.resolution_calls == []
    assert fake_ports.emitted_messages == []
    assert fake_ports.merged_requests == [
        {
            "chat_id": 1001,
            "user_id": 2002,
            "share_code": "sc123",
            "edit_message_id": 501,
        }
    ]


@pytest.mark.asyncio
async def test_share_entry_chain_logs_runtime_policy_fields_on_unhandled_resolution_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_calls: list[dict[str, Any]] = []
    fake_ports = _ShareEntryFakePorts()

    async def broken_resolution(*, ctx):  # type: ignore[no-untyped-def]
        del ctx
        raise RuntimeError("share resolution exploded")

    monkeypatch.setattr(
        "tg_bot.features.share.share_submit_workflow.biz.fail",
        lambda *args, **kwargs: fail_calls.append(kwargs),
    )
    fake_ports.run_share_resolution = broken_resolution

    await handlers_share.run_share_urls(
        chat_id=1001,
        user_id=2002,
        share_urls=["https://115.com/s/demo"],
        tmdb_id=None,
        season=None,
        hint_text="Dune",
        hint_text_raw="https://115.com/s/demo\nDune",
        share_submit_gateway=fake_ports,
    )

    assert fail_calls
    assert fail_calls[-1]["error_code"] == "share.entry.runtime_failed"
    assert fail_calls[-1]["error_category"] == "integration"
    assert fail_calls[-1]["error_class"] == "真故障异常"
    assert fail_calls[-1]["handling_semantics"] == "fail-fast"
    assert fail_calls[-1]["failure_stage"] == "share_entry"
    assert fake_ports.emitted_messages[-1]["final"] is True
    assert "解析失败" in fake_ports.emitted_messages[-1]["text"]
