from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from notifier.service import dispatch
from notifier.service.event_handler_registry import EventHandlerRegistry
from notifier.sources.parser_registry import ParserRegistry


def _make_app(data: dict[str, Any]) -> Any:
    return SimpleNamespace(state=SimpleNamespace(plugin_registry=SimpleNamespace(data=data)))


def test_register_plugin_parsers_and_handlers_supports_flat_and_nested_shapes(monkeypatch) -> None:
    parser_registry = ParserRegistry()
    handler_registry = EventHandlerRegistry()

    async def tuple_handler(_event):  # type: ignore[no-untyped-def]
        return None

    async def colon_handler(_event):  # type: ignore[no-untyped-def]
        return None

    async def source_only_handler(_event):  # type: ignore[no-untyped-def]
        return None

    async def nested_handler(_event):  # type: ignore[no-untyped-def]
        return None

    def parser(payload):  # type: ignore[no-untyped-def]
        return payload

    monkeypatch.setattr(dispatch, "parser_registry", parser_registry)
    monkeypatch.setattr(dispatch, "handler_registry", handler_registry)

    dispatch.register_plugin_parsers_and_handlers(
        _make_app(
            {
                "source_parsers": {"plex": parser},
                "event_handlers": {
                    ("plex", "playbackstart"): tuple_handler,
                    "jellyfin:itemadded": colon_handler,
                    "emby": source_only_handler,
                    "sonarr": {"grabbed": nested_handler},
                },
            }
        )
    )

    assert parser_registry.get("plex") is parser
    assert handler_registry.get("plex", "playbackstart") is tuple_handler
    assert handler_registry.get("jellyfin", "itemadded") is colon_handler
    assert handler_registry.get("emby", "anything") is source_only_handler
    assert handler_registry.get("sonarr", "grabbed") is nested_handler


def test_normalize_handler_key_handles_supported_shapes() -> None:
    assert dispatch.normalize_handler_key(("emby", "librarynew")) == ("emby", "librarynew")
    assert dispatch.normalize_handler_key(["plex"]) == ("plex", "*")
    assert dispatch.normalize_handler_key("jellyfin:itemadded") == ("jellyfin", "itemadded")
    assert dispatch.normalize_handler_key("sonarr") == ("sonarr", "*")
    assert dispatch.normalize_handler_key(123) is None
