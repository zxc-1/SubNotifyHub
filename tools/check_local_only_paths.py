"""Guardrail: block local-only files from being tracked or staged."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import PurePosixPath

FORBIDDEN_EXACT = {".env"}
FORBIDDEN_PREFIXES = ("data/", "docs/")
FORBIDDEN_DOTENV_PREFIX = ".env."
ALLOWED_EXACT = {".env.example"}
ALLOWED_PREFIXES = ("docs/superpowers/",)

GIT_LOCAL_ENV_VARS = {
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_CONFIG",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_OBJECT_DIRECTORY",
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_GRAFT_FILE",
    "GIT_INDEX_FILE",
    "GIT_NO_REPLACE_OBJECTS",
    "GIT_REPLACE_REF_BASE",
    "GIT_PREFIX",
    "GIT_SHALLOW_FILE",
    "GIT_COMMON_DIR",
}


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in GIT_LOCAL_ENV_VARS:
        env.pop(name, None)
    return env


def _normalize(path: str) -> str:
    normalized = str(PurePosixPath(str(path).strip()))
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def is_forbidden_path(path: str) -> bool:
    normalized = _normalize(path)
    if not normalized or normalized in ALLOWED_EXACT:
        return False
    if any(normalized == prefix[:-1] or normalized.startswith(prefix) for prefix in ALLOWED_PREFIXES):
        return False
    if normalized in FORBIDDEN_EXACT:
        return True
    if normalized.startswith(FORBIDDEN_DOTENV_PREFIX):
        return True
    return any(normalized == prefix[:-1] or normalized.startswith(prefix) for prefix in FORBIDDEN_PREFIXES)


def find_forbidden_paths(paths: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    offenders: list[str] = []
    for raw in paths:
        normalized = _normalize(raw)
        if normalized in seen or not is_forbidden_path(normalized):
            continue
        seen.add(normalized)
        offenders.append(normalized)
    return offenders


def _tracked_files() -> list[str]:
    result = subprocess.run(["git", "ls-files", "-z"], check=False, capture_output=True, env=_git_env())
    if result.returncode != 0:
        return []
    return [item for item in result.stdout.decode("utf-8", errors="ignore").split("\x00") if item]


def main(argv: list[str] | None = None) -> int:
    paths = list(argv or []) or _tracked_files()
    offenders = find_forbidden_paths(paths)
    if not offenders:
        print("[OK] local-only tracked path guard passed")
        return 0

    print("[FAIL] local-only files must not be tracked or staged:", file=sys.stderr)
    for path in offenders:
        print(f"  - {path}", file=sys.stderr)
    print("\nKeep these files local. Remove them from Git or move reusable examples to allowed sample files.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
