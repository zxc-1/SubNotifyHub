from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app import app

ROOT = Path(__file__).resolve().parents[2]


def _manifest() -> dict[str, str]:
    p = ROOT / "static" / "asset-manifest.json"
    if not p.exists():
        raise AssertionError("asset-manifest.json missing. Run scripts/build_asset_manifest.py before CI/package to enable filename hashing (方案 A).")
    return json.loads(p.read_text(encoding="utf-8"))


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="ignore")


def _normalize_path(p: str) -> str:
    # drop query/fragment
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


def _extract_iframe_pages_from_dashboard(html: str) -> list[str]:
    # dashboard.html uses data-src for iframe pages
    srcs = re.findall(r"data-src=\"([^\"]+)\"", html)
    out: list[str] = []
    for s in srcs:
        s = _normalize_path(s)
        if s.startswith("/"):
            out.append(s)
    return out


def _js_paths_for_active_pages() -> list[Path]:
    # Keep this list aligned with templates/dashboard.html lazy-loaded pages.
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

    # de-dupe while preserving order
    seen: set[Path] = set()
    uniq: list[Path] = []
    for p in js_files:
        if p in seen:
            continue
        seen.add(p)
        uniq.append(p)
    return uniq


def _routes_map() -> dict[str, set[str]]:
    mp: dict[str, set[str]] = {}
    for r in getattr(app, "routes", []):
        path = getattr(r, "path", None)
        methods = getattr(r, "methods", None)
        if not path or not methods:
            continue
        mp.setdefault(str(path), set()).update({m.upper() for m in methods if m})
    return mp


def _path_exists(route_map: dict[str, set[str]], method: str, path: str) -> bool:
    method = method.upper()
    p = _normalize_path(path)
    candidates = [p]
    if p.endswith("/"):
        candidates.append(p[:-1])
    else:
        candidates.append(p + "/")
    for candidate in candidates:
        for route_path, methods in route_map.items():
            if method not in methods:
                continue
            if _route_path_matches(route_path, candidate):
                return True
    return False


def _route_path_matches(route_path: str, candidate: str) -> bool:
    route = _normalize_path(route_path).rstrip("/")
    current = _normalize_path(candidate).rstrip("/")
    if route == current:
        return True
    route_parts = [part for part in route.split("/") if part]
    current_parts = [part for part in current.split("/") if part]
    if len(route_parts) != len(current_parts):
        return False
    for route_part, current_part in zip(route_parts, current_parts, strict=True):
        if route_part == current_part:
            continue
        if re.fullmatch(r"\{[^/]+\}", route_part):
            continue
        if current_part == "{param}":
            continue
        return False
    return True


def _extract_first_arg(text: str, start: int) -> tuple[str | None, int]:
    buf: list[str] = []
    depth_paren = 0
    depth_brace = 0
    depth_bracket = 0
    quote: str | None = None
    escape = False
    i = start
    while i < len(text):
        ch = text[i]
        if quote:
            buf.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == quote:
                quote = None
            i += 1
            continue

        if ch in {"'", '"', "`"}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "(":
            depth_paren += 1
            buf.append(ch)
            i += 1
            continue
        if ch == ")":
            if depth_paren == 0 and depth_brace == 0 and depth_bracket == 0:
                break
            depth_paren = max(depth_paren - 1, 0)
            buf.append(ch)
            i += 1
            continue
        if ch == "{":
            depth_brace += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "}":
            depth_brace = max(depth_brace - 1, 0)
            buf.append(ch)
            i += 1
            continue
        if ch == "[":
            depth_bracket += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "]":
            depth_bracket = max(depth_bracket - 1, 0)
            buf.append(ch)
            i += 1
            continue
        if ch == "," and depth_paren == 0 and depth_brace == 0 and depth_bracket == 0:
            break
        buf.append(ch)
        i += 1
    expr = "".join(buf).strip()
    return (expr or None), i


