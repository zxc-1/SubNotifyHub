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


def test_tmdb_lookup_pre_resolve_uses_dynamic_module_delegate() -> None:
    module_source = (ROOT / "application/usecases/share_resolver/tmdb_lookup.py").read_text(encoding="utf-8")
    source = _get_function_source(
        "application/usecases/share_resolver/tmdb_lookup.py",
        "pre_resolve_from_names_and_caches",
    )

    assert "from . import pre_resolve" not in module_source
    assert 'import_module("application.usecases.share_resolver.pre_resolve")' in module_source
    assert "return await _pre_resolve_module().pre_resolve_from_names_and_caches(" in source


def test_tmdb_lookup_build_candidate_sets_uses_dynamic_module_delegate() -> None:
    module_source = (ROOT / "application/usecases/share_resolver/tmdb_lookup.py").read_text(encoding="utf-8")
    source = _get_function_source(
        "application/usecases/share_resolver/tmdb_lookup.py",
        "build_candidate_sets",
    )

    assert "from . import tmdb_candidate_flow" not in module_source
    assert 'import_module("application.usecases.share_resolver.tmdb_candidate_flow")' in module_source
    assert "return await _tmdb_candidate_flow_module().build_candidate_sets(" in source
