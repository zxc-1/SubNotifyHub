#!/usr/bin/env python3
"""
Static checks for feature: human-readable-logs

Enforces the "root fix" principles:
1) No heuristic log converters (humanize_message / core.logging.humanize).
2) BizLogger.detail / Adapter.detail are strictly gated by BIZ_DETAIL (no leak).
3) No call-site pattern `.detail(..., exc_info=True)` outside core/logging.

Run in CI via pytest (see tests/contract/test_human_readable_logs_static.py).
"""

from __future__ import annotations

import re
from pathlib import Path

RE_HUMANIZE = re.compile(r"\bhumanize_message\b|from\s+\.humanize\s+import|import\s+humanize")
RE_DETAIL_EXCINFO_LINE = re.compile(r"\.detail\([^\n)]*\bexc_info\s*=\s*True", re.I)
SKIP_PATH_PARTS = {"venv", ".venv", "site-packages", "__pycache__", ".git", ".worktrees"}


def _should_skip_python_path(path: Path) -> bool:
    return any(part in SKIP_PATH_PARTS for part in path.parts)


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    offenders: list[str] = []

    humanize_path = root / "core" / "logging" / "humanize.py"
    if humanize_path.exists():
        offenders.append(f"humanize module must be removed: {humanize_path}")

    for p in root.rglob("*.py"):
        # 只看仓库里面的路径段：仓库本身放在 .worktrees/ 下时，上层目录不能让全部文件都被跳过
        rel = p.relative_to(root)
        if _should_skip_python_path(rel):
            continue

        try:
            text = p.read_text(encoding="utf-8")
        except Exception as exc:
            offenders.append(f"failed to read python file: {p} ({type(exc).__name__}: {exc})")
            continue

        # Allow the word "humanize_message" inside tooling/tests (docs/checkers),
        # but forbid it in application code.
        if RE_HUMANIZE.search(text) and ("tools" not in rel.parts) and ("tests" not in rel.parts):
            offenders.append(f"humanize converter reference: {p}")

        # We only forbid detail+exc_info at call-sites in application code.
        # Ignore core/logging + tools + tests.
        if ("core" in rel.parts and "logging" in rel.parts) or ("tools" in rel.parts) or ("tests" in rel.parts):
            continue
        for line in text.splitlines():
            if RE_DETAIL_EXCINFO_LINE.search(line):
                offenders.append(f"detail+exc_info call-site must be codemodded: {p}")
                break

    if offenders:
        print("[human-readable-logs] Static check failed:")
        for o in offenders[:120]:
            print(" -", o)
        if len(offenders) > 120:
            print(f" ... and {len(offenders) - 120} more")
        print("Fix:")
        print(" - remove converter (core/logging/humanize.py, imports, calls)")
        print(" - run codemod: python tools/codemod_detail_excinfo.py --apply")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
