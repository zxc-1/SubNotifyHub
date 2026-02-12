from __future__ import annotations

"""Check basic layer dependency rules.

This is a lightweight alternative to import-linter.
It fails the commit if forbidden imports appear, preventing gradual architecture
erosion.

Rules (coarse but effective)
----------------------------
- domain/** must not import: application, integrations, notifier, tg_bot, api, admin, bootstrap
- application/** must not import: integrations, notifier, tg_bot, api, admin, bootstrap
- ports/** must not import: notifier, tg_bot, api, admin, bootstrap (ports should be dependency-light)
- core/** should not import feature layers (notifier/tg_bot/api/admin/integrations); core may import ports.

Notes:
- This is best-effort. Dynamic imports are allowed.
"""

import ast
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN = {
    # domain must remain pure business logic
    "domain": {
        "application",
        "ports",
        "core",
        "integrations",
        "notifier",
        "tg_bot",
        "api",
        "admin",
        "bootstrap",
        "settings",
        "compat",
    },
    # application may orchestrate domain/ports/core utilities, but must not import
    # interface/feature impl layers
    "application": {"integrations", "notifier", "tg_bot", "api", "admin", "bootstrap", "settings", "compat"},
    # ports are interfaces only
    "ports": {"integrations", "notifier", "tg_bot", "api", "admin", "bootstrap", "settings", "application", "compat"},
    # core should stay infrastructure-only (allow bootstrap wiring, but keep feature layers out)
    "core": {"notifier", "tg_bot", "api", "admin", "integrations", "compat"},
    # integrations must not import interface/feature layers
    "integrations": {"tg_bot", "api", "admin", "notifier", "application", "bootstrap", "settings", "compat"},
    # notifier must not import infra implementations directly
    "notifier": {"integrations", "api", "admin", "bootstrap", "compat"},
    # tg_bot is a UI/feature layer; keep it from pulling in API/admin/bootstrap details
    "tg_bot": {"api", "admin", "bootstrap", "compat"},
}

SKIP_DIRS = {".venv", "venv", "__pycache__", ".git", "static", "tests/snapshots"}


def iter_py_files() -> Iterable[Path]:
    for p in REPO_ROOT.rglob("*.py"):
        rel = p.relative_to(REPO_ROOT).as_posix()
        if any(rel.startswith(d) for d in SKIP_DIRS):
            continue
        yield p


def top_pkg_from_import(node: ast.AST) -> str | None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            return alias.name.split(".")[0]
    elif isinstance(node, ast.ImportFrom):
        if node.level and node.level > 0:
            return None
        if node.module:
            return node.module.split(".")[0]
    return None


def layer_of(path: Path) -> str | None:
    parts = path.relative_to(REPO_ROOT).parts
    if not parts:
        return None
    top = parts[0]
    return top if top in FORBIDDEN else None


def main() -> int:
    errors: list[str] = []
    for f in iter_py_files():
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        except Exception as e:
            errors.append(f"{f}: parse failed: {e}")
            continue

        rel = f.relative_to(REPO_ROOT).as_posix()
        top = rel.split("/", 1)[0] if "/" in rel else rel
        layer = layer_of(f)
        forbidden = FORBIDDEN.get(layer or "", set())

        for node in ast.walk(tree):
            pkg = top_pkg_from_import(node)
            if not pkg:
                continue
            # Global invariant: compat shims must not be imported from real code.
            if pkg == "compat" and top != "compat":
                errors.append(f"{rel}: forbidden import '{pkg}' (compat shims must not leak)")
                continue

            if layer is not None and pkg in forbidden:
                errors.append(f"{rel}: forbidden import '{pkg}' in layer '{layer}'")

    if errors:
        print("Layering import violations:")
        for e in errors:
            print("  -", e)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
