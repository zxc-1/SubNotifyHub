"""审计 deprecated shim 在仓库内的消费面。

目标：
1. 区分真实导入消费与纯文本提及，避免 grep 一把梭把文档和示例一起算成依赖。
2. 给 compat retire 提供可重复执行的基线，而不是每次靠肉眼盘点。
"""

from __future__ import annotations

import argparse
import ast
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]

DEPRECATED_SHIMS = (
    "settings._legacy_all",
    "core.logging_setup",
    "core.bizlogger_adapter",
    "core.env_store",
    "notifier.config",
    "notifier.models",
    "notifier.services",
    "notifier.security",
)

TEXT_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".rst",
    ".toml",
    ".ini",
    ".cfg",
    ".yaml",
    ".yml",
    ".json",
    ".sh",
}

SKIP_DIR_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".hypothesis",
    ".venv",
    "venv",
    "dist",
    "build",
}

TEXT_REF_PATTERNS = {shim: re.compile(rf"(?<![\w.]){re.escape(shim)}(?![\w.])") for shim in DEPRECATED_SHIMS}


@dataclass(frozen=True)
class SurfaceRecord:
    module: str
    path: str
    line: int
    category: str
    mechanism: str
    snippet: str


def display_path(path: Path) -> str:
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def classify_path(path: Path) -> str:
    rel = display_path(path)
    if rel.startswith(".kiro/"):
        return "docs"
    if path.suffix in {".md", ".rst", ".txt"}:
        return "docs"
    if rel.startswith("tests/"):
        return "tests"
    if rel.startswith("tools/"):
        return "tools"
    if rel.startswith("scripts/"):
        return "scripts"
    if rel.startswith("docs/"):
        return "docs"
    return "runtime"


def iter_repo_files(root: Path = REPO_ROOT) -> Iterable[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIR_NAMES for part in path.parts):
            continue
        yield path


def _snippet_at_line(source: str, lineno: int) -> str:
    lines = source.splitlines()
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()
    return ""


def _iter_dynamic_import_targets(node: ast.Call) -> Iterable[tuple[str, str]]:
    if isinstance(node.func, ast.Attribute):
        if (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "importlib"
            and node.func.attr == "import_module"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            yield "importlib.import_module", node.args[0].value
    elif isinstance(node.func, ast.Name) and node.func.id == "__import__":
        if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            yield "__import__", node.args[0].value


def scan_python_imports(path: Path) -> list[SurfaceRecord]:
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return []

    rel = display_path(path)
    category = classify_path(path)
    records: list[SurfaceRecord] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in DEPRECATED_SHIMS:
                    records.append(
                        SurfaceRecord(
                            module=alias.name,
                            path=rel,
                            line=node.lineno,
                            category=category,
                            mechanism="import",
                            snippet=_snippet_at_line(source, node.lineno),
                        )
                    )
        elif isinstance(node, ast.ImportFrom):
            module_name = node.module or ""
            if module_name in DEPRECATED_SHIMS:
                records.append(
                    SurfaceRecord(
                        module=module_name,
                        path=rel,
                        line=node.lineno,
                        category=category,
                        mechanism="from_import",
                        snippet=_snippet_at_line(source, node.lineno),
                    )
                )
        elif isinstance(node, ast.Call):
            for mechanism, target in _iter_dynamic_import_targets(node):
                if target in DEPRECATED_SHIMS:
                    records.append(
                        SurfaceRecord(
                            module=target,
                            path=rel,
                            line=node.lineno,
                            category=category,
                            mechanism=mechanism,
                            snippet=_snippet_at_line(source, node.lineno),
                        )
                    )

    return sorted(records, key=lambda item: (item.path, item.line, item.module, item.mechanism))


def scan_text_references(path: Path) -> list[SurfaceRecord]:
    if path.suffix not in TEXT_EXTENSIONS:
        return []
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []

    rel = display_path(path)
    category = classify_path(path)
    records: list[SurfaceRecord] = []

    for lineno, line in enumerate(source.splitlines(), start=1):
        for shim, pattern in TEXT_REF_PATTERNS.items():
            if pattern.search(line):
                records.append(
                    SurfaceRecord(
                        module=shim,
                        path=rel,
                        line=lineno,
                        category=category,
                        mechanism="text_reference",
                        snippet=line.strip(),
                    )
                )

    return records


def collect_surface(root: Path = REPO_ROOT) -> dict[str, list[SurfaceRecord]]:
    actual_imports: list[SurfaceRecord] = []
    text_references: list[SurfaceRecord] = []

    for path in iter_repo_files(root):
        if path.suffix == ".py":
            actual_imports.extend(scan_python_imports(path))
        text_references.extend(scan_text_references(path))

    actual_keys = {(item.path, item.line, item.module) for item in actual_imports}
    filtered_text_refs = [item for item in text_references if (item.path, item.line, item.module) not in actual_keys]

    return {
        "actual_imports": sorted(actual_imports, key=lambda item: (item.category, item.path, item.line, item.module)),
        "text_references": sorted(filtered_text_refs, key=lambda item: (item.category, item.path, item.line, item.module)),
    }


def summarize(records: Iterable[SurfaceRecord]) -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for item in records:
        category_summary = summary.setdefault(item.category, {})
        category_summary[item.module] = category_summary.get(item.module, 0) + 1
    return summary


def render_human_report(surface: dict[str, list[SurfaceRecord]]) -> str:
    lines = ["Deprecated shim surface audit", ""]

    for bucket_name, title in (
        ("actual_imports", "真实导入消费"),
        ("text_references", "纯文本提及"),
    ):
        records = surface[bucket_name]
        lines.append(f"{title}: {len(records)}")
        summary = summarize(records)
        if not records:
            lines.append("  - 无")
            lines.append("")
            continue
        for category in sorted(summary):
            lines.append(f"  - {category}:")
            for module in sorted(summary[category]):
                lines.append(f"    - {module}: {summary[category][module]}")
        lines.append("")
        for item in records:
            lines.append(f"    [{item.category}] {item.path}:{item.line} {item.module} ({item.mechanism}) :: {item.snippet}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _json_ready(surface: dict[str, list[SurfaceRecord]]) -> dict[str, list[dict[str, object]]]:
    return {key: [asdict(item) for item in value] for key, value in surface.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit deprecated shim usage surface inside the repository.")
    parser.add_argument(
        "--json",
        action="store_true",
        help="输出 JSON，便于后续脚本消费。",
    )
    args = parser.parse_args(argv)

    surface = collect_surface()
    if args.json:
        print(json.dumps(_json_ready(surface), ensure_ascii=False, indent=2))
    else:
        print(render_human_report(surface), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
