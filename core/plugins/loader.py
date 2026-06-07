from __future__ import annotations

import importlib
import inspect
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.plugins.api import PLUGIN_API_VERSION
from core.plugins.registry import PluginInfo, PluginRegistry

"""Plugin loader.

Compatibility
-------------
Historically a "plugin" was just a module imported for side-effects.
This is still supported.

Preferred protocol (P1)
-----------------------
A plugin module may expose a callable ``register``. The loader will call it
after import::

    def register(registry: PluginRegistry, *, app: FastAPI | None = None, settings: Any | None = None) -> None:
        ...

The loader injects a subset of arguments based on the function signature.

Strictness
----------
- ``Settings.CONFIG_STRICT`` controls whether missing/broken plugins fail startup.
"""


biz = get_biz_logger(__name__)


def _snapshot_registry_container(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            "__kind__": "dict",
            "ref": value,
            "items": {key: _snapshot_registry_container(item) for key, item in value.items()},
        }
    if isinstance(value, list):
        return {
            "__kind__": "list",
            "ref": value,
            "items": [_snapshot_registry_container(item) for item in value],
        }
    if isinstance(value, set):
        return {
            "__kind__": "set",
            "ref": value,
            "items": [_snapshot_registry_container(item) for item in value],
        }
    if isinstance(value, tuple):
        return {
            "__kind__": "tuple",
            "items": [_snapshot_registry_container(item) for item in value],
        }
    return value


def _snapshot_registry_data(value: Any) -> Any:
    return _snapshot_registry_container(value)


def _restore_registry_data(target: dict[str, Any], snapshot: dict[str, Any]) -> None:
    restored = _restore_registry_value(target, snapshot)
    if restored is not target:
        target.clear()
        target.update(restored)


def _restore_registry_value(current: Any, snapshot: Any) -> Any:
    if isinstance(snapshot, dict) and snapshot.get("__kind__") == "dict":
        target = snapshot.get("ref")
        if not isinstance(target, dict):
            target = {}
        items = snapshot.get("items", {})
        current_items = set(target.keys())
        snapshot_items = set(items.keys())
        for key in current_items - snapshot_items:
            target.pop(key, None)
        for key, snap_value in items.items():
            if key in target:
                restored = _restore_registry_value(target[key], snap_value)
                if restored is not target[key]:
                    target[key] = restored
            else:
                target[key] = _materialize_registry_data(snap_value)
        return target

    if isinstance(snapshot, dict) and snapshot.get("__kind__") == "list":
        target = snapshot.get("ref")
        if not isinstance(target, list):
            target = []
        target[:] = [_materialize_registry_data(value) for value in snapshot.get("items", [])]
        return target

    if isinstance(snapshot, dict) and snapshot.get("__kind__") == "set":
        target = snapshot.get("ref")
        if not isinstance(target, set):
            target = set()
        target.clear()
        target.update(_materialize_registry_data(value) for value in snapshot.get("items", []))
        return target

    if isinstance(snapshot, dict) and snapshot.get("__kind__") == "tuple":
        return tuple(_materialize_registry_data(value) for value in snapshot.get("items", []))

    return snapshot


def _materialize_registry_data(value: Any) -> Any:
    if isinstance(value, dict) and value.get("__kind__") == "dict":
        return {key: _materialize_registry_data(item) for key, item in value.get("items", {}).items()}
    if isinstance(value, dict) and value.get("__kind__") == "list":
        return [_materialize_registry_data(item) for item in value.get("items", [])]
    if isinstance(value, dict) and value.get("__kind__") == "set":
        return {_materialize_registry_data(item) for item in value.get("items", [])}
    if isinstance(value, dict) and value.get("__kind__") == "tuple":
        return tuple(_materialize_registry_data(item) for item in value.get("items", []))
    return value


def _parse_plugins(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        items = [str(x).strip() for x in raw if str(x).strip()]
        return items
    s = str(raw or "").strip()
    if not s:
        return []
    # split by comma/space/semicolon
    out: list[str] = []
    cur = ""
    for ch in s:
        if ch in ",;\n\t ":
            if cur.strip():
                out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    # de-dup preserving order
    seen = set()
    uniq: list[str] = []
    for m in out:
        if m in seen:
            continue
        seen.add(m)
        uniq.append(m)
    return uniq


def _invoke_register(
    fn: Any,
    *,
    registry: PluginRegistry,
    app: FastAPI | None,
    settings: Any,
    module_name: str,
) -> None:
    # Build kwargs only for parameters that exist.
    try:
        sig = inspect.signature(fn)
        candidate_kwargs: dict[str, Any] = {
            "registry": registry,
            "reg": registry,
            "app": app,
            "settings": settings,
            "logger": biz,
            "module": module_name,
        }
        kwargs = {k: v for k, v in candidate_kwargs.items() if k in sig.parameters}
        if kwargs:
            fn(**kwargs)
            return
        # If no kwargs matched, try positional fallbacks
        params = list(sig.parameters.values())
        arity = len([p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) and p.default is p.empty])
        if arity <= 0:
            fn()
        elif arity == 1:
            fn(registry)
        elif arity == 2:
            fn(registry, app)
        else:
            fn(registry, app, settings)
    except TypeError:
        # Last resort: try the most common call patterns
        try:
            fn(registry=registry, app=app, settings=settings)
        except (TypeError, AttributeError) as e:
            biz.detail(f"插件注册函数调用失败，尝试简化参数：模块={module_name}，原因={type(e).__name__}")
            fn(registry)
    except Exception:
        raise


