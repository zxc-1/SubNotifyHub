"""Property test: No Deprecated Import Usage.

**Property 2: No Deprecated Import Usage**
*For any* Python file in the project (excluding shim files themselves),
the file SHALL NOT contain imports from `core.bootstrap_*` (except `core.bootstrap`),
`core.logging_setup`, `core.bizlogger_adapter`, `core.env_store`,
`notifier.{config,models,services,security}`, or `settings._legacy_all`.

**Validates: Requirements 3.1, 7.1, 7.2**

Feature: compat-layer-cleanup, Property 2: No Deprecated Import Usage
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Generator

import pytest

# Project root (SubNotifyHub directory)
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Files/directories to exclude from checking (兼容 shim 自身、测试文件等)
EXCLUDED_PATHS = {
    # Settings legacy file itself
    "settings/_legacy_all.py",
    # Core compatibility shims themselves
    "core/logging_setup.py",
    "core/bizlogger_adapter.py",
    "core/env_store.py",
    # Notifier compatibility shims themselves
    "notifier/config.py",
    "notifier/models.py",
    "notifier/services.py",
    "notifier/security.py",
    # Contract files that intentionally exercise deprecated shims
    "tests/contract/test_settings_legacy_all_boundary.py",
    "tests/contract/test_notifier_shim_boundaries.py",
    "tests/contract/test_removed_deprecated_shims.py",
    # Test files that specifically test deprecated imports
    "tests/contract/test_no_deprecated_imports.py",
}

DEPRECATED_MODULES = {
    "core.bizlogger_adapter",
    "core.env_store",
    "core.logging_setup",
    "notifier.config",
    "notifier.models",
    "notifier.security",
    "notifier.services",
    "settings._legacy_all",
}

DEPRECATED_BOOTSTRAP_MODULES = {
    "core.bootstrap_app_factory",
    "core.bootstrap_lifespan",
    "core.bootstrap_preflight",
    "core.bootstrap_wiring",
}

ALL_DEPRECATED_MODULES = DEPRECATED_MODULES | DEPRECATED_BOOTSTRAP_MODULES


def _project_relative_string(path: Path) -> str | None:
    try:
        return str(path.relative_to(PROJECT_ROOT)).replace("\\", "/")
    except ValueError:
        return None


def _is_excluded_path(path: Path) -> bool:
    rel_str = _project_relative_string(path)
    if rel_str is None:
        return False

    rel_path = Path(rel_str)
    if any(part.startswith(".") for part in rel_path.parts):
        return True
    if "__pycache__" in rel_str:
        return True
    if ".venv" in rel_str or "venv" in rel_str:
        return True

    return rel_str in EXCLUDED_PATHS


def get_all_python_files() -> Generator[Path, None, None]:
    """Generator for all Python files in the project."""
    for p in PROJECT_ROOT.rglob("*.py"):
        if _is_excluded_path(p):
            continue

        yield p


def _read_file_content(filepath: Path) -> tuple[str | None, list[str]]:
    try:
        return filepath.read_text(encoding="utf-8", errors="ignore"), []
    except Exception as exc:
        return None, [f"Could not read file: {exc}"]


def _parse_python_source(content: str, filepath: Path) -> tuple[ast.AST | None, list[str]]:
    try:
        return ast.parse(content, filename=str(filepath)), []
    except SyntaxError as exc:
        return None, [f"Could not parse file: {exc.msg} (line {exc.lineno})"]


def _relative_import_prefix(filepath: Path, level: int) -> list[str]:
    rel_str = _project_relative_string(filepath)
    if rel_str is None:
        return []

    package_parts = list(Path(rel_str).with_suffix("").parts[:-1])
    parent_count = len(package_parts) - level + 1
    if parent_count <= 0:
        return []

    return package_parts[:parent_count]


def _resolve_import_from_modules(filepath: Path, node: ast.ImportFrom) -> list[str]:
    if node.level == 0:
        if node.module:
            resolved = [node.module]
            resolved.extend(f"{node.module}.{alias.name}" for alias in node.names if alias.name != "*")
            return resolved
        return [alias.name for alias in node.names]

    resolved_prefix = _relative_import_prefix(filepath, node.level)
    if not resolved_prefix:
        return []

    if node.module:
        return [".".join(resolved_prefix + node.module.split("."))]

    return [".".join(resolved_prefix + alias.name.split(".")) for alias in node.names]


def _extract_string_literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _get_dynamic_import_target(node: ast.Call) -> str | None:
    if not node.args:
        return None

    first_arg = _extract_string_literal(node.args[0])
    if first_arg is None:
        return None

    if isinstance(node.func, ast.Name) and node.func.id == "__import__":
        return first_arg

    if isinstance(node.func, ast.Attribute):
        if isinstance(node.func.value, ast.Name) and node.func.value.id == "importlib" and node.func.attr == "import_module":
            return first_arg
    return None


def _iter_import_targets(filepath: Path, tree: ast.AST) -> Generator[tuple[str, int], None, None]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
            continue

        if isinstance(node, ast.ImportFrom):
            for module_name in _resolve_import_from_modules(filepath, node):
                yield module_name, node.lineno
            continue

        if isinstance(node, ast.Call):
            module_name = _get_dynamic_import_target(node)
            if module_name:
                yield module_name, node.lineno


def _build_violation_message(module_name: str, lineno: int, lines: list[str]) -> str:
    source_line = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else module_name
    return f"Line {lineno}: {source_line} [{module_name}]"


def _collect_deprecated_import_violations(
    filepath: Path,
    tree: ast.AST,
    lines: list[str],
) -> list[str]:
    return [
        _build_violation_message(module_name, lineno, lines)
        for module_name, lineno in _iter_import_targets(filepath, tree)
        if module_name in ALL_DEPRECATED_MODULES
    ]


def check_file_for_deprecated_imports(filepath: Path) -> list[str]:
    """Check a file for deprecated imports and return list of violations."""
    if _is_excluded_path(filepath):
        return []

    content, read_errors = _read_file_content(filepath)
    if read_errors:
        return read_errors

    assert content is not None
    tree, parse_errors = _parse_python_source(content, filepath)
    if parse_errors:
        return parse_errors

    assert tree is not None
    return _collect_deprecated_import_violations(filepath, tree, content.splitlines())


# Collect all Python files for parametrization
_all_python_files = list(get_all_python_files())


@pytest.mark.parametrize(
    "filepath",
    _all_python_files,
    ids=lambda p: str(p.relative_to(PROJECT_ROOT)).replace("\\", "/"),
)
def test_no_deprecated_imports(filepath: Path):
    """Property 2: Project files SHALL NOT use deprecated import paths.

    Feature: compat-layer-cleanup, Property 2: No Deprecated Import Usage
    Validates: Requirements 3.1, 7.1, 7.2
    """
    violations = check_file_for_deprecated_imports(filepath)

    rel_path = filepath.relative_to(PROJECT_ROOT)
    assert not violations, (
        f"File {rel_path} contains deprecated imports:\n"
        + "\n".join(f"  {v}" for v in violations)
        + "\n\nDeprecated patterns:\n"
        + "  - core.bootstrap_* (use bootstrap.* instead)\n"
        + "  - core.{logging_setup,bizlogger_adapter,env_store} (use core.logging / core.storage instead)\n"
        + "  - settings._legacy_all (use settings.all or settings.runtime instead)\n"
        + "  - notifier.{config,models,services,security} (use settings.runtime / domain.models / notifier.service.* / core.admin_auth instead)"
    )


def test_no_deprecated_imports_summary():
    """Summary test: Report all files with deprecated imports at once.

    This test provides a comprehensive overview of all violations across the project.
    """
    all_violations: dict[str, list[str]] = {}

    for filepath in get_all_python_files():
        violations = check_file_for_deprecated_imports(filepath)
        if violations:
            rel_path = str(filepath.relative_to(PROJECT_ROOT)).replace("\\", "/")
            all_violations[rel_path] = violations

    if all_violations:
        report_lines = ["Files with deprecated imports:"]
        for file_path, violations in sorted(all_violations.items()):
            report_lines.append(f"\n{file_path}:")
            for v in violations:
                report_lines.append(f"  {v}")

        pytest.fail("\n".join(report_lines))


def test_docstring_examples_do_not_count_as_deprecated_imports(tmp_path: Path):
    """文档示例里的旧导入文本不应被误判成真实 import。"""
    sample = tmp_path / "docstring_only.py"
    sample.write_text(
        '"""Migration guide.\n    from core.env_store import update_env_file\n"""\nVALUE = \'from notifier.models import NotificationContent\'\n',
        encoding="utf-8",
    )

    assert check_file_for_deprecated_imports(sample) == []


@pytest.mark.parametrize(
    "statement",
    [
        "from core.logging_setup import init_logging\n",
        "from core.bizlogger_adapter import get_biz_logger_adapter\n",
        "from core.env_store import update_env_file\n",
    ],
)
def test_core_deprecated_imports_are_detected(tmp_path: Path, statement: str):
    """core re-export 旧入口应被 guardrail 抓住。"""
    sample = tmp_path / "deprecated_import.py"
    sample.write_text(statement, encoding="utf-8")

    violations = check_file_for_deprecated_imports(sample)

    assert len(violations) == 1


@pytest.mark.parametrize(
    ("statement", "expected_module"),
    [
        ("from notifier import models\n", "notifier.models"),
        ("from core import logging_setup\n", "core.logging_setup"),
    ],
)
def test_absolute_import_from_deprecated_modules_are_detected(
    tmp_path: Path,
    statement: str,
    expected_module: str,
):
    """绝对 ImportFrom 形式的旧 shim 入口也应被 guardrail 抓住。"""
    sample = tmp_path / "deprecated_absolute_import_from.py"
    sample.write_text(statement, encoding="utf-8")

    violations = check_file_for_deprecated_imports(sample)

    assert len(violations) == 1
    assert expected_module in violations[0]


@pytest.mark.parametrize(
    ("statement", "expected_module"),
    [
        ('import importlib\nimportlib.import_module("notifier.config")\n', "notifier.config"),
        ('import importlib\nimportlib.import_module("core.logging_setup")\n', "core.logging_setup"),
        ('__import__("settings._legacy_all")\n', "settings._legacy_all"),
    ],
)
def test_dynamic_deprecated_imports_are_detected(
    tmp_path: Path,
    statement: str,
    expected_module: str,
):
    """动态导入旧入口也应被 guardrail 抓住。"""
    sample = tmp_path / "deprecated_dynamic_import.py"
    sample.write_text(statement, encoding="utf-8")

    violations = check_file_for_deprecated_imports(sample)

    assert len(violations) == 1
    assert expected_module in violations[0]


@pytest.mark.parametrize(
    ("relative_path", "statement", "expected_module"),
    [
        ("notifier/hooked_notifier.py", "from .models import NotificationContent\n", "notifier.models"),
        ("notifier/telegram/telegram_notifier.py", "from ..models import NotificationContent\n", "notifier.models"),
    ],
)
def test_relative_deprecated_imports_are_detected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    relative_path: str,
    statement: str,
    expected_module: str,
):
    """相对导入命中的旧 shim 也应被 guardrail 抓住。"""
    monkeypatch.setattr(sys.modules[__name__], "PROJECT_ROOT", tmp_path)

    sample = tmp_path / relative_path
    sample.parent.mkdir(parents=True, exist_ok=True)
    sample.write_text(statement, encoding="utf-8")

    violations = check_file_for_deprecated_imports(sample)

    assert len(violations) == 1
    assert expected_module in violations[0]


@pytest.mark.parametrize(
    "relative_path",
    [
        "tests/contract/test_settings_legacy_all_boundary.py",
        "tests/contract/test_notifier_shim_boundaries.py",
    ],
)
def test_deprecated_shim_boundary_contracts_are_excluded(relative_path: str):
    """专门验证 deprecated shim 的 contract 边界测试应被豁免。"""
    path = PROJECT_ROOT / relative_path

    assert check_file_for_deprecated_imports(path) == []
