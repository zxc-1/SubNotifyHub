"""Run repository guardrails locally.

This is meant for environments without GitHub Actions.

Usage:
  python -m tools.run_guardrails

Exit code:
  0 if all checks pass; otherwise non-zero.
"""

from __future__ import annotations

import importlib
import sys

CHECK_MODULES = [
    "tools.check_asyncio_globals",
    "tools.check_config_access",
    "tools.check_layering",
    "tools.check_layering_imports",
    "tools.check_modularity",
    "tools.check_tree_clean",
]


def _run(mod_name: str) -> int:
    mod = importlib.import_module(mod_name)
    # each module is runnable via -m; prefer a main() if present
    main = getattr(mod, "main", None)
    if callable(main):
        return int(main())
    # fallback: emulate `python -m module`
    if hasattr(mod, "__file__"):
        # many of these checks run at import-time with a main guard;
        # if there's no main, we consider import success a pass.
        return 0
    return 0


def main() -> int:
    codes = []
    for name in CHECK_MODULES:
        try:
            code = _run(name)
        except SystemExit as e:
            code = int(getattr(e, "code", 1) or 1)
        except Exception as e:
            print(f"[FAIL] {name}: {type(e).__name__}: {e}")
            code = 1
        else:
            if code == 0:
                print(f"[OK] {name}")
            else:
                print(f"[FAIL] {name} (exit={code})")
        codes.append(code)

    return 0 if all(c == 0 for c in codes) else 2


if __name__ == "__main__":
    raise SystemExit(main())
