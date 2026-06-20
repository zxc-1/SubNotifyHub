from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_notifier_settings_defines_pipeline_steps_by_source_once() -> None:
    source = (ROOT / "settings" / "notifier.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    notifier_cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "NotifierSettings")

    fields = [stmt.target.id for stmt in notifier_cls.body if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)]

    assert fields.count("PIPELINE_STEPS_BY_SOURCE") == 1
