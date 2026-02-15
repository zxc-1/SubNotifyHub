from __future__ import annotations

from typing import Any, Dict, Optional

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from domain.events import SourceEvent
from notifier.models import NotificationContent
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


def _get_runner(source: str) -> StepRunner:
    s = str(source or "").strip().lower() or "unknown"
    r = _RUNNERS.get(s)
    if r is None:
        r = StepRunner(steps=get_steps_for_source(s))
        _RUNNERS[s] = r
    return r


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
        biz.detail(f"dispatch runner 失败，回退到显式链 - source={se.source}, 原因={type(e).__name__}")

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
    plugin_reg = getattr(getattr(app, "state", None), "plugin_registry", None)
    if plugin_reg is None:
        return
    data = getattr(plugin_reg, "data", {}) or {}

    # --- source parsers
    m = data.get("source_parsers") or data.get("parsers")
    if isinstance(m, dict):
        for name, fn in m.items():
            if not name or not callable(fn):
                continue
            try:
                parser_registry.register(str(name))(fn)
            except (ValueError, TypeError, RuntimeError) as e:
                biz.detail(f"插件源解析器注册失败 - 名称={name}, 原因={type(e).__name__}")

    # --- event handlers
    h = data.get("event_handlers") or data.get("handlers")
    if isinstance(h, dict):
        for k, fn in h.items():
            if not callable(fn):
                continue
            try:
                src2 = "*"
                ev2: str | None = "*"
                if isinstance(k, tuple) or isinstance(k, list):
                    if len(k) >= 1:
                        src2 = str(k[0])
                    if len(k) >= 2:
                        ev2 = str(k[1])
                elif isinstance(k, str) and ":" in k:
                    src2, ev2 = k.split(":", 1)
                elif isinstance(k, str):
                    # treat as source-only wildcard
                    src2 = k
                    ev2 = "*"
                else:
                    continue
                handler_registry.register(src2, ev2)(fn)
            except (ValueError, TypeError, RuntimeError) as e:
                biz.detail(f"插件事件处理器注册失败 - 键={repr(k)}, 原因={type(e).__name__}")

    # Nested dict form: {source: {event: fn}}
    if isinstance(h, dict):
        for src2, inner in h.items():
            if not isinstance(inner, dict):
                continue
            for ev2, fn in inner.items():
                if not callable(fn):
                    continue
                try:
                    handler_registry.register(str(src2), str(ev2))(fn)
                except (ValueError, TypeError, RuntimeError) as e:
                    biz.detail(f"插件事件处理器注册失败 - 源={src2}, 事件={ev2}, 原因={type(e).__name__}")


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
