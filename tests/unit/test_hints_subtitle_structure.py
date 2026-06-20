from __future__ import annotations

import ast
from pathlib import Path

from application.usecases.share_resolver.hints.hints_subtitle import extract_all_subtitle_groups

ROOT = Path(__file__).resolve().parents[2]
HINTS_SUBTITLE_PATH = ROOT / "application/usecases/share_resolver/hints/hints_subtitle.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = HINTS_SUBTITLE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_extract_all_subtitle_groups_keeps_existing_unique_order() -> None:
    result = extract_all_subtitle_groups(["[VCB] Show", "【CASO】 Show", "@VCB Show", "(YYeTs) Drama"])

    assert [item.name for item in result] == ["VCB-Studio", "CASO", "人人影视"]


def test_extract_all_subtitle_groups_is_split_into_named_helpers() -> None:
    source = HINTS_SUBTITLE_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("extract_all_subtitle_groups")

    assert "def _normalized_subtitle_text(" in source
    assert "def _iter_subtitle_group_tags(" in source
    assert "def _subtitle_group_from_tag(" in source
    assert "def _collect_subtitle_groups_from_text(" in source
    assert "_normalized_subtitle_text(" in func_source
    assert "_collect_subtitle_groups_from_text(" in func_source
    assert "for pattern in _SUBTITLE_GROUP_PATTERNS:" not in func_source
    assert "pattern.finditer" not in func_source
    assert line_count <= 26, f"extract_all_subtitle_groups 现在还有 {line_count} 行，拆分还没到位"
