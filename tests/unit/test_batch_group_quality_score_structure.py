from __future__ import annotations

import ast
from pathlib import Path

import pytest

from application.usecases.share_resolver.batch_group import quality_score

ROOT = Path(__file__).resolve().parents[2]
BATCH_GROUP_PATH = ROOT / "application/usecases/share_resolver/batch_group.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = BATCH_GROUP_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


def test_quality_score_keeps_existing_weight_order() -> None:
    assert quality_score("Show.S01E01.2160p.DV.HEVC.REMUX.TrueHD.mkv") == pytest.approx(16.0)
    assert quality_score("Show.S01E01.1080p.HDR.AVC.WEB-DL.DDP.mkv") == pytest.approx(9.6)
    assert quality_score("") == 0.0


def test_quality_score_is_split_into_signal_helpers() -> None:
    source = BATCH_GROUP_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("quality_score")

    assert "def _resolution_quality_weight(" in source
    assert "def _pattern_quality_weight(" in source
    assert "def _quality_signal_weights(" in source
    assert "_resolution_quality_weight(" in func_source
    assert "_quality_signal_weights(" in func_source
    assert "for res, w in _RESOLUTION:" not in func_source
    assert "for pat, w in _HDR:" not in func_source
    assert line_count <= 10, f"quality_score 现在还有 {line_count} 行，拆分还没到位"
