from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _get_function_source(relative_path: str, function_name: str) -> str:
    path = ROOT / relative_path
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"函数不存在: {relative_path}::{function_name}")


def test_share_handlers_use_dynamic_command_flow_delegate() -> None:
    path = "tg_bot/features/share/handlers.py"
    source = (ROOT / path).read_text(encoding="utf-8")
    map_source = _get_function_source(
        path,
        "handle_cmd_map",
    )
    unbind_source = _get_function_source(
        path,
        "handle_cmd_unbind",
    )

    assert "from . import callbacks" not in source
    assert "_command_flow_module()" in map_source
    assert "return await _command_flow_module().run_map_command(chat_id, args, logger=biz)" in map_source
    assert "as _impl" not in map_source

    assert "_command_flow_module()" in unbind_source
    assert "return await _command_flow_module().run_unbind_command(chat_id, args, logger=biz)" in unbind_source
    assert "as _impl" not in unbind_source
