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


def test_flow_types_exposes_shared_candidate_context_payload_builder() -> None:
    source = _get_function_source(
        "application/usecases/share_resolver/flow_types.py",
        "build_candidate_build_context_payload",
    )

    assert "candidate_build_context_from_payload" in source
    assert '"used_title": state.used_title' in source
    assert '"used_mt": state.used_mt' in source
    assert '"count_mismatch": state.count_mismatch' in source


def test_tmdb_candidate_flow_uses_shared_candidate_context_payload_builder() -> None:
    source = _get_function_source(
        "application/usecases/share_resolver/tmdb_candidate_flow.py",
        "build_candidate_sets",
    )

    assert "build_candidate_build_context_payload(" in source
    assert "candidate_build_context_from_payload(context_payload)" in source
    assert '"used_title": kwargs.get("q_title")' not in source
    assert '"used_mt": kwargs.get("force_mt")' not in source
