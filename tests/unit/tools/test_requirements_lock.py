from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
REQUIREMENTS = REPO_ROOT / "requirements" / "requirements.txt"
LOCK = REPO_ROOT / "requirements" / "requirements.lock"


def _package_names(path: Path) -> set[str]:
    names: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        name = re.split(r"\[|==|>=|<=|~=|!=|<|>", line, maxsplit=1)[0].strip()
        if name:
            names.add(name.lower().replace("_", "-"))
    return names


def test_runtime_requirements_are_present_in_lock_file() -> None:
    runtime_names = _package_names(REQUIREMENTS)
    locked_names = _package_names(LOCK)

    assert runtime_names <= locked_names
