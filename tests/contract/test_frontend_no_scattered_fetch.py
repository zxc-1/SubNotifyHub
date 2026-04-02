from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _manifest() -> dict[str, str]:
    p = ROOT / "static" / "asset-manifest.json"
    if not p.exists():
        raise AssertionError("asset-manifest.json missing. Run scripts/build_asset_manifest.py before CI/package to enable filename hashing (方案 A).")
    return json.loads(p.read_text(encoding="utf-8"))


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="ignore")


def _normalize_path(p: str) -> str:
    p = (p or "").strip()
    p = p.split("?", 1)[0].split("#", 1)[0]
    return p


def _extract_script_srcs(html: str) -> list[str]:
    out: list[str] = []

    # 1) Literal src="/static/js/..."
    srcs = re.findall(r"<script[^>]+src=\"([^\"]+)\"", html, flags=re.IGNORECASE)
    for s in srcs:
        s = _normalize_path(s)
        if s.startswith("/static/js/"):
            out.append(s)

    # 2) Jinja helper: src="{{ static_url('js/foo.js') }}"
    for m in re.finditer(r"static_url\(\s*['\"](js/[^'\"]+)['\"]\s*\)", html):
        out.append(m.group(1))

    return out


def _js_paths_for_active_pages() -> list[Path]:
    template_paths = [
        ROOT / "templates" / "dashboard.html",
        ROOT / "templates" / "pages" / "admin_hotlist.html",
        ROOT / "templates" / "pages" / "admin_config.html",
        ROOT / "templates" / "pages" / "admin_dedup.html",
        ROOT / "templates" / "pages" / "admin_crawler.html",
    ]

    mf = _manifest()
    js_files: list[Path] = []
    for tp in template_paths:
        if not tp.exists():
            continue
        html = _read_text(tp)
        for src in _extract_script_srcs(html):
            if src.startswith("/static/js/"):
                rel = src.lstrip("/")
                p = ROOT / rel
            else:
                # src is like "js/foo.js" from static_url('js/foo.js')
                hashed = mf.get(src, src)
                p = ROOT / "static" / hashed
            if p.exists():
                js_files.append(p)

    seen: set[Path] = set()
    uniq: list[Path] = []
    for p in js_files:
        if p in seen:
            continue
        seen.add(p)
        uniq.append(p)
    return uniq


@pytest.mark.contract
def test_no_scattered_fetch_in_active_pages() -> None:
    # Hard rule: active pages should not directly use fetch(), except for the
    # centralized transport layer (common.js) and a few self-contained pages.
    # common.js may be filename-hashed (e.g., common.<hash>.js)
    def _allow_fetch(name: str) -> bool:
        return (
            name == "common.js"
            or (name.startswith("common.") and name.endswith(".js"))
            or name == "admin-api.js"
            or (name.startswith("admin-api.") and name.endswith(".js"))
        )

    js_files = _js_paths_for_active_pages()
    assert js_files, "No active JS files discovered from templates; fetch-gate test is ineffective."

    offenders: list[str] = []
    for js in js_files:
        text = _read_text(js)
        if "fetch(" in text and not _allow_fetch(js.name):
            offenders.append(str(js.relative_to(ROOT)))

        # Ban silent JSON swallowing patterns on active pages.
        if re.search(r"\.json\s*\(\s*\)\s*\.catch\s*\(", text):
            offenders.append(str(js.relative_to(ROOT)) + "  (uses res.json().catch(...))")

    assert not offenders, "Direct fetch() or silent JSON swallowing is forbidden in active pages. Use adminApi/http wrappers instead.\n" + "\n".join(offenders)