def _split_top_level_plus(expr: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth_paren = 0
    depth_brace = 0
    depth_bracket = 0
    quote: str | None = None
    escape = False
    i = 0
    while i < len(expr):
        ch = expr[i]
        if quote:
            buf.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch in {"'", '"', "`"}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "(":
            depth_paren += 1
        elif ch == ")":
            depth_paren = max(depth_paren - 1, 0)
        elif ch == "{":
            depth_brace += 1
        elif ch == "}":
            depth_brace = max(depth_brace - 1, 0)
        elif ch == "[":
            depth_bracket += 1
        elif ch == "]":
            depth_bracket = max(depth_bracket - 1, 0)
        elif ch == "+" and depth_paren == 0 and depth_brace == 0 and depth_bracket == 0:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    part = "".join(buf).strip()
    if part:
        parts.append(part)
    return parts


def _normalize_js_path_expr(expr: str | None, api_base: str = "") -> str | None:
    if not expr:
        return None
    expr = expr.strip()
    if expr.startswith("withQuery("):
        nested, _ = _extract_first_arg(expr, len("withQuery("))
        expr = nested or ""
    expr = re.sub(r"encodeURIComponent\([^)]*\)", "{param}", expr)
    expr = re.sub(r"\$\{[^}]+\}", "{param}", expr)
    if api_base:
        expr = re.sub(r"\bAPI_BASE\b", repr(api_base), expr)
    parts = _split_top_level_plus(expr)
    assembled = ""
    for part in parts:
        token = part.strip()
        if not token:
            continue
        if len(token) >= 2 and token[0] in {"'", '"', "`"} and token[-1] == token[0]:
            assembled += token[1:-1]
            continue
        if token == "{param}":
            assembled += "{param}"
            continue
        if "toString()" in token or "URLSearchParams" in token:
            continue
        if token.startswith("String("):
            continue
        if assembled.endswith("/") or assembled.endswith("?"):
            assembled += "{param}"
    assembled = _normalize_path(assembled)
    if not assembled:
        return None
    if api_base and assembled.startswith("/") and not assembled.startswith("/admin") and not assembled.startswith("/api"):
        assembled = _normalize_path(f"{api_base}{assembled}")
    if assembled.startswith("/admin") or assembled.startswith("/api"):
        return assembled
    return None


def _collect_marker_calls(js_text: str, marker: str, default_method: str, api_base: str = "") -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    start = 0
    while True:
        idx = js_text.find(marker, start)
        if idx < 0:
            break
        expr, end = _extract_first_arg(js_text, idx + len(marker))
        path = _normalize_js_path_expr(expr, api_base)
        if path:
            out.add((default_method, path))
        start = end + 1 if end > idx else idx + len(marker)
    return out


def _extract_endpoints(js_text: str, js_path: Path) -> set[tuple[str, str]]:
    endpoints: set[tuple[str, str]] = set()
    api_base_match = re.search(r"\bAPI_BASE\s*=\s*['\"]([^'\"]+)['\"]", js_text)
    api_base = api_base_match.group(1) if api_base_match else ""

    for marker, method in [
        ("snhGetJson(", "GET"),
        ("snhPostJson(", "POST"),
        ("http.get(", "GET"),
        ("http.getEnvelope(", "GET"),
        ("http.post(", "POST"),
        ("http.put(", "PUT"),
        ("http.patch(", "PATCH"),
        ("http.delete(", "DELETE"),
        ("window.adminApi.http.get(", "GET"),
        ("window.adminApi.http.getEnvelope(", "GET"),
        ("window.adminApi.http.post(", "POST"),
        ("window.adminApi.http.put(", "PUT"),
        ("window.adminApi.http.patch(", "PATCH"),
        ("window.adminApi.http.delete(", "DELETE"),
        ("this._get(", "GET"),
        ("this._post(", "POST"),
        ("this._put(", "PUT"),
        ("this._patch(", "PATCH"),
        ("this._delete(", "DELETE"),
        ("window.open(", "GET"),
        ("new URL(", "GET"),
        ("EventSource(", "GET"),
    ]:
        endpoints.update(_collect_marker_calls(js_text, marker, method, api_base))

    start = 0
    while True:
        idx = js_text.find("dedupRequest(", start)
        if idx < 0:
            break
        expr, end = _extract_first_arg(js_text, idx + len("dedupRequest("))
        path = _normalize_js_path_expr(expr, api_base)
        if path:
            method = "GET"
            tail = js_text[end : end + 260]
            method_match = re.search(r"method\s*:\s*['\"]([A-Za-z]+)['\"]", tail)
            if method_match:
                method = method_match.group(1).upper()
            endpoints.add((method, path))
        start = end + 1 if end > idx else idx + len("dedupRequest(")

    for m in re.finditer(r"\bsnhFetchEnvelope\s*\(", js_text):
        expr, end = _extract_first_arg(js_text, m.end())
        path = _normalize_js_path_expr(expr, api_base)
        if path:
            tail = js_text[end : end + 260]
            method_match = re.search(r"method\s*:\s*['\"]([A-Za-z]+)['\"]", tail)
            method = method_match.group(1).upper() if method_match else "GET"
            endpoints.add((method, path))

    return endpoints


@pytest.mark.contract
def test_frontend_calls_only_existing_routes() -> None:
    route_map = _routes_map()
    js_files = _js_paths_for_active_pages()

    # Ensure we are checking the expected active JS set.
    assert js_files, "No active JS files discovered from templates; route contract test is ineffective."

    missing: list[str] = []

    # Also validate dashboard iframe pages exist (GET)
    dash = ROOT / "templates" / "dashboard.html"
    if dash.exists():
        for page in _extract_iframe_pages_from_dashboard(_read_text(dash)):
            if page.startswith("/admin/") and not _path_exists(route_map, "GET", page):
                missing.append(f"GET {page}  (iframe data-src in dashboard.html)")

    for js in js_files:
        text = _read_text(js)
        for method, path in sorted(_extract_endpoints(text, js)):
            if not _path_exists(route_map, method, path):
                missing.append(f"{method} {path}  (referenced by {js.relative_to(ROOT)})")

    assert not missing, "Found frontend-referenced routes missing in backend:\n" + "\n".join(missing)
