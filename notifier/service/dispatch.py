from __future__ import annotations

from typing import Any, Dict, Optional

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from domain.events import SourceEvent
from domain.models import NotificationContent
from notifier.service.event_handler_registry import default_registry as handler_registry
from notifier.service.process import process_via_pipeline
from notifier.service.step_runner import StepRunner, get_steps_for_source
from notifier.sources import builtins as _builtins  # noqa: F401
from notifier.sources.parser_registry import default_registry as parser_registry

"""Inbound event dispatch (P2).

Runtime chain (default):

  source -> parser -> pipeline(steps) -> renderer -> channels

- *source* is determined by the caller (recommended) or inferred from payload.
- Parsers are registered in :mod:`notifier.sources`.
- Event handlers are registered in :mod:`notifier.service.event_handler_registry`.

This module keeps backward compatibility: if no handler is registered for a
(source,event), it falls back to the configured pipeline.
"""


# Ensure built-in parsers are registered.

biz = get_biz_logger(__name__)


def _infer_source(payload: Any, *, fallback: str = "emby") -> str:
    if isinstance(payload, SourceEvent):
        return str(payload.source or fallback).strip().lower() or fallback
    if isinstance(payload, dict):
        for k in ("_source", "source", "Source"):
            try:
                v = payload.get(k)
            except (AttributeError, TypeError):
                v = None
            if v:
                return str(v).strip().lower() or fallback
    return fallback


def _infer_event(se: SourceEvent) -> Optional[str]:
    try:
        if se.event:
            return str(se.event).strip().lower() or None
    except (AttributeError, TypeError):
        pass
    # fallback: try raw fields
    try:
        raw = dict(se.raw or {})
        v = raw.get("Event") or raw.get("event") or raw.get("NotificationType") or raw.get("notificationType")
        if v:
            return str(v).strip().lower() or None
    except (AttributeError, TypeError, ValueError):
        pass
    return None


_RUNNERS: dict[str, StepRunner] = {}
_PLUGIN_DISPATCH_RESTORE_ATTR = "_plugin_dispatch_registry_restore"


def _get_runner(source: str) -> StepRunner:
    s = str(source or "").strip().lower() or "unknown"
    r = _RUNNERS.get(s)
    if r is None:
        r = StepRunner(steps=get_steps_for_source(s))
        _RUNNERS[s] = r
    return r


def clear_runner_cache() -> None:
    _RUNNERS.clear()


async def _default_handler(se: SourceEvent) -> Optional[NotificationContent]:
    """Default handler: run pipeline for the source.

    For historical behavior, we keep the explicit fallback chain via
    :func:`notifier.service.process.process_via_pipeline`.
    """
    # Prefer a per-source step chain when configured.
    try:
        runner = _get_runner(se.source)
        out = await runner.run(se)
        if out is not None:
            return out
    except (RuntimeError, ValueError, TypeError) as e:
        biz.warn(
            "⚠️ 分发器运行失败：按配置的 step runner 处理异常，已回退到历史显式 pipeline。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 PIPELINE_STEPS 配置与各 step 的入参/出参类型是否匹配。",
            源=str(se.source or ""),
            错误=type(e).__name__,
            原因="runner 异常回退",
            reason="dispatch_runner_fallback",
            exc=e,
        )

    return await process_via_pipeline(se)


# Register the default handler at import time.
if handler_registry.get("*", "*") is None:
    handler_registry.register("*", "*")(_default_handler)


async def process_inbound(payload: Dict[str, Any] | SourceEvent, *, source: str | None = None) -> Optional[NotificationContent]:
    """Process an inbound event (dict or SourceEvent) to NotificationContent."""

    src = str(source).strip().lower() if source else _infer_source(payload)

    # 1) parser
    se = parser_registry.parse(payload, source=src)

    # 2) select handler by (source,event)
    ev = _infer_event(se)
    fn = handler_registry.get(se.source, ev)
    if fn is None:
        fn = _default_handler

    # 3) run handler
    return await fn(se)


def _plugin_registry_data(app: Any) -> dict[str, Any]:
    plugin_reg = getattr(getattr(app, "state", None), "plugin_registry", None)
    if plugin_reg is None:
        return {}
    data = getattr(plugin_reg, "data", {}) or {}
    return data if isinstance(data, dict) else {}


