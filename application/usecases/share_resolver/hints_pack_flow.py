from __future__ import annotations

from importlib import import_module
from typing import Any

from .flow_types import (
    HintPackState,
    build_hint_pack_result_payload,
    hint_pack_state_from_payload,
)


def _hints_core_module():
    return import_module("application.usecases.share_resolver.hints.hints_core")


_SHARED_HINT_PACK_BUILDER = None


def _state_from_payload(payload: dict[str, Any]) -> HintPackState:
    return hint_pack_state_from_payload(payload)


def _build_hint_pack_payload(
    *,
    share_url: str,
    hint_text: str | None,
    hint_text_raw: str | None = None,
    season_hint: int | None,
    best: dict[str, Any] | None,
    evidence_temp_unavailable: bool = False,
    evidence_weak: bool = False,
) -> dict[str, Any]:
    builder = _SHARED_HINT_PACK_BUILDER or vars(_hints_core_module())["build_hint_pack_payload"]
    return builder(
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        best=best,
        evidence_temp_unavailable=evidence_temp_unavailable,
        evidence_weak=evidence_weak,
    )


def build_hint_pack(**kwargs):
    payload = _build_hint_pack_payload(**kwargs)
    return build_hint_pack_result_payload(**payload)


__all__ = ["build_hint_pack"]
