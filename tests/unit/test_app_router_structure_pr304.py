from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTER_PATH = ROOT / "tg_bot/app/router.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = ROUTER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_router_source_splits_handle_url_sets_into_stage_helpers() -> None:
    source = ROUTER_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("handle_url_sets")

    assert "def _build_route_context(" in source
    assert "async def _handle_share_route(" in source
    assert "async def _handle_offline_route(" in source
    assert "async def _handle_hdhive_route(" in source
    assert "route_ctx = _build_route_context(parsed)" in func_source
    assert "await _handle_share_route(" in func_source
    assert "await _handle_offline_route(" in func_source
    assert "await _handle_hdhive_route(" in func_source
    assert line_count <= 180, f"handle_url_sets 现在还有 {line_count} 行，还是太胖了"
