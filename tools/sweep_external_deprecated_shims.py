"""扫描仓外工作区中的 deprecated shim 命中。

目标：
1. 给 owner 提供统一的外部盘点脚本，避免每次手抄 `rg`。
2. 同时区分 Python 真实导入与纯文本提及，减少把说明文档误判成活跃消费。
"""

from __future__ import annotations

import argparse
import ast
import json
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

from tools.audit_deprecated_shim_surface import DEPRECATED_SHIMS

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXCLUDE_PATHS = (
    REPO_ROOT,
    REPO_ROOT.parent / "SubNotifyHub.__local_backup__",
)

TEXT_EXTENSIONS = {
    ".py",
    ".sh",
    ".ps1",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".ini",
    ".cfg",
    ".env",
    ".service",
    ".js",
    ".ts",
    ".jsx",
    ".tsx",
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
    "node_modules",
}

TEXT_REF_PATTERNS = {shim: re.compile(rf"(?<![\w.]){re.escape(shim)}(?![\w.])") for shim in DEPRECATED_SHIMS}

OWNER_GROUPS = (
    {
        "slug": "settings",
        "owner": "Settings owner",
        "modules": ("settings._legacy_all",),
        "scope": "本机工作区 + deploy 仓 / cron / plugin 目录",
        "follow_up": "继续确认 deploy / cron / 外部私仓",
    },
    {
        "slug": "core",
        "owner": "Core owner",
        "modules": (
            "core.logging_setup",
            "core.bizlogger_adapter",
            "core.env_store",
        ),
        "scope": "本机工作区 + 运维脚本 / 初始化脚本 / 下游集成仓",
        "follow_up": "继续确认 deploy / 集成仓 / 私有脚本目录",
    },
    {
        "slug": "notifier",
        "owner": "Notifier owner",
        "modules": (
            "notifier.config",
            "notifier.models",
            "notifier.services",
            "notifier.security",
        ),
        "scope": "本机工作区 + 旧配置脚本 / 序列化脚本 / 处理链脚本",
        "follow_up": "继续确认 deploy / cron / 外部私仓",
    },
)
OWNER_GROUP_BY_SLUG = {group["slug"]: group for group in OWNER_GROUPS}


@dataclass(frozen=True)
class SweepRecord:
    module: str
    path: str
    line: int
    mechanism: str
    snippet: str


def _normalize_paths(paths: Sequence[str | Path]) -> tuple[Path, ...]:
    normalized: list[Path] = []
    for item in paths:
        path = Path(item).expanduser().resolve()
        if path not in normalized:
            normalized.append(path)
    return tuple(normalized)


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _should_skip(path: Path, exclude_paths: Sequence[Path]) -> bool:
    if any(part in SKIP_DIR_NAMES for part in path.parts):
        return True
    return any(_is_relative_to(path, excluded) for excluded in exclude_paths)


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


def iter_workspace_files(roots: Sequence[Path], exclude_paths: Sequence[Path]) -> Iterable[Path]:
    for root in roots:
        if not root.exists():
            continue
        if root.is_file():
            if not _should_skip(root, exclude_paths):
                yield root
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if _should_skip(path, exclude_paths):
                continue
            yield path


def scan_python_imports(path: Path) -> list[SweepRecord]:
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return []

    records: list[SweepRecord] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in DEPRECATED_SHIMS:
                    records.append(
                        SweepRecord(
                            module=alias.name,
                            path=path.as_posix(),
                            line=node.lineno,
                            mechanism="import",
                            snippet=_snippet_at_line(source, node.lineno),
                        )
                    )
        elif isinstance(node, ast.ImportFrom):
            module_name = node.module or ""
            if module_name in DEPRECATED_SHIMS:
                records.append(
                    SweepRecord(
                        module=module_name,
                        path=path.as_posix(),
                        line=node.lineno,
                        mechanism="from_import",
                        snippet=_snippet_at_line(source, node.lineno),
                    )
                )
        elif isinstance(node, ast.Call):
            for mechanism, target in _iter_dynamic_import_targets(node):
                if target in DEPRECATED_SHIMS:
                    records.append(
                        SweepRecord(
                            module=target,
                            path=path.as_posix(),
                            line=node.lineno,
                            mechanism=mechanism,
                            snippet=_snippet_at_line(source, node.lineno),
                        )
                    )
    return sorted(records, key=lambda item: (item.path, item.line, item.module, item.mechanism))


