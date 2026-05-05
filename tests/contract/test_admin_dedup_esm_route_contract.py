from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.contract.test_frontend_route_exists import _path_exists, _routes_map

ROOT = Path(__file__).resolve().parents[2]
ADMIN_DEDUP = ROOT / "static" / "admin_dedup" / "src"
API_BASE = "/admin/api/dedup"
CLIENT_METHODS = {"get": "GET", "post": "POST", "put": "PUT", "del": "DELETE"}
ROUTE_CONTRACT_RE = re.compile(r"route-contract:\s*(GET|POST|PUT|DELETE)\s+([^\s]+)", re.IGNORECASE)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _template_entrypoint() -> Path:
    html = _read(ROOT / "templates" / "pages" / "admin_dedup.html")
    match = re.search(r"static_url\(\s*['\"](admin_dedup/src/main\.js)['\"]\s*\)", html)
    assert match, "admin_dedup.html must load admin_dedup/src/main.js via static_url"
    entrypoint = ROOT / "static" / match.group(1)
    assert entrypoint.exists(), f"admin_dedup ESM entrypoint does not exist: {entrypoint}"
    return entrypoint


def _resolve_import(parent: Path, specifier: str) -> Path | None:
    if not specifier.startswith("."):
        return None
    candidate = (parent.parent / specifier).resolve()
    if candidate.suffix:
        return candidate
    return candidate.with_suffix(".js")


def _collect_esm_graph(entrypoint: Path) -> set[Path]:
    pending = [entrypoint.resolve()]
    seen: set[Path] = set()
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        assert current.exists(), f"ESM import target is missing: {current}"
        assert ADMIN_DEDUP.resolve() in current.parents or current == ADMIN_DEDUP.resolve()
        seen.add(current)
        text = _read(current)
        for match in re.finditer(r"^\s*import(?:\s+[^'\";]+?\s+from\s+|\s*)['\"]([^'\"]+)['\"]", text, re.MULTILINE):
            resolved = _resolve_import(current, match.group(1))
            if resolved is not None:
                pending.append(resolved)
    return seen


def _template_path_to_route(path_expr: str) -> str | None:
    text = path_expr.strip()
    if not text:
        return None
    if text[0] not in {"'", '"', "`"}:
        return None
    quote = text[0]
    if text[-1] != quote:
        return None
    inner = text[1:-1]
    inner = re.sub(r"\$\{encodeURIComponent\([^}]+\)\}", "{param}", inner)
    inner = re.sub(r"\$\{[^}]+\}", "{param}", inner)
    return f"{API_BASE}{inner}"


def _extract_first_arg(text: str, start: int) -> str | None:
    buf: list[str] = []
    quote: str | None = None
    escape = False
    depth_paren = 0
    depth_brace = 0
    depth_bracket = 0

    for ch in text[start:]:
        if quote:
            buf.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == quote:
                quote = None
            continue

        if ch in {"'", '"', "`"}:
            quote = ch
            buf.append(ch)
            continue

        if ch == "," and depth_paren == 0 and depth_brace == 0 and depth_bracket == 0:
            break
        if ch == ")" and depth_paren == 0 and depth_brace == 0 and depth_bracket == 0:
            break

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
        buf.append(ch)

    arg = "".join(buf).strip()
    return arg or None


def _marker_path_to_route(path: str) -> str:
    route = path.strip()
    if route.startswith(API_BASE):
        return route
    if route.startswith("/"):
        return f"{API_BASE}{route}"
    raise AssertionError(f"Invalid route-contract marker path: {path}")


def _route_contract_marker_for_call(text: str, call_start: int, method: str) -> tuple[str, str] | None:
    preceding_lines = text[:call_start].splitlines()
    adjacent_lines: list[str] = []
    for line in reversed(preceding_lines):
        if not line.strip():
            continue
        adjacent_lines.append(line)
        if len(adjacent_lines) == 2:
            break

    for match in ROUTE_CONTRACT_RE.finditer("\n".join(reversed(adjacent_lines))):
        marker_method = match.group(1).upper()
        if marker_method == method:
            return marker_method, _marker_path_to_route(match.group(2))
    return None


def _extract_api_calls(api_file: Path) -> set[tuple[str, str]]:
    text = _read(api_file)
    calls: set[tuple[str, str]] = set()
    unresolved: list[str] = []
    for match in re.finditer(r"\b(get|post|put|del)\s*\(", text):
        method_name = match.group(1)
        method = CLIENT_METHODS[method_name]
        first_arg = _extract_first_arg(text, match.end())
        route = _template_path_to_route(first_arg or "")
        if route is None:
            marker = _route_contract_marker_for_call(text, match.start(), method)
            if marker is None:
                unresolved.append(f"{method} {first_arg or '<missing>'}")
                continue
            calls.add(marker)
            continue
        calls.add((method, route))
    assert not unresolved, (
        "Dynamic admin_dedup API wrapper routes must include an adjacent "
        "`route-contract: METHOD /path` marker:\n" + "\n".join(unresolved)
    )
    return calls


def test_extract_api_calls_requires_marker_for_dynamic_routes(tmp_path: Path) -> None:
    api_file = tmp_path / "dynamic.js"
    api_file.write_text(
        """
        import { post } from './client.js';

        export function saveDynamic(url, body) {
            return post(url, null, body);
        }
        """,
        encoding="utf-8",
    )

    with pytest.raises(AssertionError, match="route-contract"):
        _extract_api_calls(api_file)


def test_extract_api_calls_reads_route_contract_marker_for_dynamic_routes(tmp_path: Path) -> None:
    api_file = tmp_path / "dynamic.js"
    api_file.write_text(
        """
        import { post } from './client.js';

        export function saveDynamic(url, body) {
            // route-contract: POST /dynamic/{item_id}/save
            return post(url, null, body);
        }
        """,
        encoding="utf-8",
    )

    assert _extract_api_calls(api_file) == {("POST", f"{API_BASE}/dynamic/{{item_id}}/save")}


@pytest.mark.contract
def test_admin_dedup_esm_entrypoint_is_in_import_graph() -> None:
    entrypoint = _template_entrypoint()
    graph = _collect_esm_graph(entrypoint)
    assert entrypoint in graph
    assert ADMIN_DEDUP / "api" / "client.js" in graph
    assert any(path.parent == ADMIN_DEDUP / "api" and path.name != "client.js" for path in graph)


@pytest.mark.contract
def test_admin_dedup_api_wrappers_reference_existing_backend_routes() -> None:
    graph = _collect_esm_graph(_template_entrypoint())
    route_map = _routes_map()
    missing: list[str] = []
    found: set[tuple[str, str]] = set()

    for api_file in sorted(path for path in graph if path.parent == ADMIN_DEDUP / "api" and path.name != "client.js"):
        for method, route in sorted(_extract_api_calls(api_file)):
            found.add((method, route))
            if not _path_exists(route_map, method, route):
                missing.append(f"{method} {route}  (referenced by {api_file.relative_to(ROOT)})")

    assert found, "No admin_dedup API wrapper calls were discovered; route contract test is ineffective."
    assert not missing, "Found admin_dedup API wrapper routes missing in backend:\n" + "\n".join(missing)
