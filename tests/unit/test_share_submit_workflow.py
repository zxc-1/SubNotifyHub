from __future__ import annotations

import ast
import importlib
import importlib.util
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def _get_function_source(relative_path: str, function_name: str) -> str:
    source = _read_source(relative_path)
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"函数不存在: {relative_path}::{function_name}")


def test_share_submit_owner_modules_exist() -> None:
    assert importlib.util.find_spec("tg_bot.features.share.share_entry_context") is not None
    assert importlib.util.find_spec("tg_bot.features.share.share_submit_workflow") is not None
    assert importlib.util.find_spec("tg_bot.features.share.share_subscription_gateway") is not None


def test_share_submit_workflow_exposes_dedicated_owner_trace() -> None:
    workflow_module = importlib.import_module("tg_bot.features.share.share_submit_workflow")

    workflow = workflow_module.ShareSubmitWorkflow()
    trace = workflow.build_trace(tmdb_id=None)

    assert trace.route_name == "share_entry"
    assert trace.submit_owner == "share_submit_workflow"
    assert trace.fallback_reply_code == "share_no_tmdb_fallback"
    assert trace.steps == ["route", "submit", "fallback"]


def test_share_subscription_gateway_preserves_no_tmdb_fallback_reply_code() -> None:
    gateway_module = importlib.import_module("tg_bot.features.share.share_subscription_gateway")

    payload = gateway_module.ShareSubscriptionGateway().build_no_tmdb_fallback_payload("no_tmdb_api_key", {})

    assert payload["reply_code"] == "share_no_tmdb_fallback"
    assert "TMDB_API_KEY" in payload["message"]


def test_share_entry_helpers_delegate_to_submit_workflow_owner() -> None:
    callbacks_source = _get_function_source("tg_bot/features/share/callbacks.py", "build_share_entry_trace")
    resolve_source = _get_function_source("tg_bot/features/share/resolve_no_tmdb.py", "handle_share_without_tmdb")

    assert "_share_submit_workflow_module()" in callbacks_source
    assert "return _share_submit_workflow_module().build_share_entry_trace(tmdb_id)" in callbacks_source
    assert "_submit_workflow_module()" in resolve_source
    assert "return await _submit_workflow_module().handle_share_without_tmdb(" in resolve_source


@pytest.mark.asyncio
async def test_share_submit_workflow_holds_singleflight_guard_through_resolution() -> None:
    workflow_module = importlib.import_module("tg_bot.features.share.share_submit_workflow")
    context_module = importlib.import_module("tg_bot.features.share.share_entry_context")

    class _Gateway:
        def __init__(self) -> None:
            self.guard_active = False
            self.run_resolution_guard_state: bool | None = None
            self.emitted_messages: list[str] = []

        def extract_guard_share_code(self, share_url: str) -> str:
            assert share_url == "https://115.example/share"
            return "sc123"

        @asynccontextmanager
        async def singleflight_guard(self, guard_key: str, *, ttl_sec: float):
            assert guard_key == "share_resolve:sc123"
            assert ttl_sec == 600.0
            self.guard_active = True
            try:
                yield True
            finally:
                self.guard_active = False

        async def notify_merged_request(self, *, ctx, share_code: str) -> None:
            raise AssertionError(f"不应走 merged request 分支: {ctx=} {share_code=}")

        async def prepare_processing_message(self, *, ctx) -> int | None:
            assert ctx.chat_id == 1001
            return 88

        async def run_share_resolution(self, *, ctx) -> dict[str, object]:
            assert ctx.user_id == 2002
            self.run_resolution_guard_state = self.guard_active
            return {"ok": False, "reason": "no_tmdb_api_key"}

        def build_no_tmdb_fallback_payload(self, reason: str, res: dict[str, object]) -> dict[str, str]:
            assert reason == "no_tmdb_api_key"
            assert res["ok"] is False
            return {"message": "fallback-message", "reply_code": "share_no_tmdb_fallback"}

        async def emit_share_message(self, *, chat_id: int, processing_id: int | None, msg, reply_markup=None, final: bool = False) -> None:
            assert chat_id == 1001
            assert processing_id == 88
            assert reply_markup is None
            assert final is False
            self.emitted_messages.append(str(msg))

    gateway = _Gateway()
    workflow = workflow_module.ShareSubmitWorkflow(gateway=gateway)
    ctx = context_module.ShareEntryContext(chat_id=1001, user_id=2002, share_url="https://115.example/share")

    await workflow.handle_submit(ctx)

    assert gateway.run_resolution_guard_state is True
    assert gateway.emitted_messages == ["fallback-message"]
