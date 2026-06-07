"""Layer guardrails (pragmatic).

This repo historically used :mod:`core` for both utilities and bootstrapping.
To avoid large refactors while still preventing the worst long-term coupling, we
enforce two invariants:

1) *Utility* modules in ``core`` must NOT import ``integrations``.
   - We allow imports in wiring/bootstrapping paths: ``core/bootstrap*.py`` and ``core/services/**``.
2) ``integrations`` must NOT import interface layers (``tg_bot``, ``api``, ``admin``) or ``notifier``.
3) ``notifier`` must NOT import ``integrations`` (depend on ``ports`` instead).
4) ``domain`` must NOT import infrastructure layers (core/integrations/notifier/tg_bot/api/admin/settings).

Run:
    python -m tools.check_layering
    python -m tools.check_layering --baseline tools/baselines/check_layering.txt
"""

from __future__ import annotations

import argparse
import pathlib
import re
from dataclasses import dataclass
from typing import Iterable

from core.exceptions import safe_call
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


ROOT = pathlib.Path(__file__).resolve().parents[1]
IMPORT_RE = re.compile(r"^\s*(from\s+([a-zA-Z0-9_\.]+)\s+import|import\s+([a-zA-Z0-9_\.]+))\b")


@dataclass(frozen=True)
class Violation:
    path: pathlib.Path
    lineno: int
    rule: str
    line: str


def _format_violation(v: Violation) -> str:
    rel = v.path.relative_to(ROOT).as_posix()
    return f"{rel}:{v.lineno}: {v.rule}: {v.line.strip()}"


def _load_baseline(path: pathlib.Path) -> set[str]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"baseline_not_readable: {path}: {exc}") from exc
    entries: set[str] = set()
    for line in raw.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        entries.add(text)
    return entries


def _iter_py_files(folder: pathlib.Path) -> Iterable[pathlib.Path]:
    for p in folder.rglob("*.py"):
        if any(part in {".venv", "venv", "__pycache__"} for part in p.parts):
            continue
        yield p


def _is_core_bootstrap(rel: str) -> bool:
    """Bootstrapping files can wire layers together (allowed exceptions)."""
    name = rel.split("/", 1)[-1]
    return rel.startswith("core/") and name.startswith("bootstrap")


def _is_core_services(rel: str) -> bool:
    """Managed services should remain infrastructure-only.

    They may import :mod:`integrations` (infrastructure) but must not import
    feature/interface layers like :mod:`tg_bot`.
    """
    return rel.startswith("core/services/")


@safe_call(catch=(OSError, IOError, UnicodeDecodeError), default=[], log_level="debug")
def _read_file_lines(path: pathlib.Path) -> list[str]:
    """安全读取文件行。"""
    return path.read_text(encoding="utf-8").splitlines()


def _core_import_rule(rel: str, root_mod: str) -> str | None:
    if _is_core_bootstrap(rel):
        return None
    if _is_core_services(rel):
        return "core_services_must_not_import_feature_layers" if root_mod in {"notifier", "tg_bot", "api", "admin"} else None
    if root_mod == "integrations":
        return "core_util_must_not_import_integrations"
    if root_mod in {"notifier", "tg_bot", "api", "admin"}:
        return "core_util_must_not_import_feature_layers"
    return None


def _layer_import_rule(top: str, rel: str, root_mod: str) -> str | None:
    if top == "core":
        return _core_import_rule(rel, root_mod)
    if top == "integrations" and root_mod in {"tg_bot", "api", "admin", "notifier", "application", "bootstrap", "settings"}:
        return "integrations_must_not_import_interface"
    if top == "notifier" and root_mod in {"integrations", "api", "admin", "bootstrap"}:
        return "notifier_must_not_import_integrations"
    if top == "domain" and root_mod in {"core", "integrations", "notifier", "tg_bot", "api", "admin", "settings", "application", "ports", "bootstrap"}:
        return "domain_must_be_pure"
    if top == "ports" and root_mod in {"integrations", "notifier", "tg_bot", "api", "admin", "settings", "bootstrap", "application"}:
        return "ports_must_not_import_impl"
    if top == "application" and root_mod in {"tg_bot", "api", "admin", "notifier", "integrations", "bootstrap", "settings"}:
        return "application_must_not_import_interface_or_notifier"
    return None


def _import_root_from_line(line: str) -> str | None:
    match = IMPORT_RE.match(line)
    if not match:
        return None
    module = match.group(2) or match.group(3) or ""
    return module.split(".")[0] if module else None


def _check_file(path: pathlib.Path) -> list[Violation]:
    rel = path.relative_to(ROOT).as_posix()
    top = rel.split("/", 1)[0] if "/" in rel else rel
    violations: list[Violation] = []
    for lineno, line in enumerate(_read_file_lines(path), 1):
        root_mod = _import_root_from_line(line)
        if not root_mod:
            continue
        rule = _layer_import_rule(top, rel, root_mod)
        if rule:
            violations.append(Violation(path=path, lineno=lineno, rule=rule, line=line))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check repo layering guardrails.")
    parser.add_argument(
        "--baseline",
        default="",
        help="Optional baseline file. Existing violations in this file are ignored; only new violations fail.",
    )
    args = parser.parse_args(argv)

    folders = [
        ROOT / "core",
        ROOT / "integrations",
        ROOT / "notifier",
        ROOT / "domain",
        ROOT / "ports",
        ROOT / "application",
    ]
    all_v: list[Violation] = []
    for f in folders:
        if f.exists():
            for p in _iter_py_files(f):
                all_v.extend(_check_file(p))

    baseline: set[str] = set()
    baseline_path: pathlib.Path | None = None
    if str(args.baseline or "").strip():
        raw_baseline = pathlib.Path(str(args.baseline).strip())
        baseline_path = raw_baseline if raw_baseline.is_absolute() else ROOT / raw_baseline
        try:
            baseline = _load_baseline(baseline_path)
        except ValueError as exc:
            print(f"check_layering: ERROR\n\n{exc}")
            return 2

    if not all_v:
        print("check_layering: OK")
        return 0

    if baseline_path is not None:
        new_v = [v for v in all_v if _format_violation(v) not in baseline]
        ignored = len(all_v) - len(new_v)
        if not new_v:
            print("check_layering: OK (baseline matched)")
            print(f"Ignored existing violations: {ignored}")
            print(f"Baseline entries: {len(baseline)}")
            return 0

        print("check_layering: FAIL (new violations)\n")
        for v in new_v:
            print(_format_violation(v))
        print(f"\nNew violations: {len(new_v)}")
        print(f"Ignored existing violations: {ignored}")
        print(f"Total current violations: {len(all_v)}")
        print(f"Baseline entries: {len(baseline)}")
        return 2

    print("check_layering: FAIL\n")
    for v in all_v:
        print(_format_violation(v))
    print(f"\nTotal violations: {len(all_v)}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
