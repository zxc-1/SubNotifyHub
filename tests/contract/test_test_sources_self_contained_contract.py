from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SELF = Path(__file__).relative_to(ROOT).as_posix()

TEST_SOURCE_ROOTS = ("tests", "frontend/tests")
FORBIDDEN_CONTRACT_SOURCE_PATTERNS = (
    (
        "design/spec citation",
        re.compile(r"design\.md|设计稿|设计文档|Validates:.*\.md|admin-[\w-]+\.md"),
    ),
    (
        "repository document source",
        re.compile(
            r"(?:DOC|PLAN|SPEC|REGISTER)[A-Z0-9_]*\s*=.*docs/superpowers/(?:plans|specs)/"
            r'|(?:Path|_read|read_text)\([^\n]*(?:docs/|["\']docs["\'])'
            r'|/ ["\']docs["\']'
        ),
    ),
)


def _test_source_files() -> list[Path]:
    files: list[Path] = []
    for root_name in TEST_SOURCE_ROOTS:
        root = ROOT / root_name
        if root.exists():
            files.extend(path for path in root.rglob("*") if path.suffix in {".py", ".mjs", ".js", ".ts", ".vue"})
    return sorted(files)


def test_tests_are_self_contained_behavior_contracts_not_document_contracts() -> None:
    offenders: list[str] = []
    for path in _test_source_files():
        rel = path.relative_to(ROOT).as_posix()
        if rel == SELF:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for label, pattern in FORBIDDEN_CONTRACT_SOURCE_PATTERNS:
                if pattern.search(line):
                    offenders.append(f"{rel}:{line_no}: {label}: {line.strip()}")

    assert not offenders, (
        "Tests must encode behavior contracts directly; do not cite or read repository documents/design plans as test contracts:\n" + "\n".join(offenders)
    )
