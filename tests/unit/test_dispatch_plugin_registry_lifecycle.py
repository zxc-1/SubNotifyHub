from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI

from notifier.service import dispatch
from notifier.service.event_handler_registry import EventHandlerRegistry
from notifier.sources.parser_registry import ParserRegistry


def _make_app(data: dict[str, Any]) -> FastAPI:
    app = FastAPI()
    app.state.plugin_registry = SimpleNamespace(data=data)
    return app


def test_shutdown_unregisters_plugin_dispatch_registries(monkeypatch) -> None:
    from bootstrap.lifecycle_hooks import shutdown_hooks

    parser_registry = ParserRegistry()
    handler_registry = EventHandlerRegistry()

    def parser(payload):  # type: ignore[no-untyped-def]
        return payload

    async def handler(_event):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(dispatch, "parser_registry", parser_registry)
    monkeypatch.setattr(dispatch, "handler_registry", handler_registry)

    app = _make_app(
        {
            "source_parsers": {"plugin_source": parser},
            "event_handlers": {"plugin_source:created": handler},
        }
    )
    dispatch.register_plugin_parsers_and_handlers(app)
    assert parser_registry.get("plugin_source") is parser
    assert handler_registry.get("plugin_source", "created") is handler

    hook = next(hook for hook in shutdown_hooks() if hook.name == "plugins: dispatch_registry")
    asyncio.run(hook.fn(app, SimpleNamespace()))

    assert parser_registry.get("plugin_source") is None
    assert handler_registry.get("plugin_source", "created") is None


def test_plugin_dispatch_shutdown_restores_previous_builtin_parser_and_handler(monkeypatch) -> None:
    from bootstrap.lifecycle_hooks import shutdown_hooks

    parser_registry = ParserRegistry()
    handler_registry = EventHandlerRegistry()

    def builtin_parser(payload):  # type: ignore[no-untyped-def]
        return {"source": "builtin", "payload": payload}

    def plugin_parser(payload):  # type: ignore[no-untyped-def]
        return {"source": "plugin", "payload": payload}

    async def builtin_handler(_event):  # type: ignore[no-untyped-def]
        return None

    async def plugin_handler(_event):  # type: ignore[no-untyped-def]
        return None

    parser_registry.register("emby")(builtin_parser)
    handler_registry.register("emby", "created")(builtin_handler)
    monkeypatch.setattr(dispatch, "parser_registry", parser_registry)
    monkeypatch.setattr(dispatch, "handler_registry", handler_registry)

    app = _make_app(
        {
            "source_parsers": {"emby": plugin_parser},
            "event_handlers": {"emby:created": plugin_handler},
        }
    )
    dispatch.register_plugin_parsers_and_handlers(app)
    assert parser_registry.get("emby") is plugin_parser
    assert handler_registry.get("emby", "created") is plugin_handler

    hook = next(hook for hook in shutdown_hooks() if hook.name == "plugins: dispatch_registry")
    asyncio.run(hook.fn(app, SimpleNamespace()))

    assert parser_registry.get("emby") is builtin_parser
    assert handler_registry.get("emby", "created") is builtin_handler