def scan_text_references(path: Path) -> list[SweepRecord]:
    if path.suffix not in TEXT_EXTENSIONS and path.name not in {".env"}:
        return []
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []

    records: list[SweepRecord] = []
    for lineno, line in enumerate(source.splitlines(), start=1):
        for shim, pattern in TEXT_REF_PATTERNS.items():
            if pattern.search(line):
                records.append(
                    SweepRecord(
                        module=shim,
                        path=path.as_posix(),
                        line=lineno,
                        mechanism="text_reference",
                        snippet=line.strip(),
                    )
                )
    return records


def summarize(records: Iterable[SweepRecord]) -> dict[str, int]:
    summary = {shim: 0 for shim in DEPRECATED_SHIMS}
    for item in records:
        summary[item.module] = summary.get(item.module, 0) + 1
    return summary


def filter_surface_by_modules(surface: dict[str, object], modules: Sequence[str]) -> dict[str, object]:
    module_set = set(modules)
    actual_imports = [item for item in surface["actual_imports"] if item.module in module_set]
    text_references = [item for item in surface["text_references"] if item.module in module_set]
    return {
        "roots": surface["roots"],
        "exclude_paths": surface["exclude_paths"],
        "scanned_files": surface["scanned_files"],
        "actual_imports": actual_imports,
        "text_references": text_references,
        "summary": {
            "actual_imports": summarize(actual_imports),
            "text_references": summarize(text_references),
        },
    }


def collect_workspace_surface(
    roots: Sequence[str | Path],
    *,
    exclude_paths: Sequence[str | Path] = (),
) -> dict[str, object]:
    normalized_roots = _normalize_paths(roots)
    normalized_excludes = _normalize_paths((*DEFAULT_EXCLUDE_PATHS, *exclude_paths))

    actual_imports: list[SweepRecord] = []
    text_references: list[SweepRecord] = []
    scanned_files = 0

    for path in iter_workspace_files(normalized_roots, normalized_excludes):
        scanned_files += 1
        if path.suffix == ".py":
            actual_imports.extend(scan_python_imports(path))
        text_references.extend(scan_text_references(path))

    actual_keys = {(item.path, item.line, item.module) for item in actual_imports}
    filtered_text_refs = [item for item in text_references if (item.path, item.line, item.module) not in actual_keys]

    return {
        "roots": [path.as_posix() for path in normalized_roots],
        "exclude_paths": [path.as_posix() for path in normalized_excludes],
        "scanned_files": scanned_files,
        "actual_imports": sorted(actual_imports, key=lambda item: (item.path, item.line, item.module, item.mechanism)),
        "text_references": sorted(
            filtered_text_refs,
            key=lambda item: (item.path, item.line, item.module, item.mechanism),
        ),
        "summary": {
            "actual_imports": summarize(actual_imports),
            "text_references": summarize(filtered_text_refs),
        },
    }


def render_human_report(surface: dict[str, object]) -> str:
    actual_imports = surface["actual_imports"]
    text_references = surface["text_references"]
    summary = surface["summary"]

    lines = [
        "外部 deprecated shim 盘点报告",
        f"- 扫描根目录: {len(surface['roots'])}",
        f"- 排除路径: {len(surface['exclude_paths'])}",
        f"- 已扫描文件: {surface['scanned_files']}",
        f"- 真实导入命中: {len(actual_imports)}",
        f"- 纯文本提及: {len(text_references)}",
    ]

    if not actual_imports and not text_references:
        lines.append("- 结论: 未发现 deprecated shim 命中。")
        return "\n".join(lines)

    lines.append("- 模块汇总:")
    for shim in DEPRECATED_SHIMS:
        actual_count = summary["actual_imports"][shim]
        text_count = summary["text_references"][shim]
        if actual_count == 0 and text_count == 0:
            continue
        lines.append(f"  - {shim}: import={actual_count}, text={text_count}")

    if actual_imports:
        lines.append("- 真实导入样本:")
        for item in actual_imports[:20]:
            lines.append(f"  - {item.module} @ {item.path}:{item.line} [{item.mechanism}] {item.snippet}")

    if text_references:
        lines.append("- 纯文本提及样本:")
        for item in text_references[:20]:
            lines.append(f"  - {item.module} @ {item.path}:{item.line} [{item.mechanism}] {item.snippet}")

    return "\n".join(lines)


def _collect_group_hits(surface: dict[str, object], modules: Sequence[str]) -> list[SweepRecord]:
    module_set = set(modules)
    records = []
    for item in surface["actual_imports"]:
        if item.module in module_set:
            records.append(item)
    for item in surface["text_references"]:
        if item.module in module_set:
            records.append(item)
    return records


