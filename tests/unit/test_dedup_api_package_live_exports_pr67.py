from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
API_INIT = ROOT / "services/dedup/api/__init__.py"


class _FakeAPIRouter:
    def __init__(self, *, prefix: str = "", tags: list[str] | None = None) -> None:
        self.prefix = prefix
        self.tags = tags or []
        self.included: list[object] = []
        # Batch 8 (M1) 之后, ``_build_router`` 会迭代 ``combined_router.routes``
        # 给每条路由换成 ``DedupAPIRoute``。这里 fake router 不持有任何 APIRoute,
        # 留空列表即可让循环体 no-op, 不破坏对 ``include_router`` 顺序的断言。
        self.routes: list[object] = []

    def include_router(self, router: object) -> None:
        self.included.append(router)


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_dedup_api_package_follows_live_exports(monkeypatch) -> None:
    services_pkg = ModuleType("services")
    services_pkg.__path__ = []  # type: ignore[attr-defined]
    dedup_pkg = ModuleType("services.dedup")
    dedup_pkg.__path__ = []  # type: ignore[attr-defined]
    api_pkg = ModuleType("services.dedup.api")
    api_pkg.__path__ = []  # type: ignore[attr-defined]

    fastapi = ModuleType("fastapi")
    fastapi.APIRouter = _FakeAPIRouter

    # ``__init__.py`` 顶层导入 ``fastapi.routing.APIRoute`` 和 ``starlette.routing.request_response``
    # 用于 Batch 8 的 DedupAPIRoute 重挂。test 用最小 stub 满足导入即可,
    # 真正的子类替换走 ``_FakeAPIRouter.routes`` 空列表 no-op。
    fastapi_routing = ModuleType("fastapi.routing")
    fastapi_routing.APIRoute = type("APIRoute", (), {})
    fastapi.routing = fastapi_routing  # type: ignore[attr-defined]

    starlette_pkg = ModuleType("starlette")
    starlette_pkg.__path__ = []  # type: ignore[attr-defined]
    starlette_routing = ModuleType("starlette.routing")
    starlette_routing.request_response = lambda handler: handler

    base = ModuleType("services.dedup.api.base")
    base._error_response = object()
    base._success_response = object()
    base.get_admin_user = object()
    base.log_fetch = object()
    base.logger = object()

    # ``_build_router`` 在合并子路由后从 ``services.dedup.api._exceptions``
    # 拉 ``DedupAPIRoute`` 做 isinstance 检查; fake router.routes 为空, 检查
    # 走不到, 但 import 必须能成功。
    exceptions_module = ModuleType("services.dedup.api._exceptions")
    exceptions_module.DedupAPIRoute = type("DedupAPIRoute", (), {})

    route_modules: dict[str, ModuleType] = {}
    route_names = [
        "scan",
        "groups",
        "clean",
        "monitor",
        "config",
        "whitelist",
        "operations",
        "templates",
        "history",
        "batch",
        "files",
        "export",
        "sources",
    ]
    removed_route_names = ["pending", "schedule", "notify"]
    for route_name in [*route_names, *removed_route_names]:
        route_module = ModuleType(f"services.dedup.api.{route_name}")
        route_module.router = object()
        route_modules[route_name] = route_module

    extra = {
        "fastapi": fastapi,
        "fastapi.routing": fastapi_routing,
        "starlette": starlette_pkg,
        "starlette.routing": starlette_routing,
        "services": services_pkg,
        "services.dedup": dedup_pkg,
        "services.dedup.api": api_pkg,
        "services.dedup.api.base": base,
        "services.dedup.api._exceptions": exceptions_module,
    }
    for route_name, route_module in route_modules.items():
        extra[f"services.dedup.api.{route_name}"] = route_module

    api_init = _load_module("services.dedup.api", API_INIT, "services.dedup.api", monkeypatch, extra)

    new_logger = object()
    new_log_fetch = object()
    base.logger = new_logger
    base.log_fetch = new_log_fetch

    assert api_init.logger is new_logger
    assert api_init.log_fetch is new_log_fetch

    assert isinstance(api_init.router, _FakeAPIRouter)
    assert api_init.router.prefix == "/api/dedup"
    assert api_init.router.tags == ["dedup"]
    assert api_init.router.included == [route_modules[name].router for name in route_names]
    assert all(route_modules[name].router not in api_init.router.included for name in removed_route_names)


def test_dedup_api_package_source_does_not_keep_static_re_exports() -> None:
    source = API_INIT.read_text(encoding="utf-8")
    assert "from .base import _error_response, _success_response, get_admin_user, log_fetch, logger" not in source
    assert "from .batch import router as batch_router" not in source


def test_dedup_api_package_rebuilds_route_app_after_dedup_route_rebind(monkeypatch) -> None:
    """改挂 ``DedupAPIRoute`` 后必须重建 route.app, 否则旧 handler 仍在生效。"""

    from fastapi.routing import APIRoute

    import services.dedup.api as api_module
    from services.dedup.api._exceptions import DedupAPIRoute

    async def endpoint():
        return {"ok": True}

    fake_route = APIRoute("/probe", endpoint=endpoint, methods=["GET"])
    old_app = fake_route.app
    fake_router = _FakeAPIRouter(prefix="/api/dedup", tags=["dedup"])
    fake_router.routes = [fake_route]

    monkeypatch.setattr(api_module, "APIRouter", lambda *args, **kwargs: fake_router)
    monkeypatch.setattr(api_module, "_ROUTE_MODULES", [])

    rebuilt = api_module._build_router()

    assert rebuilt is fake_router
    assert isinstance(fake_route, DedupAPIRoute)
    assert fake_route.app is not old_app
