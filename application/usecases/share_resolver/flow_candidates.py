from __future__ import annotations

from importlib import import_module
from typing import Any


def _flow_candidate_helpers_module():
    return import_module("application.usecases.share_resolver.flow_candidate_helpers")


async def resolve_candidate_flow(command: Any, state: Any, **kwargs: Any) -> dict[str, Any]:
    return await _flow_candidate_helpers_module().resolve_candidate_flow(command, state, **kwargs)


__all__ = ["resolve_candidate_flow"]
