from __future__ import annotations

import py_compile
from pathlib import Path


def test_crawler_service_compiles_without_syntax_error() -> None:
    py_compile.compile(
        str(Path("crawler/service.py")),
        doraise=True,
    )
