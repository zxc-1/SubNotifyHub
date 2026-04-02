#!/usr/bin/env python3
"""
Codemod: eliminate `.detail(..., exc_info=True)` call-sites.

Rationale:
- Spec (human-readable-logs) requires BIZ_DETAIL to strictly gate detail logs.
- Exceptions that should be visible in normal runs MUST use warn/fail at the call site,
  with clear Chinese explanation + suggestion.
- `.detail(..., exc_info=True)` is a smell: it was used to "leak" exceptions even when
  BIZ_DETAIL is off. We replace it with `warn_once` (default) or `fail` (for obvious
  fatal paths), and standardize to `exc=` (not exc_info).

Behavior:
- Rewrites single-line patterns: `<obj>.detail("...", ..., exc_info=True, ...)`
  (Note: in this repo, all occurrences are single-line.)
- Ensures the surrounding `except ...:` binds an exception variable when we emit `exc=<var>`.
- Appends a generic "建议：" suffix when the message is a plain string literal and
  doesn't already contain "建议".

Usage:
  python tools/codemod_detail_excinfo.py --check
  python tools/codemod_detail_excinfo.py --apply
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Optional, Tuple

RE_DETAIL_EXCINFO = re.compile(r"\.detail\((?P<args>.*)\bexc_info\s*=\s*True(?P<tail>.*)\)\s*$")
RE_EXCEPT = re.compile(r"^(?P<indent>\s*)except\b(?P<body>.*):\s*$")
RE_EXCEPT_AS = re.compile(r"\bas\s+(?P<var>[A-Za-z_]\w*)\s*:")

RE_STR_LIT = re.compile(r'(?P<prefix>[rubfRUBF]{0,2})("([^"\\]|\\.)*"|\'([^\'\\]|\\.)*\')')

SUG_WARN = "。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。"
SUG_FAIL = "。建议：请查看 traceback 定位原因并修复后重试；如是升级引入请考虑回滚。"


def classify_level(msg: str) -> str:
    # Obvious fatal / will return error -> fail, else warn_once.
    m = msg
    if any(k in m for k in ("将返回错误", "将返回失败", "将返回", "will return error", "raise", "critical", "启动失败", "无法启动")):
        return "fail"
    # If explicitly "将返回错误" or "将返回错误" is present -> fail
    return "warn_once"


def patch_message_literal(call_line: str, level: str) -> str:
    """Append suggestion suffix for the first string literal in the call, if safe."""
    m = RE_STR_LIT.search(call_line)
    if not m:
        return call_line
    lit = m.group(0)
    # Avoid f-strings (could contain braces) - too risky to auto-edit.
    if "f" in (m.group("prefix") or "").lower():
        return call_line
    # Extract the inner literal content roughly
    if "建议" in lit:
        return call_line
    suffix = SUG_FAIL if level == "fail" else SUG_WARN
    # Insert suffix before closing quote of the literal
    if lit.endswith('"'):
        lit2 = lit[:-1] + suffix + '"'
    elif lit.endswith("'"):
        lit2 = lit[:-1] + suffix + "'"
    else:
        return call_line
    return call_line[: m.start()] + lit2 + call_line[m.end() :]


def rewrite_file(path: Path, *, apply: bool) -> Tuple[int, int]:
    lines = path.read_text(encoding="utf-8").splitlines(True)
    changed = False
    n_found = 0
    n_changed = 0

    # Track active except blocks by indentation.
    stack: list[Tuple[int, Optional[str], int]] = []  # (indent_len, var, except_line_idx)

    def current_exc_var(cur_indent: int) -> Optional[str]:
        # Pop stack when indent <= except indent
        nonlocal stack
        while stack and cur_indent <= stack[-1][0]:
            stack.pop()
        return stack[-1][1] if stack else None

    for i, line in enumerate(lines):
        # Update except stack
        m_ex = RE_EXCEPT.match(line)
        if m_ex:
            indent_len = len(m_ex.group("indent"))
            var_m = RE_EXCEPT_AS.search(line)
            var = var_m.group("var") if var_m else None
            stack.append((indent_len, var, i))
            continue

        # Rewrite detail+exc_info call lines
        m = RE_DETAIL_EXCINFO.search(line)
        if not m:
            continue

        n_found += 1

        indent_len = len(line) - len(line.lstrip(" \t"))
        var = current_exc_var(indent_len)
        if var is None:
            # If no except var, we will introduce `as e` on the nearest except line (top of stack).
            if not stack:
                # Not in except block; skip (report only).
                continue
            ex_indent, _ex_var, ex_i = stack[-1]
            var = "e"
            # Patch except line only if it doesn't already have "as ..."
            if RE_EXCEPT_AS.search(lines[ex_i]) is None:
                # Insert " as e" before colon
                lines[ex_i] = re.sub(r":\s*$", " as e:\n", lines[ex_i])
            stack[-1] = (ex_indent, var, ex_i)

        # Decide replacement level
        level = classify_level(line)

        # Replace `.detail(` with `.warn_once(` or `.fail(`
        line2 = line.replace(".detail(", f".{level}(")

        # Replace exc_info=True with exc=<var>
        line2 = re.sub(r"\bexc_info\s*=\s*True\b", f"exc={var}", line2)

        # Ensure message has suggestion if safe
        line2 = patch_message_literal(line2, level)

        if line2 != line:
            lines[i] = line2
            changed = True
            n_changed += 1

    if changed and apply:
        path.write_text("".join(lines), encoding="utf-8")
    return n_found, n_changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="rewrite files in place")
    ap.add_argument("--check", action="store_true", help="check only; nonzero exit if violations exist")
    ap.add_argument("--root", default=".", help="project root (default: .)")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    py_files = [p for p in root.rglob("*.py") if "venv" not in p.parts and ".venv" not in p.parts and "site-packages" not in p.parts]

    total_found = 0
    total_changed = 0
    offenders: list[str] = []

    for p in py_files:
        # Do not rewrite internal logger implementations here
        if "core" in p.parts and "logging" in p.parts:
            continue
        found, changed = rewrite_file(p, apply=args.apply)
        if found:
            total_found += found
            total_changed += changed
            if args.check and changed == 0:
                # found but couldn't change (likely not in except); mark
                offenders.append(str(p))
            elif args.check and found > 0:
                # In check mode, any found is a violation (we expect codemod already applied)
                offenders.append(str(p))

    if args.check:
        if total_found > 0:
            print(f"[human-readable-logs] Found {total_found} occurrences of `.detail(..., exc_info=True)` outside core/logging.")
            for o in offenders[:50]:
                print("  -", o)
            if len(offenders) > 50:
                print(f"  ... and {len(offenders) - 50} more")
            print("Run: python tools/codemod_detail_excinfo.py --apply")
            return 2
        return 0

    # apply mode prints summary
    print(f"Rewritten detail+exc_info occurrences: found={total_found} changed={total_changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