def render_tracker_markdown(
    surface: dict[str, object],
    *,
    as_of: str,
    owner_groups: Sequence[dict[str, object]] | None = None,
) -> str:
    selected_groups = tuple(owner_groups or OWNER_GROUPS)
    command = (
        "python -m tools.sweep_external_deprecated_shims "
        + " ".join(surface["roots"])
    )
    if surface["exclude_paths"]:
        command += " " + " ".join(f"--exclude-path {path}" for path in surface["exclude_paths"])
    if len(selected_groups) == 1:
        command += f" --owner-group {selected_groups[0]['slug']}"
    command += f" --as-of {as_of} --tracker-markdown"

    lines = [
        "## 4.3 首轮盘点记录模板（脚本输出）",
        "",
        "| 责任域 | 本次盘点范围 | 使用命令 | 结果摘要 | 下一步 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for group in selected_groups:
        hits = _collect_group_hits(surface, group["modules"])
        if hits:
            sample = hits[0]
            summary = (
                f"{as_of}：发现 {len(hits)} 处命中；首个样本 {sample.module} @ "
                f"{sample.path}:{sample.line}"
            )
            next_step = "补 owner 认领、确认 caller 来源与迁移日期"
        else:
            summary = f"{as_of}：统一脚本复核未发现命中（scanned_files={surface['scanned_files']}）"
            next_step = group["follow_up"]
        lines.append(
            "| `{owner}` | `{scope}` | ``{command}`` | `{summary}` | `{next_step}` |".format(
                owner=group["owner"],
                scope=group["scope"],
                command=command,
                summary=summary,
                next_step=next_step,
            )
        )

    actual_count = len(surface["actual_imports"])
    text_count = len(surface["text_references"])
    caller_summary = (
        f"未发现新增 caller；actual_imports={actual_count}，text_references={text_count}"
        if actual_count == 0 and text_count == 0
        else f"发现命中；actual_imports={actual_count}，text_references={text_count}"
    )
    unresolved = (
        "deploy / cron / 私仓范围仍未确认"
        if actual_count == 0 and text_count == 0
        else "命中来源仍待 owner 确认和迁移排期"
    )
    next_action = (
        "补 owner 认领；按 runbook 拉 import-hit；继续盘 deploy / cron / 私仓"
        if actual_count == 0 and text_count == 0
        else "补 owner 认领；核对命中来源；按 runbook 拉 import-hit"
    )

    lines.extend(
        [
            "",
            "## 5.1 首周 review 记录模板（脚本输出）",
            "",
            "| 周期 | owner | 新增 caller_file / caller_module | 未迁移调用方 | 下周动作 | 风险级别 |",
            "| --- | --- | --- | --- | --- | --- |",
            (
                f"| `{as_of}（脚本基线）` | `仓库维护人（待转交 owner）` | "
                f"`{caller_summary}` | `{unresolved}` | `{next_action}` | `中` |"
            ),
        ]
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="扫描仓外工作区中的 deprecated shim 命中")
    parser.add_argument("roots", nargs="+", help="要扫描的根目录或文件")
    parser.add_argument(
        "--exclude-path",
        action="append",
        default=[],
        help="额外排除的目录或文件，可重复传入",
    )
    parser.add_argument(
        "--as-of",
        default=date.today().isoformat(),
        help="生成 tracker markdown 时使用的日期，默认当天",
    )
    parser.add_argument(
        "--owner-group",
        choices=("all", "settings", "core", "notifier"),
        default="all",
        help="按 owner 责任域过滤输出，默认 all",
    )
    parser.add_argument("--json", action="store_true", help="输出 JSON 结果")
    parser.add_argument("--tracker-markdown", action="store_true", help="输出可直接粘贴进 tracker 的 Markdown")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.json and args.tracker_markdown:
        parser.error("--json 和 --tracker-markdown 不能同时使用")
    surface = collect_workspace_surface(args.roots, exclude_paths=args.exclude_path)
    selected_groups = OWNER_GROUPS
    if args.owner_group != "all":
        selected_groups = (OWNER_GROUP_BY_SLUG[args.owner_group],)
        surface = filter_surface_by_modules(surface, selected_groups[0]["modules"])

    if args.json:
        serializable = {
            "roots": surface["roots"],
            "exclude_paths": surface["exclude_paths"],
            "scanned_files": surface["scanned_files"],
            "summary": surface["summary"],
            "actual_imports": [asdict(item) for item in surface["actual_imports"]],
            "text_references": [asdict(item) for item in surface["text_references"]],
        }
        print(json.dumps(serializable, ensure_ascii=False, indent=2))
    elif args.tracker_markdown:
        print(render_tracker_markdown(surface, as_of=args.as_of, owner_groups=selected_groups))
    else:
        print(render_human_report(surface))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
