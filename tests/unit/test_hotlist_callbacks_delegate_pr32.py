from __future__ import annotations

import ast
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


def test_hotlist_callbacks_use_dynamic_router_flow_delegate() -> None:
    source = _read_source("tg_bot/features/hotlist/callbacks.py")
    callback_source = _get_function_source(
        "tg_bot/features/hotlist/callbacks.py",
        "handle_hotlist_callback",
    )

    assert "from .ui import handle_hotlist_callback" not in source
    assert "from . import ui" not in source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in source
    assert "return await _ui_router_flow_module().handle_hotlist_callback(cb)" in callback_source
