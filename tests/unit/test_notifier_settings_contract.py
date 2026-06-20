from __future__ import annotations

import ast
from pathlib import Path


def test_notifier_settings_defines_pipeline_steps_by_source_once() -> None:
    tree = ast.parse(Path("settings/notifier.py").read_text(encoding="utf-8"))
    notifier_cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "NotifierSettings")

    definitions = [
        node
        for node in notifier_cls.body
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "PIPELINE_STEPS_BY_SOURCE"
    ]

    assert len(definitions) == 1
