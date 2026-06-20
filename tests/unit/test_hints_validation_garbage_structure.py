from __future__ import annotations

import ast
from pathlib import Path

from application.usecases.share_resolver.hints.hints_validation import _is_garbage_hint

ROOT = Path(__file__).resolve().parents[2]
HINTS_VALIDATION_PATH = ROOT / "application/usecases/share_resolver/hints/hints_validation.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = HINTS_VALIDATION_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_is_garbage_hint_keeps_existing_matrix() -> None:
    assert _is_garbage_hint("") is True
    assert _is_garbage_hint(".mp4") is True
    assert _is_garbage_hint("mkv") is True
    assert _is_garbage_hint("12345") is True
    assert _is_garbage_hint("S01") is True
    assert _is_garbage_hint("52525.mkv") is True
    assert _is_garbage_hint("1080p") is True
    assert _is_garbage_hint("斗牛") is False
    assert _is_garbage_hint("Dune Messiah") is False


def test_is_garbage_hint_is_split_into_named_predicates() -> None:
    source = HINTS_VALIDATION_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("_is_garbage_hint")

    assert "def _is_container_token(" in source
    assert "def _is_too_short_hint(" in source
    assert "def _is_season_only_hint(" in source
    assert "def _has_searchable_letters(" in source
    assert "def _is_numbered_media_file(" in source
    assert "def _compact_hint_token(" in source
    assert "_is_container_token(" in func_source
    assert "_is_too_short_hint(" in func_source
    assert "_is_season_only_hint(" in func_source
    assert "_is_numbered_media_file(" in func_source
    assert "low in {" not in func_source
    assert 're.fullmatch(r"s\\d{1,2}"' not in func_source
    assert line_count <= 40, f"_is_garbage_hint 现在还有 {line_count} 行，拆分还没到位"
