from __future__ import annotations

import ast
import importlib
import importlib.util
from pathlib import Path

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
