from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "tg_bot/storage/schema.py"
SCHEMA_LAYOUT_PATH = ROOT / "tg_bot/storage/schema_layout.py"
SCHEMA_RUNTIME_PATH = ROOT / "tg_bot/storage/schema_runtime.py"


def test_schema_module_is_split_into_layout_and_runtime_owners() -> None:
    source = SCHEMA_PATH.read_text(encoding="utf-8")

    assert SCHEMA_LAYOUT_PATH.exists(), "schema_layout.py 应该承接 DDL/索引定义"
    assert SCHEMA_RUNTIME_PATH.exists(), "schema_runtime.py 应该承接初始化与迁移编排"
    assert "CORE_TABLE_STATEMENTS = (" not in source
    assert "CORE_INDEX_STATEMENTS = (" not in source
    assert "PENDING_CHOICE_COLUMN_MIGRATIONS = (" not in source
    assert "from .schema_layout import" in source
    assert "from .schema_runtime import" in source
