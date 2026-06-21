from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLOW_PREPARE_PATH = ROOT / "application/usecases/share_resolver/flow_prepare.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = FLOW_PREPARE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_prepare_share_resolution_is_split_into_named_steps() -> None:
    source = FLOW_PREPARE_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("prepare_share_resolution")

    assert "def _log_prepare_start(" in source
    assert "async def _cleanup_pending(" in source
    assert "def _parse_share_url_into_state(" in source
    assert "async def _load_cached_mapping(" in source
    assert "def _apply_cached_receive_code(" in source
    assert "def _log_prepare_cache_step(" in source
    assert "_log_prepare_start(" in func_source
    assert "_cleanup_pending(" in func_source
    assert "_parse_share_url_into_state(" in func_source
    assert "_load_cached_mapping(" in func_source
    assert "_apply_cached_receive_code(" in func_source
    assert "_log_prepare_cache_step(" in func_source
    assert "build_finalize_branch_payload(" not in func_source
    assert line_count <= 36, f"prepare_share_resolution 现在还有 {line_count} 行，拆分还没到位"