def register_source_parsers(data: dict[str, Any]) -> None:
    parsers = data.get("source_parsers") or data.get("parsers")
    if not isinstance(parsers, dict):
        return
    for name, fn in parsers.items():
        if not name or not callable(fn):
            continue
        try:
            parser_registry.register(str(name))(fn)
        except (ValueError, TypeError, RuntimeError) as exc:
            biz.detail(f"插件源解析器注册失败 - 名称={name}, 原因={type(exc).__name__}")


def normalize_handler_key(key: Any) -> tuple[str, str | None] | None:
    if isinstance(key, (tuple, list)):
        if not key:
            return None
        source = str(key[0])
        event = str(key[1]) if len(key) >= 2 else "*"
        return source, event
    if isinstance(key, str) and ":" in key:
        source, event = key.split(":", 1)
        return source, event
    if isinstance(key, str):
        return key, "*"
    return None


def _normalize_parser_key(source: Any) -> str:
    return str(source or "").strip().lower()


def _normalize_handler_source(source: Any) -> str:
    return str(source or "").strip().lower() or "unknown"


def _normalize_handler_event(event: Any) -> str:
    normalized = str(event or "").strip().lower()
    return normalized or "*"


def _get_exact_handler(source: Any, event: Any) -> Any:
    handlers = getattr(handler_registry, "_handlers", None)
    if isinstance(handlers, dict):
        return handlers.get((_normalize_handler_source(source), _normalize_handler_event(event)))
    return handler_registry.get(str(source), None if event is None else str(event))


def _iter_plugin_source_parsers(data: dict[str, Any]):
    parsers = data.get("source_parsers") or data.get("parsers")
    if not isinstance(parsers, dict):
        return
    for name, fn in parsers.items():
        if name and callable(fn):
            yield name, fn


def _iter_plugin_event_handlers(data: dict[str, Any]):
    handlers = data.get("event_handlers") or data.get("handlers")
    if not isinstance(handlers, dict):
        return
    for key, fn in handlers.items():
        normalized = normalize_handler_key(key)
        if normalized is None or not callable(fn):
            continue
        source, event = normalized
        yield source, event, fn
    for source, inner in handlers.items():
        if not isinstance(inner, dict):
            continue
        for event, fn in inner.items():
            if callable(fn):
                yield source, event, fn


def _capture_plugin_dispatch_restore_state(data: dict[str, Any]) -> dict[str, dict[Any, Any]]:
    state: dict[str, dict[Any, Any]] = {"parsers": {}, "handlers": {}}
    for name, _fn in _iter_plugin_source_parsers(data) or ():
        key = _normalize_parser_key(name)
        if key and key not in state["parsers"]:
            state["parsers"][key] = parser_registry.get(key)
    for source, event, _fn in _iter_plugin_event_handlers(data) or ():
        key = (_normalize_handler_source(source), _normalize_handler_event(event))
        if key not in state["handlers"]:
            state["handlers"][key] = _get_exact_handler(source, event)
    return state


def _register_handler(source: Any, event: Any, fn: Any, *, detail: str) -> None:
    if not callable(fn):
        return
    try:
        handler_registry.register(str(source), None if event is None else str(event))(fn)
    except (ValueError, TypeError, RuntimeError) as exc:
        biz.detail(f"{detail}, 原因={type(exc).__name__}")


def register_flat_event_handlers(data: dict[str, Any]) -> None:
    handlers = data.get("event_handlers") or data.get("handlers")
    if not isinstance(handlers, dict):
        return
    for key, fn in handlers.items():
        normalized = normalize_handler_key(key)
        if normalized is None or not callable(fn):
            continue
        source, event = normalized
        _register_handler(source, event, fn, detail=f"插件事件处理器注册失败 - 键={repr(key)}")


def register_nested_event_handlers(data: dict[str, Any]) -> None:
    handlers = data.get("event_handlers") or data.get("handlers")
    if not isinstance(handlers, dict):
        return
    for source, inner in handlers.items():
        if not isinstance(inner, dict):
            continue
        for event, fn in inner.items():
            _register_handler(source, event, fn, detail=f"插件事件处理器注册失败 - 源={source}, 事件={event}")


def unregister_source_parsers(data: dict[str, Any], restore_state: dict[str, dict[Any, Any]] | None = None) -> None:
    parsers = data.get("source_parsers") or data.get("parsers")
    if not isinstance(parsers, dict):
        return
    for name, fn in parsers.items():
        if not callable(fn):
            continue
        key = _normalize_parser_key(name)
        previous_by_key = (restore_state or {}).get("parsers", {})
        if key in previous_by_key and parser_registry.get(key) is fn:
            previous = previous_by_key[key]
            if previous is not None:
                parser_registry.register(key)(previous)
                continue
        unregister = getattr(parser_registry, "unregister", None)
        if callable(unregister):
            unregister(str(name), expected=fn)


