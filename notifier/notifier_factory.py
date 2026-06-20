from __future__ import annotations

from typing import Optional

from core.exceptions.base import ValidationError
from core.task_registry import TaskRegistry

from .notifiers.aggregator import AggregatingNotifier
from .notifiers.base import DummyNotifier, Notifier
from .notifiers.composite import CompositeNotifier
from .notifiers.registry import (
    NotifierRegistry,
    default_registry,
    register_builtins,
)

# Register built-in channels at import time.
# Tests expect that importing notifier_factory is sufficient to make built-ins
# (e.g. "telegram") available in the default registry.
register_builtins(default_registry)


def _settings_bool(value: object, *, default: bool = False) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


def _settings_float(value: object, *, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _parse_notifier_types(settings) -> list[str]:
    raw = getattr(settings, "NOTIFIER_TYPES", "") or ""
    s = str(raw).strip()
    if not s:
        return []
    out: list[str] = []
    for part in s.split(","):
        k = str(part or "").strip().lower()
        if k:
            out.append(k)
    # De-dup while preserving order
    seen = set()
    uniq: list[str] = []
    for k in out:
        if k in seen:
            continue
        seen.add(k)
        uniq.append(k)
    return uniq


def build_base_notifier(settings, *, registry: NotifierRegistry | None = None) -> Notifier:
    """Build the leaf (or composite) notifier based on settings.

    Backward compatible:
      - NOTIFIER_TYPES empty: Telegram (or Dummy when DRY_RUN)
      - NOTIFIER_TYPES set: build composite from registry
    """
    reg = registry or default_registry
    # Ensure built-in channels are registered without relying on random import order.
    register_builtins(reg)

    if _settings_bool(getattr(settings, "NOTIFIER_DRY_RUN", False), default=False):
        return DummyNotifier()

    types = _parse_notifier_types(settings)
    if not types:
        # Default channel (backward compatible): telegram
        return reg.create("telegram", settings)

    # Build composite from registry
    strict = getattr(settings, "NOTIFIER_STRICT", None)
    if strict is None:
        strict = getattr(settings, "CONFIG_STRICT", True)
    strict = _settings_bool(strict, default=True)

    leaves: list[Notifier] = []
    for t in types:
        if strict and not reg.is_registered(t):
            raise ValidationError(f"NOTIFIER_TYPES contains unknown notifier '{t}'. available={','.join(reg.list_registered())}")
        leaves.append(reg.create(t, settings))

    if len(leaves) == 1:
        return leaves[0]
    return CompositeNotifier(
        leaves,
        parallel=_settings_bool(getattr(settings, "NOTIFIER_SEND_PARALLEL", False), default=False),
        require_all=_settings_bool(getattr(settings, "NOTIFIER_SEND_REQUIRE_ALL", True), default=True),
        timeout_sec=_settings_float(getattr(settings, "NOTIFIER_CHANNEL_TIMEOUT_SEC", 15.0) or 0.0, default=15.0),
    )


def build_notifier(
    settings,
    downstream: Optional[Notifier] = None,
    task_registry: TaskRegistry | None = None,
    *,
    registry: NotifierRegistry | None = None,
) -> Notifier:
    """Build full notifier chain.

    If *downstream* is provided, it will be used as the base notifier (e.g. HookedNotifier).
    """
    base = downstream or build_base_notifier(settings, registry=registry)
    window = _settings_float(getattr(settings, "NOTIFIER_AGGREGATE_WINDOW", 0.0) or 0.0, default=0.0)
    if window > 0:
        return AggregatingNotifier(base, task_registry=task_registry)
    return base
