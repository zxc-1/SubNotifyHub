from __future__ import annotations

from core.exceptions.base import ValidationError

"""Built-in source parsers.

Only the Emby webhook parser ships by default. Other sources should be provided
by plugins.
"""

from typing import Any, Dict

from domain.events import SourceEvent

from .parser_registry import register


@register("emby")
def parse_emby(payload: Any) -> SourceEvent:
    if isinstance(payload, SourceEvent):
        # Ensure source name is set.
        if not payload.source:
            return payload.model_copy(update={"source": "emby"})
        return payload

    if not isinstance(payload, dict):
        raise ValidationError(f"emby parser expects dict payload, got {type(payload)!r}")

    # Emby webhook payload is already close to our envelope; keep raw as-is.
    # NOTE: SourceEvent.from_payload is schema-tolerant (casing/flattened fields).
    return SourceEvent.from_payload(payload, source="emby")