def unregister_flat_event_handlers(data: dict[str, Any], restore_state: dict[str, dict[Any, Any]] | None = None) -> None:
    handlers = data.get("event_handlers") or data.get("handlers")
    if not isinstance(handlers, dict):
        return
    unregister = getattr(handler_registry, "unregister", None)
    if not callable(unregister):
        return
    for key, fn in handlers.items():
        normalized = normalize_handler_key(key)
        if normalized is None or not callable(fn):
            continue
        source, event = normalized
        key = (_normalize_handler_source(source), _normalize_handler_event(event))
        previous_by_key = (restore_state or {}).get("handlers", {})
        if key in previous_by_key and _get_exact_handler(source, event) is fn:
            previous = previous_by_key[key]
            if previous is not None:
                handler_registry.register(source, event)(previous)
                continue
        unregister(source, event, expected=fn)


def unregister_nested_event_handlers(data: dict[str, Any], restore_state: dict[str, dict[Any, Any]] | None = None) -> None:
    handlers = data.get("event_handlers") or data.get("handlers")
    if not isinstance(handlers, dict):
        return
    unregister = getattr(handler_registry, "unregister", None)
    if not callable(unregister):
        return
    for source, inner in handlers.items():
        if not isinstance(inner, dict):
            continue
        for event, fn in inner.items():
            if callable(fn):
                key = (_normalize_handler_source(source), _normalize_handler_event(event))
                previous_by_key = (restore_state or {}).get("handlers", {})
                if key in previous_by_key and _get_exact_handler(source, event) is fn:
                    previous = previous_by_key[key]
                    if previous is not None:
                        handler_registry.register(str(source), str(event))(previous)
                        continue
                unregister(str(source), str(event), expected=fn)


def register_plugin_parsers_and_handlers(app: Any) -> None:
    """Best-effort load plugin contributions into registries.

    This reads from ``app.state.plugin_registry.data``. Plugins can contribute:
      - data['source_parsers']: dict[source_name -> parser_fn]
      - data['event_handlers']: mapping that describes handlers

    Supported shapes for event_handlers:
      - {(source,event): fn}
      - {'source:event': fn}
      - {source: {event: fn}}
    """
    data = _plugin_registry_data(app)
    if not data:
        return
    state = getattr(app, "state", None)
    if state is not None:
        setattr(state, _PLUGIN_DISPATCH_RESTORE_ATTR, _capture_plugin_dispatch_restore_state(data))
    register_source_parsers(data)
    register_flat_event_handlers(data)
    register_nested_event_handlers(data)


def unregister_plugin_parsers_and_handlers(app: Any) -> None:
    data = _plugin_registry_data(app)
    if not data:
        return
    state = getattr(app, "state", None)
    restore_state = getattr(state, _PLUGIN_DISPATCH_RESTORE_ATTR, None) if state is not None else None
    unregister_source_parsers(data, restore_state if isinstance(restore_state, dict) else None)
    unregister_flat_event_handlers(data, restore_state if isinstance(restore_state, dict) else None)
    unregister_nested_event_handlers(data, restore_state if isinstance(restore_state, dict) else None)
    if state is not None and hasattr(state, _PLUGIN_DISPATCH_RESTORE_ATTR):
        delattr(state, _PLUGIN_DISPATCH_RESTORE_ATTR)


def preflight_validate_dispatch() -> None:
    """Fail-fast validation for the dispatch module.

    This is called by :mod:`bootstrap.bootstrap_preflight` to catch common
    miswirings (missing builtins import side effects, broken registries) early.

    Keep it lightweight: no network calls, no heavy imports.
    """

    # builtins import should have registered parsers at module import time.
    try:
        if parser_registry is None:
            raise ConfigurationError("parser_registry is None")
        if handler_registry is None:
            raise ConfigurationError("handler_registry is None")
    except Exception as e:
        raise ConfigurationError("dispatch registries not initialized", cause=e) from e

    # Ensure we have at least the default handler.
    try:
        fn = handler_registry.get("*", "*")
        if fn is None:
            raise ConfigurationError("default handler not registered")
        if not callable(fn):
            raise ConfigurationError("default handler is not callable")
    except Exception as e:
        raise ConfigurationError("dispatch default handler invalid", cause=e) from e
