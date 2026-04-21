from __future__ import annotations

import json
import re
from dataclasses import dataclass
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


@dataclass
class _JsScanState:
    depth_paren: int = 0
    depth_brace: int = 0
    depth_bracket: int = 0
    quote: str | None = None
    escape: bool = False


def _is_top_level_js(state: _JsScanState) -> bool:
    return state.depth_paren == 0 and state.depth_brace == 0 and state.depth_bracket == 0


def _consume_quoted_js_char(state: _JsScanState, ch: str, buf: list[str]) -> bool:
    if not state.quote:
        return False
    buf.append(ch)
    if state.escape:
        state.escape = False
    elif ch == "\\":
        state.escape = True
    elif ch == state.quote:
        state.quote = None
    return True


def _start_js_quote(state: _JsScanState, ch: str, buf: list[str]) -> bool:
    if ch not in {"'", '"', "`"}:
        return False
    state.quote = ch
    buf.append(ch)
    return True


def _decrement_depth(depth: int) -> int:
    return max(depth - 1, 0)


def _track_js_grouping(state: _JsScanState, ch: str, buf: list[str]) -> None:
    if ch == "(":
        state.depth_paren += 1
    elif ch == ")":
        state.depth_paren = _decrement_depth(state.depth_paren)
    elif ch == "{":
        state.depth_brace += 1
    elif ch == "}":
        state.depth_brace = _decrement_depth(state.depth_brace)
    elif ch == "[":
        state.depth_bracket += 1
    elif ch == "]":
        state.depth_bracket = _decrement_depth(state.depth_bracket)
    buf.append(ch)


def _should_stop_first_arg(state: _JsScanState, ch: str) -> bool:
    if not _is_top_level_js(state):
        return False
    return ch in {",", ")"}


def _extract_first_arg(text: str, start: int) -> tuple[str | None, int]:
    buf: list[str] = []
    state = _JsScanState()
    i = start
    while i < len(text):
        ch = text[i]
        if _consume_quoted_js_char(state, ch, buf):
            i += 1
            continue
        if _start_js_quote(state, ch, buf):
            i += 1
            continue
        if _should_stop_first_arg(state, ch):
            break
        _track_js_grouping(state, ch, buf)
        i += 1
    expr = "".join(buf).strip()
    return (expr or None), i


def _flush_js_part(parts: list[str], buf: list[str]) -> None:
    part = "".join(buf).strip()
    if part:
        parts.append(part)
    buf.clear()


def _split_top_level_plus(expr: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    state = _JsScanState()
    for ch in expr:
        if _consume_quoted_js_char(state, ch, buf):
            continue
        if _start_js_quote(state, ch, buf):
            continue
        if ch == "+" and _is_top_level_js(state):
            _flush_js_part(parts, buf)
            continue
        _track_js_grouping(state, ch, buf)
    _flush_js_part(parts, buf)
    return parts


def _unwrap_with_query_expr(expr: str) -> str:
    if not expr.startswith("withQuery("):
        return expr
    nested, _ = _extract_first_arg(expr, len("withQuery("))
    return nested or ""


def _replace_js_path_tokens(expr: str, api_base: str) -> str:
    expr = re.sub(r"encodeURIComponent\([^)]*\)", "{param}", expr)
    expr = re.sub(r"\$\{[^}]+\}", "{param}", expr)
    if api_base:
        expr = re.sub(r"\bAPI_BASE\b", repr(api_base), expr)
    return expr


def _extract_js_literal(token: str) -> str | None:
    if len(token) < 2:
        return None
    if token[0] not in {"'", '"', "`"}:
        return None
    if token[-1] != token[0]:
        return None
    return token[1:-1]


def _should_skip_js_path_token(token: str) -> bool:
    return "toString()" in token or "URLSearchParams" in token or token.startswith("String(")


def _assemble_js_path(parts: list[str]) -> str:
    assembled = ""
    for part in parts:
        token = part.strip()
        if not token:
            continue
        literal = _extract_js_literal(token)
        if literal is not None:
            assembled += literal
            continue
        if token == "{param}":
            assembled += "{param}"
            continue
        if _should_skip_js_path_token(token):
            continue
        if assembled.endswith("/") or assembled.endswith("?"):
            assembled += "{param}"
    return assembled


def _is_api_candidate(path: str) -> bool:
    return path.startswith("/admin") or path.startswith("/api")


def _apply_api_base_prefix(path: str, api_base: str) -> str:
    if api_base and path.startswith("/") and not _is_api_candidate(path):
        return _normalize_path(f"{api_base}{path}")
    return path


def _normalize_js_path_expr(expr: str | None, api_base: str = "") -> str | None:
    if not expr:
        return None
    expr = _unwrap_with_query_expr(expr.strip())
    expr = _replace_js_path_tokens(expr, api_base)
    assembled = _normalize_path(_assemble_js_path(_split_top_level_plus(expr)))
    if not assembled:
        return None
    assembled = _apply_api_base_prefix(assembled, api_base)
    if _is_api_candidate(assembled):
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
