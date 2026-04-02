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

    base = ModuleType("services.dedup.api.base")
    base._error_response = object()
    base._success_response = object()
    base.get_admin_user = object()
    base.log_fetch = object()
    base.logger = object()

    route_modules: dict[str, ModuleType] = {}
    route_names = [
        "scan",
        "groups",
        "clean",
        "monitor",
        "config",
        "whitelist",
        "operations",
        "pending",
        "schedule",
        "templates",
        "notify",
        "history",
        "batch",
        "files",
        "export",
        "sources",
    ]
    for route_name in route_names:
        route_module = ModuleType(f"services.dedup.api.{route_name}")
        route_module.router = object()
        route_modules[route_name] = route_module

    extra = {
        "fastapi": fastapi,
        "services": services_pkg,
        "services.dedup": dedup_pkg,
        "services.dedup.api": api_pkg,
        "services.dedup.api.base": base,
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


def test_dedup_api_package_source_does_not_keep_static_re_exports() -> None:
    source = API_INIT.read_text(encoding="utf-8")
    assert "from .base import _error_response, _success_response, get_admin_user, log_fetch, logger" not in source
    assert "from .batch import router as batch_router" not in source
