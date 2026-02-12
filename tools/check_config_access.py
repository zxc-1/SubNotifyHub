"""CI guardrail: prevent config access from drifting back into chaos.

Rules (scheme A):
- Application config should be accessed via Settings (get_settings()).
- dotenv loaders must not appear outside settings/config modules.
- Direct os.getenv("<SETTING_KEY>") is forbidden for keys that exist in Settings.

This script is intentionally lightweight and dependency-free.

Usage:
  python -m tools.check_config_access

Exit code 1 on violations.
"""

from __future__ import annotations

from core.logging import get_biz_logger
from core.exceptions import safe_call

biz = get_biz_logger(__name__)


import re
import sys
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]

# Files/modules allowed to mention dotenv loaders (they own config loading).
DOTENV_ALLOWLIST: set[str] = {
    "notifier/config.py",
    "notifier/settings/all.py",
    "api/debug.py",
    "core/fs.py",  # env file parser/dumper
}

# Where os.getenv(...) is acceptable (process/runtime/diagnostics only).
# Keep tight to prevent drift back into scattered config access.
GETENV_ALLOWLIST: set[str] = {
    "api/debug.py",
    "core/version.py",
    "core/env_store.py",
    "core/env_utils.py",
    "core/runtime_env.py",
    "core/logging_setup.py",
    "core/poster_cache.py",
    "core/services/poster_cache_evict.py",
    "notifier/settings/all.py",
    # Infrastructure modules that need direct env access
    "core/legacy_migrations.py",
    "core/cache/poster_cache.py",
    "core/db/pool_config.py",
    "core/logging/bizlog.py",
    "core/logging/logging_setup.py",
}

# Also allow any core/bootstrap_*.py modules.
GETENV_ALLOWLIST_PREFIXES: tuple[str, ...] = (
    "core/bootstrap_",
)

# Directories to scan (keep it focused to app code; allow tests/tools to use env freely).
SCAN_DIRS: list[str] = [
    "admin",
    "api",
    "core",
    "forward_bridge",
    "integrations",
    "notifier",
    "ports",
    "tg_bot",
]

DOTENV_PAT = re.compile(r"\b(load_dotenv|dotenv_values)\s*\(", re.M)
GETENV_ANY_PAT = re.compile(r"\bos\.getenv\s*\(", re.M)
GETENV_PAT = re.compile(r"os\.getenv\(\s*([\"\'])([A-Z][A-Z0-9_]+)\1", re.M)


def _iter_py_files() -> Iterable[Path]:
    for d in SCAN_DIRS:
        p = ROOT / d
        if not p.exists():
            continue
        for f in p.rglob("*.py"):
            if "__pycache__" in f.parts:
                continue
            yield f


@safe_call(catch=(OSError, IOError), default=set(), log_level="debug")
def _settings_keys() -> set[str]:
    """Extract Settings field names from notifier/settings/all.py (uppercase attrs)."""
    path = ROOT / "notifier" / "settings" / "all.py"
    txt = path.read_text(encoding="utf-8", errors="ignore")
    return set(re.findall(r"^\s+([A-Z][A-Z0-9_]+)\s*:\s*", txt, flags=re.M))


@safe_call(catch=(OSError, IOError), default="", log_level="debug")
def _read_file_text(path: Path) -> str:
    """安全读取文件内容。"""
    return path.read_text(encoding="utf-8", errors="ignore")


def main() -> int:
    settings_keys = _settings_keys()
    violations: list[str] = []

    for f in _iter_py_files():
        rel = str(f.relative_to(ROOT)).replace("\\", "/")
        txt = _read_file_text(f)
        if not txt:
            continue

        # 1) dotenv loaders outside allowlist
        if rel not in DOTENV_ALLOWLIST:
            m = DOTENV_PAT.search(txt)
            if m:
                violations.append(f"{rel}: forbidden dotenv loader usage: {m.group(1)}(...)")

        # 2) no direct os.getenv(...) outside allowlist (process/runtime/diagnostics)
        if rel not in GETENV_ALLOWLIST and not rel.startswith(GETENV_ALLOWLIST_PREFIXES):
            m = GETENV_ANY_PAT.search(txt)
            if m:
                violations.append(f"{rel}: forbidden os.getenv usage (use get_settings() or runtime helpers)")

        # 2) os.getenv("<SETTING_KEY>") for keys that exist in Settings
        if rel not in GETENV_ALLOWLIST:
            for m in GETENV_PAT.finditer(txt):
                key = m.group(2)
                if key in settings_keys:
                    violations.append(f"{rel}: forbidden os.getenv for Settings key: {key}")

    if violations:
        sys.stderr.write("Config access guardrail failed:\n")
        for v in violations:
            sys.stderr.write(f"  - {v}\n")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
