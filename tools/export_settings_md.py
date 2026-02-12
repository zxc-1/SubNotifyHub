from __future__ import annotations

"""Export Settings reference to docs/SETTINGS.md.

This tool generates a stable, comprehensive reference directly from the
pydantic model so docs don't drift.

Usage:
  python -m tools.export_settings_md            # rewrites docs/SETTINGS.md
  python -m tools.export_settings_md --check    # fails if docs/SETTINGS.md out of date
"""

from core.logging import get_biz_logger
from core.exceptions import safe_call

biz = get_biz_logger(__name__)


import argparse
from pathlib import Path
from typing import Any

from settings.all import Settings


ROOT = Path(__file__).resolve().parents[1]
DOC_PATH = ROOT / "docs/SETTINGS.md"

START = "<!-- AUTO-GENERATED:SETTINGS -->"
END = "<!-- /AUTO-GENERATED:SETTINGS -->"


@safe_call(catch=(TypeError, ValueError), default="[...]", log_level="debug")
def _fmt_list(v: Any) -> str:
    """安全格式化列表。"""
    return "[" + ", ".join(str(x) for x in v) + "]"


def _fmt_default(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple, set)):
        return _fmt_list(v)
    s = str(v)
    if len(s) > 120:
        s = s[:117] + "..."
    return s.replace("\n", " ")


def render_markdown() -> str:
    lines: list[str] = []
    lines.append(START)
    lines.append("\n## Complete Settings Reference (auto-generated)\n")
    lines.append(
        "| Key | Type | Default | Description |\n|---|---|---|---|"
    )

    fields = getattr(Settings, "model_fields", {})
    for key in sorted(fields.keys()):
        f = fields[key]
        # pydantic v2 FieldInfo
        ann = getattr(f, "annotation", None)
        typ = getattr(ann, "__name__", None) or str(ann)
        default = getattr(f, "default", None)
        if default is None and getattr(f, "default_factory", None) is not None:
            default_s = "<factory>"
        else:
            default_s = _fmt_default(default)
        desc = getattr(f, "description", None) or ""
        desc = str(desc).replace("\n", " ").strip()
        lines.append(f"| `{key}` | `{typ}` | `{default_s}` | {desc} |")

    lines.append("\n" + END)
    return "\n".join(lines) + "\n"


def apply_to_doc(existing: str, generated: str) -> str:
    if START in existing and END in existing:
        pre, rest = existing.split(START, 1)
        _, post = rest.split(END, 1)
        return pre.rstrip() + "\n\n" + generated + post.lstrip()
    # If markers not found, append at end.
    out = existing.rstrip() + "\n\n" + generated
    return out + ("\n" if not out.endswith("\n") else "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="Fail if docs/SETTINGS.md is not up to date")
    args = ap.parse_args()

    existing = DOC_PATH.read_text(encoding="utf-8") if DOC_PATH.exists() else ""
    generated = render_markdown()
    updated = apply_to_doc(existing, generated)

    if args.check:
        if updated != existing:
            print("docs/SETTINGS.md is out of date. Run: python -m tools.export_settings_md")
            return 2
        print("docs/SETTINGS.md: OK")
        return 0

    DOC_PATH.write_text(updated, encoding="utf-8")
    print(f"Wrote {DOC_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
