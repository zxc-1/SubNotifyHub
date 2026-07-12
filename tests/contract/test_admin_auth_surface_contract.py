from __future__ import annotations

import ast
from pathlib import Path

PUBLIC_ADMIN_ROUTES = {
    ("admin/routes_auth.py", "admin_login"),
    ("admin/routes_pages.py", "favicon_redirect"),
    ("admin/routes_pages.py", "admin_login_page"),
    ("admin/routes_pages.py", "admin_logout_page"),
}

ADMIN_MOUNTED_ROUTE_FILES = [
    *sorted(Path("admin").glob("routes*.py")),
    *sorted(path for path in Path("services/dedup/api").glob("*.py") if path.name not in {"__init__.py", "base.py"}),
]


def _is_route_decorator(decorator: ast.expr) -> bool:
    if not isinstance(decorator, ast.Call):
        return False
    func = decorator.func
    return (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "router"
        and func.attr in {"get", "post", "put", "patch", "delete"}
    )


def _has_router_level_admin_dependency(source: str) -> bool:
    return "dependencies=[Depends(get_admin_user)]" in source or "dependencies = [Depends(get_admin_user)]" in source


def test_admin_routes_require_auth_unless_explicitly_public() -> None:
    missing: list[str] = []

    for path in ADMIN_MOUNTED_ROUTE_FILES:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        router_level_auth = _has_router_level_admin_dependency(source)

        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not any(_is_route_decorator(decorator) for decorator in node.decorator_list):
                continue

            rel = path.as_posix()
            if (rel, node.name) in PUBLIC_ADMIN_ROUTES:
                continue

            segment = ast.get_source_segment(source, node) or ""
            signature = segment.split("):", 1)[0]
            has_auth = router_level_auth or "Depends(get_admin_user)" in signature or "get_admin_user(request)" in segment
            if not has_auth:
                missing.append(f"{rel}:{node.lineno}:{node.name}")

    assert missing == []


def test_admin_auth_surface_includes_admin_mounted_dedup_api_modules() -> None:
    scanned = {path.as_posix() for path in ADMIN_MOUNTED_ROUTE_FILES}

    assert "admin/routes_dedup_api.py" in scanned
    assert "services/dedup/api/clean.py" in scanned


def test_netdisk_rapid_capabilities_route_inherits_router_admin_dependency() -> None:
    source = Path("admin/routes_netdisk_rapid.py").read_text(encoding="utf-8")

    assert '@router.get("/capabilities")' in source
    assert _has_router_level_admin_dependency(source)
