from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "build", "dist"}


def _python_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*.py"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        files.append(path)
    return files


def test_repo_python_code_does_not_use_datetime_utcnow() -> None:
    offenders: list[str] = []
    needle = "datetime." + "utcnow("
    for path in _python_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        if needle in text:
            offenders.append(str(path.relative_to(ROOT)))

    assert offenders == []
