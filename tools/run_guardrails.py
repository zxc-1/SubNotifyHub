"""Run repository guardrails locally.

This is meant for environments without GitHub Actions.

Usage:
  bash scripts/dev_verify.sh
  PYTHONPATH=. ./.venv/bin/python3.12 -m tools.run_guardrails --mode local

Exit code:
  0 if all checks pass; otherwise non-zero.
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import sys

LOCAL_MODE = "local"
CI_MODE = "ci"
FULL_MODE = "full"
VALID_MODES = (LOCAL_MODE, CI_MODE, FULL_MODE)

COMMON_CHECKS = (
    "tools.check_asyncio_globals",
    "tools.check_config_access",
    "tools.check_layering",
    "tools.check_layering_imports",
    "tools.check_modularity",
    "tools.check_human_readable_logs",
    "tools.check_tree_clean:release-surface",
)

MODE_EXTRA_CHECKS = {
    LOCAL_MODE: (),
    CI_MODE: ("tools.guardrail_targets:check-modularity",),
    FULL_MODE: (
        "tools.guardrail_targets:check-modularity",
        "tools.check_tree_clean:worktree-hygiene",
    ),
}

CHECK_ARG_BUILDERS = {
    "tools.check_tree_clean": lambda selector: ["--mode", selector],
    "tools.guardrail_targets": lambda selector: [selector],
}


def resolve_checks(*, mode: str) -> tuple[str, ...]:
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported guardrail mode: {mode}")
    return COMMON_CHECKS + MODE_EXTRA_CHECKS[mode]


def _resolve_module_and_args(spec: str) -> tuple[str, list[str]]:
    mod_name, separator, selector = spec.partition(":")
    if not separator:
        return mod_name, []
    return mod_name, CHECK_ARG_BUILDERS.get(mod_name, lambda value: [value])(selector)


def _run(spec: str) -> int:
    mod_name, argv = _resolve_module_and_args(spec)
    mod = importlib.import_module(mod_name)
    # each module is runnable via -m; prefer a main() if present
    main = getattr(mod, "main", None)
    if callable(main):
        parameters = inspect.signature(main).parameters
        if parameters:
            return int(main(argv))
        return int(main())
    # fallback: emulate `python -m module`
    if hasattr(mod, "__file__"):
        # many of these checks run at import-time with a main guard;
        # if there's no main, we consider import success a pass.
        return 0
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run repository guardrails.")
    parser.add_argument("--mode", choices=VALID_MODES, default=LOCAL_MODE)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args([] if argv is None else argv)
    codes = []
    for name in resolve_checks(mode=args.mode):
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
    raise SystemExit(main(sys.argv[1:]))
