from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import Any, cast

from .flow_types import (
    build_candidate_build_context_payload,
    build_tmdb_candidate_payload,
    candidate_build_context_from_payload,
)


def _tmdb_lookup_flow_module():
    return import_module("application.usecases.share_resolver.tmdb_lookup_flow")


def _ports_access_module():
    return import_module("application.usecases.share_resolver.ports_access")


async def build_candidate_sets(**kwargs):
    lookup_flow = cast(Any, _tmdb_lookup_flow_module())
    tmdb_factory = kwargs.pop("tmdb_factory", None) or _ports_access_module().tmdb
    lookup_flow.tmdb = tmdb_factory
    context_payload = build_candidate_build_context_payload(
        q_title=kwargs.get("q_title"),
        q_year=kwargs.get("q_year"),
        force_mt=kwargs.get("force_mt"),
        season_hint_eff=kwargs.get("season_hint_eff"),
    )
    context = candidate_build_context_from_payload(context_payload)
    if isinstance(lookup_flow, ModuleType):
        payload = await lookup_flow.build_candidate_sets_flow(**kwargs, tmdb_factory=tmdb_factory)
    else:
        payload = await lookup_flow.build_candidate_sets_flow(**kwargs)
    if isinstance(payload, dict):
        payload = build_tmdb_candidate_payload(**payload)
        payload.setdefault("_candidate_context", context)
    return payload


__all__ = ["build_candidate_sets"]
