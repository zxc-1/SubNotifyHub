from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
EXECUTORS_INIT = ROOT / "web_access/executors/__init__.py"
STEALTH_INIT = ROOT / "web_access/executors/stealth_backends/__init__.py"
SOURCES_INIT = ROOT / "notifier/sources/__init__.py"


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


def test_executor_and_source_packages_follow_live_exports(monkeypatch) -> None:
    web_access_pkg = ModuleType("web_access")
    web_access_pkg.__path__ = []  # type: ignore[attr-defined]
    executors_pkg = ModuleType("web_access.executors")
    executors_pkg.__path__ = []  # type: ignore[attr-defined]
    manager_mod = ModuleType("web_access.executors.manager")
    manager_mod.ExecutorManager = object()

    stealth_pkg = ModuleType("web_access.executors.stealth_backends")
    stealth_pkg.__path__ = []  # type: ignore[attr-defined]
    base_mod = ModuleType("web_access.executors.stealth_backends.base")
    base_mod.BaseStealthBackend = object()
    base_mod.StealthRunResult = object()

    cloak_mod = ModuleType("web_access.executors.stealth_backends.cloak_backend")
    uc_mod = ModuleType("web_access.executors.stealth_backends.uc_backend")

    class _CloakBackend:
        def __init__(self, *, base_ctx=None) -> None:
            self.base_ctx = base_ctx

    class _UcBackend:
        def __init__(self, *, base_ctx=None) -> None:
            self.base_ctx = base_ctx

    cloak_mod.CloakBrowserStealthBackend = _CloakBackend
    uc_mod.UndetectedChromedriverBackend = _UcBackend

    notifier_pkg = ModuleType("notifier")
    notifier_pkg.__path__ = []  # type: ignore[attr-defined]
    sources_pkg = ModuleType("notifier.sources")
    sources_pkg.__path__ = []  # type: ignore[attr-defined]
    parser_registry_mod = ModuleType("notifier.sources.parser_registry")
    parser_registry_mod.ParserRegistry = object()
    parser_registry_mod.default_registry = object()
    parser_registry_mod.get = object()
    parser_registry_mod.is_registered = object()
    parser_registry_mod.list_registered = object()
    parser_registry_mod.register = object()

    extra = {
        "web_access": web_access_pkg,
        "web_access.executors": executors_pkg,
        "web_access.executors.manager": manager_mod,
        "web_access.executors.stealth_backends": stealth_pkg,
        "web_access.executors.stealth_backends.base": base_mod,
        "web_access.executors.stealth_backends.cloak_backend": cloak_mod,
        "web_access.executors.stealth_backends.uc_backend": uc_mod,
        "notifier": notifier_pkg,
        "notifier.sources": sources_pkg,
        "notifier.sources.parser_registry": parser_registry_mod,
    }

    executors_init = _load_module("web_access.executors", EXECUTORS_INIT, "web_access.executors", monkeypatch, extra)
    stealth_init = _load_module(
        "web_access.executors.stealth_backends",
        STEALTH_INIT,
        "web_access.executors.stealth_backends",
        monkeypatch,
        extra,
    )
    sources_init = _load_module("notifier.sources", SOURCES_INIT, "notifier.sources", monkeypatch, extra)

    new_executor_manager = object()
    new_base_backend = object()
    new_run_result = object()
    new_parser_registry = object()
    new_default_registry = object()

    class _NewCloakBackend:
        def __init__(self, *, base_ctx=None) -> None:
            self.base_ctx = base_ctx

    class _NewUcBackend:
        def __init__(self, *, base_ctx=None) -> None:
            self.base_ctx = base_ctx

    manager_mod.ExecutorManager = new_executor_manager
    base_mod.BaseStealthBackend = new_base_backend
    base_mod.StealthRunResult = new_run_result
    cloak_mod.CloakBrowserStealthBackend = _NewCloakBackend
    uc_mod.UndetectedChromedriverBackend = _NewUcBackend
    parser_registry_mod.ParserRegistry = new_parser_registry
    parser_registry_mod.default_registry = new_default_registry

    assert executors_init.ExecutorManager is new_executor_manager
    assert stealth_init.BaseStealthBackend is new_base_backend
    assert stealth_init.StealthRunResult is new_run_result
    assert stealth_init.CloakBrowserStealthBackend is _NewCloakBackend
    assert stealth_init.UndetectedChromedriverBackend is _NewUcBackend
    assert isinstance(stealth_init.build_stealth_backend("cloakbrowser", base_ctx={"x": 1}), _NewCloakBackend)
    assert isinstance(stealth_init.build_stealth_backend(base_ctx={"y": 2}), _NewUcBackend)
    assert sources_init.ParserRegistry is new_parser_registry
    assert sources_init.default_registry is new_default_registry


def test_executor_and_source_package_sources_do_not_keep_static_re_exports() -> None:
    assert "from .manager import ExecutorManager" not in EXECUTORS_INIT.read_text(encoding="utf-8")
    assert "from .base import BaseStealthBackend, StealthRunResult" not in STEALTH_INIT.read_text(encoding="utf-8")
    assert "from .cloak_backend import CloakBrowserStealthBackend" not in STEALTH_INIT.read_text(encoding="utf-8")
    assert "from .uc_backend import UndetectedChromedriverBackend" not in STEALTH_INIT.read_text(encoding="utf-8")
    assert "from .parser_registry import ParserRegistry, default_registry, get, is_registered, list_registered, register" not in SOURCES_INIT.read_text(
        encoding="utf-8"
    )
