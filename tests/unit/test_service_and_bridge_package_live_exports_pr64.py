from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
ADMIN_AUTH_INIT = ROOT / "services/admin_auth/__init__.py"
FORWARD_INIT = ROOT / "services/forward/__init__.py"
UI_PREFS_INIT = ROOT / "services/ui_prefs/__init__.py"
CORE_SERVICES_INIT = ROOT / "core/services/__init__.py"
FORWARD_BRIDGE_INIT = ROOT / "forward_bridge/__init__.py"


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


def test_service_packages_follow_live_usecase_exports(monkeypatch) -> None:
    services_pkg = ModuleType("services")
    services_pkg.__path__ = []  # type: ignore[attr-defined]

    admin_auth_pkg = ModuleType("services.admin_auth")
    admin_auth_pkg.__path__ = []  # type: ignore[attr-defined]
    admin_auth_usecases = ModuleType("services.admin_auth.usecases")
    admin_auth_usecases.AdminAuthUsecase = object()
    admin_auth_usecases.get_admin_auth_usecase = object()

    forward_pkg = ModuleType("services.forward")
    forward_pkg.__path__ = []  # type: ignore[attr-defined]
    forward_usecases = ModuleType("services.forward.usecases")
    forward_usecases.ForwardUsecase = object()
    forward_usecases.get_forward_usecase = object()

    ui_prefs_pkg = ModuleType("services.ui_prefs")
    ui_prefs_pkg.__path__ = []  # type: ignore[attr-defined]
    ui_prefs_usecases = ModuleType("services.ui_prefs.usecases")
    ui_prefs_usecases.UiPrefsUsecase = object()
    ui_prefs_usecases.get_ui_prefs_usecase = object()

    extra = {
        "services": services_pkg,
        "services.admin_auth": admin_auth_pkg,
        "services.admin_auth.usecases": admin_auth_usecases,
        "services.forward": forward_pkg,
        "services.forward.usecases": forward_usecases,
        "services.ui_prefs": ui_prefs_pkg,
        "services.ui_prefs.usecases": ui_prefs_usecases,
    }

    admin_auth_init = _load_module("services.admin_auth", ADMIN_AUTH_INIT, "services.admin_auth", monkeypatch, extra)
    forward_init = _load_module("services.forward", FORWARD_INIT, "services.forward", monkeypatch, extra)
    ui_prefs_init = _load_module("services.ui_prefs", UI_PREFS_INIT, "services.ui_prefs", monkeypatch, extra)

    new_admin_cls = object()
    new_admin_getter = object()
    admin_auth_usecases.AdminAuthUsecase = new_admin_cls
    admin_auth_usecases.get_admin_auth_usecase = new_admin_getter

    new_forward_cls = object()
    new_forward_getter = object()
    forward_usecases.ForwardUsecase = new_forward_cls
    forward_usecases.get_forward_usecase = new_forward_getter

    new_ui_cls = object()
    new_ui_getter = object()
    ui_prefs_usecases.UiPrefsUsecase = new_ui_cls
    ui_prefs_usecases.get_ui_prefs_usecase = new_ui_getter

    assert admin_auth_init.AdminAuthUsecase is new_admin_cls
    assert admin_auth_init.get_admin_auth_usecase is new_admin_getter
    assert forward_init.ForwardUsecase is new_forward_cls
    assert forward_init.get_forward_usecase is new_forward_getter
    assert ui_prefs_init.UiPrefsUsecase is new_ui_cls
    assert ui_prefs_init.get_ui_prefs_usecase is new_ui_getter


def test_core_services_and_forward_bridge_follow_live_exports(monkeypatch) -> None:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    core_services_pkg = ModuleType("core.services")
    core_services_pkg.__path__ = []  # type: ignore[attr-defined]
    dashboard_health_module = ModuleType("core.services.dashboard_health")
    dashboard_health_module.DashboardHealthService = object()
    dashboard_health_module.run_once = object()
    base_module = ModuleType("core.services.base")
    base_module.Service = object()
    cloud115_health_module = ModuleType("core.services.cloud115_health")
    cloud115_health_module.Cloud115HealthService = object()
    hdhive_checkin_module = ModuleType("core.services.hdhive_checkin")
    hdhive_checkin_module.HDHiveCheckinService = object()
    hotlist_module = ModuleType("core.services.hotlist")
    hotlist_module.HotlistService = object()
    manager_module = ModuleType("core.services.manager")
    manager_module.ServiceManager = object()
    poster_cache_module = ModuleType("core.services.poster_cache_evict")
    poster_cache_module.PosterCacheEvictService = object()

    forward_bridge_pkg = ModuleType("forward_bridge")
    forward_bridge_pkg.__path__ = []  # type: ignore[attr-defined]
    forward_bridge_main = ModuleType("forward_bridge.main")
    forward_bridge_main.app = object()

    extra = {
        "core": core_pkg,
        "core.services": core_services_pkg,
        "core.services.dashboard_health": dashboard_health_module,
        "core.services.base": base_module,
        "core.services.cloud115_health": cloud115_health_module,
        "core.services.hdhive_checkin": hdhive_checkin_module,
        "core.services.hotlist": hotlist_module,
        "core.services.manager": manager_module,
        "core.services.poster_cache_evict": poster_cache_module,
        "forward_bridge": forward_bridge_pkg,
        "forward_bridge.main": forward_bridge_main,
    }

    core_services_init = _load_module("core.services", CORE_SERVICES_INIT, "core.services", monkeypatch, extra)
    forward_bridge_init = _load_module("forward_bridge", FORWARD_BRIDGE_INIT, "forward_bridge", monkeypatch, extra)

    new_run_once = object()
    dashboard_health_module.run_once = new_run_once
    new_app = object()
    forward_bridge_main.app = new_app

    assert core_services_init.run_dashboard_health_once is new_run_once
    assert forward_bridge_init.app is new_app


def test_service_and_bridge_package_sources_do_not_keep_static_re_exports() -> None:
    assert "from .usecases import AdminAuthUsecase as AdminAuthUsecase" not in ADMIN_AUTH_INIT.read_text(encoding="utf-8")
    assert "from .usecases import ForwardUsecase as ForwardUsecase" not in FORWARD_INIT.read_text(encoding="utf-8")
    assert "from .usecases import UiPrefsUsecase as UiPrefsUsecase" not in UI_PREFS_INIT.read_text(encoding="utf-8")
    assert "from .dashboard_health import run_once as run_dashboard_health_once" not in CORE_SERVICES_INIT.read_text(encoding="utf-8")
    assert "from .main import app as app" not in FORWARD_BRIDGE_INIT.read_text(encoding="utf-8")
