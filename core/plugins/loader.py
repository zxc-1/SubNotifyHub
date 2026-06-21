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


def _settings_bool(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    raw = str(value).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off", ""}:
        return False
    return bool(value)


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
    def _looks_like_signature_typeerror(exc: TypeError) -> bool:
        message = str(exc)
        legacy_markers = (
            "unexpected keyword argument",
            "positional arguments but",
            "required positional argument",
            "takes 1 positional argument but",
            "takes 2 positional arguments but",
            "takes 3 positional arguments but",
            "takes 4 positional arguments but",
            "missing 1 required keyword-only argument",
        )
        return any(marker in message for marker in legacy_markers)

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
        if any(p.kind == p.VAR_KEYWORD for p in sig.parameters.values()):
            fn(**candidate_kwargs)
            return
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
    except TypeError as exc:
        if not _looks_like_signature_typeerror(exc):
            raise
        # Last resort: try the most common call patterns
        try:
            fn(registry=registry, app=app, settings=settings)
        except (TypeError, AttributeError) as e:
            if isinstance(e, TypeError) and not _looks_like_signature_typeerror(e):
                raise
            biz.detail(f"插件注册函数调用失败，尝试简化参数：模块={module_name}，原因={type(e).__name__}")
            fn(registry)
    except Exception:
        raise


def load_plugins(  # noqa: C901  # modularity: ignore
    settings: Any,
    *,
    registry: PluginRegistry | None = None,
    app: FastAPI | None = None,
) -> list[str]:
    """Import and initialize configured plugins.

    Returns a list of imported module paths.
    """

    strict = _settings_bool(getattr(settings, "CONFIG_STRICT", False))
    modules = _parse_plugins(getattr(settings, "PLUGINS", ""))

    if registry is None:
        registry = PluginRegistry()

    loaded: list[str] = []
    for mod in modules:
        before_router_count = len(getattr(registry, "routers", []))
        before_startup_hook_count = len(getattr(registry, "startup_hooks", []))
        before_shutdown_hook_count = len(getattr(registry, "shutdown_hooks", []))
        before_data_snapshot = _snapshot_registry_data(getattr(registry, "data", {}))
        had_plugin_info = mod in getattr(registry, "plugin_infos", {})
        try:
            m = importlib.import_module(mod)
            # Version gate (optional but recommended)
            pv = getattr(m, "PLUGIN_API_VERSION", None)
            if pv is None:
                msg = f"插件 '{mod}' 缺少 PLUGIN_API_VERSION 声明"
                if strict:
                    raise ConfigurationError(msg)
                biz.warn(msg, stage="plugin_load", module=mod, strict=strict)
            else:
                try:
                    pv_int = int(pv)
                except (ValueError, TypeError) as e:
                    biz.detail(f"插件 API 版本解析失败：插件={mod}，版本值={pv!r}，原因={type(e).__name__}")
                    pv_int = -1
                if pv_int != int(PLUGIN_API_VERSION):
                    msg = f"插件 '{mod}' API 版本不兼容：当前版本={pv_int}，期望版本={PLUGIN_API_VERSION}"
                    if strict:
                        raise ConfigurationError(msg)
                    biz.warn(msg, stage="plugin_load", module=mod, strict=strict)
                    continue
            # Best-effort plugin metadata for /debug/plugins.
            try:
                raw_info = getattr(m, "PLUGIN_INFO", None)
                if isinstance(raw_info, Mapping):
                    pi = PluginInfo.from_mapping(mod, int(PLUGIN_API_VERSION), raw_info)
                else:
                    pi = PluginInfo(
                        module=mod,
                        api_version=int(PLUGIN_API_VERSION),
                        name=getattr(m, "PLUGIN_NAME", None) or getattr(m, "__name__", None) or mod,
                        version=str(getattr(m, "__version__", "") or getattr(m, "VERSION", "") or "").strip() or None,
                        description=str(getattr(m, "__doc__", "") or "").strip().splitlines()[0] or None,
                    )
                registry.set_plugin_info(mod, pi)
            except Exception as e:
                biz.warn_once(
                    f"插件元数据解析失败：模块={mod}。建议：请检查该插件是否按规范提供 PLUGIN_INFO/PLUGIN_NAME/版本信息，或暂时移除该插件后重试。",
                    exc=e,
                )

            # Preferred: explicit register() hook.
            reg_fn = getattr(m, "register", None)
            if callable(reg_fn):
                registry.begin_plugin_registration(mod, optional=not strict)
                try:
                    _invoke_register(reg_fn, registry=registry, app=app, settings=settings, module_name=mod)
                finally:
                    registry.end_plugin_registration()
                biz.ok(f"插件已注册：{mod}")
            else:
                biz.ok(f"插件已加载（副作用模式）：{mod}")
            loaded.append(mod)
        except Exception:
            if len(getattr(registry, "routers", [])) > before_router_count:
                del registry.routers[before_router_count:]
            if len(getattr(registry, "startup_hooks", [])) > before_startup_hook_count:
                del registry.startup_hooks[before_startup_hook_count:]
            if len(getattr(registry, "shutdown_hooks", [])) > before_shutdown_hook_count:
                del registry.shutdown_hooks[before_shutdown_hook_count:]
            current_data = getattr(registry, "data", {})
            restored_data = _restore_registry_value(current_data, before_data_snapshot)
            if restored_data is not current_data:
                registry.data = restored_data
            if not had_plugin_info:
                getattr(registry, "plugin_infos", {}).pop(mod, None)
            biz.fail(f"插件加载失败：{mod}。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True)
            if strict:
                raise

    return loaded
