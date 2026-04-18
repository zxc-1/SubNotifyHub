from __future__ import annotations

import ast
from pathlib import Path


def test_crawler_usecases_does_not_import_private_snapshot_symbols() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    tree = ast.parse(source, filename="services/crawler/usecases.py")

    private_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "services.crawler.admin_runtime_snapshot":
            private_imports.extend(alias.name for alias in node.names if alias.name.startswith("_"))

    assert private_imports == []
