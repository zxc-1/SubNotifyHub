from __future__ import annotations

from pathlib import Path

from tools.audit_deprecated_shim_surface import (
    classify_path,
    collect_surface,
    render_human_report,
    scan_python_imports,
    scan_text_references,
)


def test_scan_python_imports_detects_static_and_dynamic_imports(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    runtime_file = root / "app" / "consumer.py"
    runtime_file.parent.mkdir(parents=True)
    runtime_file.write_text(
        "\n".join(
            [
                "import importlib",
                "from core.logging_setup import init_logging",
                "module = importlib.import_module('notifier.config')",
                "text = 'from core.env_store import update_env_file'",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    records = scan_python_imports(runtime_file)

    assert [(item.module, item.mechanism, item.line) for item in records] == [
        ("core.logging_setup", "from_import", 2),
        ("notifier.config", "importlib.import_module", 3),
    ]


def test_scan_text_references_keeps_docs_and_string_literals(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    doc_file = root / "notes" / "guide.md"
    doc_file.parent.mkdir(parents=True)
    doc_file.write_text(
        "请将 notifier.config 迁移到 settings.runtime\n",
        encoding="utf-8",
    )

    records = scan_text_references(doc_file)

    assert len(records) == 1
    assert records[0].module == "notifier.config"
    assert records[0].mechanism == "text_reference"


def test_collect_surface_filters_text_reference_duplicates(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    file_path = root / "tests" / "sample.py"
    file_path.parent.mkdir(parents=True)
    file_path.write_text("from core.env_store import update_env_file\n", encoding="utf-8")

    monkeypatch.setattr("tools.audit_deprecated_shim_surface.REPO_ROOT", root)

    surface = collect_surface(root)

    assert len(surface["actual_imports"]) == 1
    assert surface["actual_imports"][0].module == "core.env_store"
    assert surface["text_references"] == []


def test_classify_path_uses_repo_zones(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    monkeypatch.setattr("tools.audit_deprecated_shim_surface.REPO_ROOT", root)

    assert classify_path(root / "tests" / "a.py") == "tests"
    assert classify_path(root / "tools" / "a.py") == "tools"
    assert classify_path(root / "scripts" / "a.py") == "scripts"
    assert classify_path(root / "notes" / "a.md") == "docs"
    assert classify_path(root / "app" / "a.py") == "runtime"


def test_render_human_report_contains_summary_sections(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "repo"
    runtime_file = root / "app" / "consumer.py"
    runtime_file.parent.mkdir(parents=True)
    runtime_file.write_text("from core.bizlogger_adapter import get_biz_logger_adapter\n", encoding="utf-8")
    doc_file = root / "notes" / "guide.md"
    doc_file.parent.mkdir(parents=True, exist_ok=True)
    doc_file.write_text("迁移 core.bizlogger_adapter 到 core.logging\n", encoding="utf-8")

    monkeypatch.setattr("tools.audit_deprecated_shim_surface.REPO_ROOT", root)
    surface = collect_surface(root)
    report = render_human_report(surface)

    assert "真实导入消费: 1" in report
    assert "纯文本提及: 1" in report
    assert "core.bizlogger_adapter" in report
