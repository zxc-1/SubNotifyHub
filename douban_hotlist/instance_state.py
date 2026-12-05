"""Per-endpoint views over the existing hotlist state and legacy permit evidence."""

from __future__ import annotations

import json

from application.usecases.subscription_entrypoints import native_selected, native_status
from forward_bridge.mediahelp_instance import mediahelp_instance_key

LEGACY_INSTANCE = mediahelp_instance_key("")


def subscription_instance_key() -> str:
    return (native_status()["backend_instance_id"] or "native:unavailable") if native_selected() else mediahelp_instance_key()


def decode_permits(reason):
    try:
        evidence = json.loads(reason)
    except (ValueError, TypeError):
        return None
    return evidence if isinstance(evidence, dict) and evidence.get("hotlist_create_permits_version") == 1 else None


def legacy_pending_attempts(row):
    if isinstance(row.get("instance_attempts"), dict):
        return int(row.get("legacy_create_attempts") or 0)
    return int(row.get("create_attempts") or 0)


def pending_attempts(row, instance=None):
    counts = row.get("instance_attempts") or {}
    instance = instance or subscription_instance_key()
    legacy = 0 if instance.startswith("native:") else legacy_pending_attempts(row)
    return legacy + int(counts.get(instance) or 0)


def permit_attempts(evidence, instance=None):
    instance = instance or subscription_instance_key()
    native = instance.startswith("native:")
    if "instances" not in evidence:
        return 0 if native else int(evidence.get("create_attempts") or 0)
    state = evidence["instances"].get(instance) or {}
    return (0 if native else int(evidence.get("legacy_create_attempts") or 0)) + int(state.get("create_attempts") or 0)


def shared_success(state, instance=None):
    instance = instance or subscription_instance_key()
    evidence = decode_permits(state.get("last_reason"))
    if evidence and "instances" in evidence:
        scoped = evidence["instances"].get(instance) or {}
        return bool(scoped.get("last_ok") or (instance == LEGACY_INSTANCE and evidence.get("legacy_last_ok")))
    return instance == LEGACY_INSTANCE and bool(state.get("last_ok"))


def project_auto_state(state):
    """Keep public lookup keys stable while excluding another endpoint's history."""
    instance = subscription_instance_key()
    state = {**state, "instance_key": instance}
    evidence = decode_permits(state.get("last_reason"))
    scoped = (evidence.get("instances") or {}).get(instance) if evidence else None
    if scoped is not None:
        legacy_diagnostics = int(evidence.get("legacy_attempt_count") or 0) if instance == LEGACY_INSTANCE else 0
        return {
            **state,
            "last_ok": shared_success(state, instance),
            "attempt_count": int(scoped.get("attempt_count", scoped.get("create_attempts") or 0)) + legacy_diagnostics,
            "last_try_ts": scoped.get("last_try_ts"),
            "next_retry_ts": scoped.get("next_retry_ts"),
        }
    if instance == LEGACY_INSTANCE:
        return {**state, "last_ok": shared_success(state, instance)}
    return {**state, "last_ok": False, "attempt_count": 0, "last_reason": "mediahelp_failed:instance_unverified", "last_try_ts": None, "next_retry_ts": None}
