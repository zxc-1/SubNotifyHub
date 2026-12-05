"""Manual sources attached to a subscription: lookup, the records an edit writes, and the public view."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext


@dataclass(frozen=True)
class _SourceEdit:
    owner: str
    subscription_id: str
    expected_revision: int | None
    source_id: str | None
    patch: dict
    action: str
    context: CommandContext


@dataclass(frozen=True)
class _DuplicateSource:
    source: dict


def _manual_source(sources: list[dict], source_id: str | None) -> tuple[dict | None, int | None]:
    if not source_id:
        return None, None
    for position, source in enumerate(sources):
        if source["source_id"] == source_id:
            return source, position
    raise MediaWorkflowError("NOT_FOUND", "subscription manual source was not found")


def _rechecked_source(old: dict, patch: dict) -> dict:
    """The same reference with only ``enabled`` changed; it has to be checked again."""
    return {
        **old,
        "enabled": patch.get("enabled", old["enabled"]),
        "revision": old["revision"] + 1,
        "validation_state": "unchecked",
        "checked_at_ms": None,
        "next_check_at_ms": None,
        "reason": None,
    }


def _new_source(edit: _SourceEdit, old: dict | None, kind: str, provider: str | None, reference: str, identity_hash: str) -> dict:
    return {
        "source_id": edit.source_id or uuid4().hex,
        "resource_kind": kind,
        "provider_id": provider,
        "secret_ref": reference,
        "enabled": edit.patch.get("enabled", old["enabled"] if old else True),
        "revision": old["revision"] + 1 if old else 1,
        "identity_hash": identity_hash,
        "masked_ref": f"{provider or kind} …{identity_hash[-8:]}",
        "validation_state": "unchecked",
        "checked_at_ms": None,
        "next_check_at_ms": None,
        "reason": None,
    }


def _allow_manual_source(source: dict, policy: dict, target_provider="pan115") -> bool:
    provider = source.get("provider_id")
    allowed = policy.get("source_providers")
    if source.get("resource_kind") == "magnet":
        return target_provider == "pan115"
    return bool(
        provider and (provider == target_provider or target_provider == "pan115" and policy.get("enable_rapid")) and (allowed is None or provider in allowed)
    )


def _public_source(source: dict) -> dict:
    from services.media_workflows.stores.events import timestamp

    public = {
        name: source.get(name) for name in ("source_id", "resource_kind", "provider_id", "enabled", "revision", "masked_ref", "validation_state", "reason")
    }
    public.update(checked_at=timestamp(source.get("checked_at_ms")), next_check_at=timestamp(source.get("next_check_at_ms")))
    return public
