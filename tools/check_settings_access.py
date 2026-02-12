"""CI guardrail: keep Settings access layered and injectable.

Rule:
  - Deeper layers (application/, integrations/) must not directly import
    :func:`settings.runtime.get_settings`. They should import
    :func:`ports.settings_provider.get_settings` instead, so tests and alternate
    bootstraps can inject a provider.

Usage:
  python -m tools.check_settings_access

Exit code 1 on violations.
"""

from __future__ import annotations

from core.logging import get_biz_logger
from core.exceptions import safe_call

biz = get_biz_logger(__name__)


import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

SCAN_DIRS = [
    "application",
    "integrations",
]

FORBIDDEN_PATTERNS = [
    "from settings.runtime import get_settings",
    "import settings.runtime",
]

# Allow a tiny list of files where the runtime provider is intentionally wired.
ALLOWLIST = {
    # None for now.
}


@safe_call(catch=(OSError, IOError, UnicodeDecodeError), default="", log_level="debug")
def _read_file_text(path: Path) -> str:
    """安全读取文件内容。"""
    return path.read_text(encoding="utf-8", errors="ignore")


def main() -> int:
    violations: list[str] = []
    for d in SCAN_DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for f in base.rglob("*.py"):
            if "__pycache__" in f.parts:
                continue
            rel = str(f.relative_to(ROOT)).replace("\\", "/")
            if rel in ALLOWLIST:
                continue
            txt = _read_file_text(f)
            if not txt:
                continue
            for pat in FORBIDDEN_PATTERNS:
                if pat in txt:
                    violations.append(f"{rel}: forbidden Settings runtime import ({pat})")

    if violations:
        sys.stderr.write("Settings access guardrail failed:\n")
        for v in violations:
            sys.stderr.write(f"  - {v}\n")
        sys.stderr.write("\nFix: replace with `from ports.settings_provider import get_settings`.\n")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