def _plugin_state_snapshot(registry: PluginRegistry, module_name: str) -> dict[str, Any]:
    return {
        "router_count": len(getattr(registry, "routers", [])),
        "startup_hook_count": len(getattr(registry, "startup_hooks", [])),
        "shutdown_hook_count": len(getattr(registry, "shutdown_hooks", [])),
        "data": _snapshot_registry_data(getattr(registry, "data", {})),
        "had_plugin_info": module_name in getattr(registry, "plugin_infos", {}),
    }


def _restore_plugin_state(registry: PluginRegistry, module_name: str, snapshot: dict[str, Any]) -> None:
    if len(getattr(registry, "routers", [])) > snapshot["router_count"]:
        del registry.routers[snapshot["router_count"] :]
    if len(getattr(registry, "startup_hooks", [])) > snapshot["startup_hook_count"]:
        del registry.startup_hooks[snapshot["startup_hook_count"] :]
    if len(getattr(registry, "shutdown_hooks", [])) > snapshot["shutdown_hook_count"]:
        del registry.shutdown_hooks[snapshot["shutdown_hook_count"] :]

    current_data = getattr(registry, "data", {})
    restored_data = _restore_registry_value(current_data, snapshot["data"])
    if restored_data is not current_data:
        registry.data = restored_data
    if not snapshot["had_plugin_info"]:
        getattr(registry, "plugin_infos", {}).pop(module_name, None)


def _plugin_api_version_ok(module: Any, module_name: str, *, strict: bool) -> bool:
    plugin_version = getattr(module, "PLUGIN_API_VERSION", None)
    if plugin_version is None:
        msg = f"插件 '{module_name}' 缺少 PLUGIN_API_VERSION 声明"
        if strict:
            raise ConfigurationError(msg)
        biz.warn(msg, stage="plugin_load", module=module_name, strict=strict)
        return True

    try:
        plugin_version_int = int(plugin_version)
    except (ValueError, TypeError) as e:
        biz.detail(f"插件 API 版本解析失败：插件={module_name}，版本值={plugin_version!r}，原因={type(e).__name__}")
        plugin_version_int = -1
    if plugin_version_int == int(PLUGIN_API_VERSION):
        return True

    msg = f"插件 '{module_name}' API 版本不兼容：当前版本={plugin_version_int}，期望版本={PLUGIN_API_VERSION}"
    if strict:
        raise ConfigurationError(msg)
    biz.warn(msg, stage="plugin_load", module=module_name, strict=strict)
    return False


def _plugin_info_from_module(module: Any, module_name: str) -> PluginInfo:
    raw_info = getattr(module, "PLUGIN_INFO", None)
    if isinstance(raw_info, Mapping):
        return PluginInfo.from_mapping(module_name, int(PLUGIN_API_VERSION), raw_info)
    return PluginInfo(
        module=module_name,
        api_version=int(PLUGIN_API_VERSION),
        name=getattr(module, "PLUGIN_NAME", None) or getattr(module, "__name__", None) or module_name,
        version=str(getattr(module, "__version__", "") or getattr(module, "VERSION", "") or "").strip() or None,
        description=str(getattr(module, "__doc__", "") or "").strip().splitlines()[0] or None,
    )


def _register_plugin_info(registry: PluginRegistry, module: Any, module_name: str) -> None:
    try:
        registry.set_plugin_info(module_name, _plugin_info_from_module(module, module_name))
    except Exception as e:
        biz.warn_once(
            f"插件元数据解析失败：模块={module_name}。建议：请检查该插件是否按规范提供 PLUGIN_INFO/PLUGIN_NAME/版本信息，或暂时移除该插件后重试。",
            exc=e,
        )


def _register_plugin_module(module: Any, module_name: str, *, registry: PluginRegistry, app: FastAPI | None, settings: Any, strict: bool) -> None:
    register_fn = getattr(module, "register", None)
    if not callable(register_fn):
        biz.ok(f"插件已加载（副作用模式）：{module_name}")
        return

    registry.begin_plugin_registration(module_name, optional=not strict)
    try:
        _invoke_register(register_fn, registry=registry, app=app, settings=settings, module_name=module_name)
    finally:
        registry.end_plugin_registration()
    biz.ok(f"插件已注册：{module_name}")


def _load_one_plugin(module_name: str, *, settings: Any, registry: PluginRegistry, app: FastAPI | None, strict: bool) -> bool:
    module = importlib.import_module(module_name)
    if not _plugin_api_version_ok(module, module_name, strict=strict):
        return False
    _register_plugin_info(registry, module, module_name)
    _register_plugin_module(module, module_name, registry=registry, app=app, settings=settings, strict=strict)
    return True


def load_plugins(
    settings: Any,
    *,
    registry: PluginRegistry | None = None,
    app: FastAPI | None = None,
) -> list[str]:
    """Import and initialize configured plugins.

    Returns a list of imported module paths.
    """
    strict = bool(getattr(settings, "CONFIG_STRICT", False))
    modules = _parse_plugins(getattr(settings, "PLUGINS", ""))
    registry = registry or PluginRegistry()

    loaded: list[str] = []
    for module_name in modules:
        snapshot = _plugin_state_snapshot(registry, module_name)
        try:
            if _load_one_plugin(module_name, settings=settings, registry=registry, app=app, strict=strict):
                loaded.append(module_name)
        except Exception:
            _restore_plugin_state(registry, module_name, snapshot)
            biz.fail(f"插件加载失败：{module_name}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
            if strict:
                raise
    return loaded
