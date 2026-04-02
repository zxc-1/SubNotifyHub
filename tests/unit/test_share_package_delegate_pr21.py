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


def test_share_package_exports_use_dynamic_module_delegates() -> None:
    path = "tg_bot/features/share/__init__.py"
    source = _read_source(path)
    map_source = _get_function_source(
        path,
        "handle_cmd_map",
    )
    unbind_source = _get_function_source(
        path,
        "handle_cmd_unbind",
    )
    link_source = _get_function_source(
        path,
        "handle_share_link",
    )
    no_tmdb_source = _get_function_source(
        path,
        "handle_share_without_tmdb",
    )
    pick_source = _get_function_source(
        path,
        "process_pick_callback",
    )

    assert "from . import handlers" not in source
    assert "_command_flow_module()" in map_source
    assert "return await _command_flow_module().run_map_command(chat_id, args, logger=biz)" in map_source

    assert "_command_flow_module()" in unbind_source
    assert "return await _command_flow_module().run_unbind_command(chat_id, args, logger=biz)" in unbind_source

    assert "_resolve_module()" in link_source
    assert "return await _resolve_module().handle_share_link(" in link_source

    assert "_resolve_module()" in no_tmdb_source
    assert "return await _resolve_module().handle_share_without_tmdb(" in no_tmdb_source

    assert "from . import callbacks" not in source
    assert "_callbacks_module()" in pick_source
    assert "return await _callbacks_module().process_pick_callback(cb)" in pick_source
