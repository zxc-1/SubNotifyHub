"""Project-local page access subsystem."""

from __future__ import annotations

import dis
import sys
from importlib import import_module
from importlib.machinery import ModuleSpec
from types import ModuleType
from typing import Any

__all__ = [
    "AccessPolicy",
    "AssetRequest",
    "AssetService",
    "AssetSnapshot",
    "GatewayService",
    "PageGateway",
    "PageRequest",
    "PageSnapshot",
    "asset_service",
    "get_or_create_asset_service",
    "get_or_create_page_service",
    "page_service",
]

_MODEL_EXPORTS = {
    "AccessPolicy": ("web_access.models", "AccessPolicy"),
    "AssetRequest": ("web_access.models", "AssetRequest"),
    "AssetSnapshot": ("web_access.models", "AssetSnapshot"),
    "PageRequest": ("web_access.models", "PageRequest"),
    "PageSnapshot": ("web_access.models", "PageSnapshot"),
}
_ASSET_EXPORTS = {
    "AssetService": ("web_access.asset_service", "AssetService"),
    "get_or_create_asset_service": ("web_access.asset_service", "get_or_create_asset_service"),
}
_GATEWAY_EXPORTS = {
    "PageGateway": ("web_access.gateway", "PageGateway"),
}
_SERVICE_RUNTIME_EXPORTS = {
    "GatewayService": ("web_access.service", "GatewayService"),
    "asset_service": ("web_access.service", "asset_service"),
    "get_or_create_page_service": ("web_access.service", "get_or_create_page_service"),
    "page_service": ("web_access.service", "page_service"),
}
_EXPORTS = {
    **_MODEL_EXPORTS,
    **_ASSET_EXPORTS,
    **_GATEWAY_EXPORTS,
    **_SERVICE_RUNTIME_EXPORTS,
}
_RUNTIME_SINGLETON_EXPORTS = {"asset_service", "page_service"}
_CONFLICTING_CHILD_MODULE_ATTRS = ("asset_service",)
_FACADE_CHILD_MODULE_CACHE: dict[str, ModuleType] = {}
_MISSING = object()


def _conflicting_child_attrs_snapshot() -> dict[str, object]:
    return {attr_name: globals().get(attr_name, _MISSING) for attr_name in _CONFLICTING_CHILD_MODULE_ATTRS}


def _conflicting_child_modules_snapshot() -> set[str]:
    return {f"web_access.{attr_name}" for attr_name in _CONFLICTING_CHILD_MODULE_ATTRS if f"web_access.{attr_name}" in sys.modules}


def _clear_facade_loaded_conflicting_child_modules(
    attrs_snapshot: dict[str, object],
    modules_snapshot: set[str],
) -> None:
    for attr_name, previous_value in attrs_snapshot.items():
        current_value = globals().get(attr_name, _MISSING)
        if previous_value is _MISSING and isinstance(current_value, ModuleType):
            globals().pop(attr_name, None)
        module_name = f"web_access.{attr_name}"
        if module_name not in modules_snapshot and module_name in sys.modules:
            loaded_module = sys.modules.pop(module_name)
            if isinstance(loaded_module, ModuleType):
                _FACADE_CHILD_MODULE_CACHE[module_name] = loaded_module


class _CachedChildModuleLoader:
    def __init__(self, module: ModuleType) -> None:
        self._module = module

    def create_module(self, spec: ModuleSpec) -> ModuleType:
        return self._module

    def exec_module(self, module: ModuleType) -> None:
        return None


class _CachedChildModuleFinder:
    _WEB_ACCESS_RUNTIME_FACADE_FINDER = True

    def find_spec(self, fullname: str, path: object = None, target: object = None) -> ModuleSpec | None:
        del path, target
        parent_module = sys.modules.get(__name__)
        cached_modules = getattr(parent_module, "_FACADE_CHILD_MODULE_CACHE", {})
        cached_module = cached_modules.get(fullname)
        if not isinstance(cached_module, ModuleType):
            return None
        return ModuleSpec(fullname, _CachedChildModuleLoader(cached_module), origin=getattr(cached_module, "__file__", None))


if not any(getattr(finder, "_WEB_ACCESS_RUNTIME_FACADE_FINDER", False) for finder in sys.meta_path):
    sys.meta_path.insert(0, _CachedChildModuleFinder())


def _current_opcode_name(frame_depth: int) -> str | None:
    try:
        frame = sys._getframe(frame_depth)
    except ValueError:
        return None
    for instruction in dis.get_instructions(frame.f_code):
        if instruction.offset == frame.f_lasti:
            return instruction.opname
    return None


def _is_facade_import_context() -> bool:
    opcode = _current_opcode_name(3)
    if opcode in {"IMPORT_FROM", "CALL_INTRINSIC_1"}:
        return True
    try:
        caller = sys._getframe(3)
    except ValueError:
        return False
    return caller.f_code.co_name == "_handle_fromlist" and caller.f_code.co_filename == "<frozen importlib._bootstrap>"


class _RuntimeFacadeModule(ModuleType):
    def __getattribute__(self, name: str) -> Any:
        if name == "asset_service" and _is_facade_import_context():
            return _resolve_export(name, cache=False)
        return super().__getattribute__(name)


sys.modules[__name__].__class__ = _RuntimeFacadeModule


def _resolve_export(name: str, *, cache: bool) -> Any:
    try:
        module_name, attr_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    attrs_snapshot = _conflicting_child_attrs_snapshot()
    modules_snapshot = _conflicting_child_modules_snapshot()
    module = import_module(module_name)
    _clear_facade_loaded_conflicting_child_modules(attrs_snapshot, modules_snapshot)
    value = getattr(module, attr_name)
    if cache and name not in _RUNTIME_SINGLETON_EXPORTS:
        globals()[name] = value
    return value


def __getattr__(name: str) -> Any:
    return _resolve_export(name, cache=True)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
