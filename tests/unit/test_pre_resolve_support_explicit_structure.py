from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRE_RESOLVE_SUPPORT_PATH = ROOT / "application/usecases/share_resolver/pre_resolve_support.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = PRE_RESOLVE_SUPPORT_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_validate_explicit_tmdb_id_is_split_into_named_helpers() -> None:
    source = PRE_RESOLVE_SUPPORT_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("_validate_explicit_tmdb_id")

    assert "def _append_support_trace(" in source
    assert "async def _fetch_explicit_tmdb_detail(" in source
    assert "def _load_tmdb_api_key(" in source
    assert "def _explicit_detail_candidate(" in source
    assert "def _explicit_seed_reject_traces(" in source
    assert "def _build_explicit_tmdb_seed(" in source
    assert "_fetch_explicit_tmdb_detail(" in func_source
    assert "_explicit_detail_candidate(" in func_source
    assert "_explicit_seed_reject_traces(" in func_source
    assert "_build_explicit_tmdb_seed(" in func_source
    assert "CandidateShim(" not in func_source
    assert "compute_cache_seed_score(" not in func_source
    assert line_count <= 52, f"_validate_explicit_tmdb_id 现在还有 {line_count} 行，拆分还没到位"
