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


def test_resolve_tmdb_facades_are_thin_dynamic_delegates() -> None:
    compat_module_source = _read_source("tg_bot/features/share/resolve_tmdb.py")
    legacy_module_source = _read_source("tg_bot/features/share/resolve_tmdb_core.py")
    compat_source = _get_function_source(
        "tg_bot/features/share/resolve_tmdb.py",
        "_resolve_tmdb_for_share",
    )
    legacy_source = _get_function_source(
        "tg_bot/features/share/resolve_tmdb_core.py",
        "_resolve_tmdb_for_share",
    )

    assert "from .resolver import usecase" not in compat_module_source
    assert "def _usecase_module()" in compat_module_source
    assert "_usecase_module()" in compat_source
    assert "return await _usecase_module()._resolve_tmdb_for_share(" in compat_source
    assert "from .resolver.usecase import _resolve_tmdb_for_share" not in compat_source

    assert "from .resolver import usecase" not in legacy_module_source
    assert "def _usecase_module()" in legacy_module_source
    assert "_usecase_module()" in legacy_source
    assert "return await _usecase_module()._resolve_tmdb_for_share(" in legacy_source
    assert "from .resolver.usecase import _resolve_tmdb_for_share" not in legacy_source


def test_resolve_no_tmdb_calls_resolve_tmdb_module_dynamically() -> None:
    module_source = _read_source("tg_bot/features/share/resolve_no_tmdb.py")
    source = _get_function_source(
        "tg_bot/features/share/resolve_no_tmdb.py",
        "_run_share_resolution",
    )

    assert "from . import resolve_tmdb" not in module_source
    assert "_resolve_tmdb_module()" in source
    assert "return await _resolve_tmdb_module()._resolve_tmdb_for_share(" in source
    assert "return await _resolve_tmdb_for_share(" not in source
