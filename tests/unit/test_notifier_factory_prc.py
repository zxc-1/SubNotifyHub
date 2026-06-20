from __future__ import annotations

from types import SimpleNamespace

from domain.models import NotificationContent
from notifier.notifier_factory import build_base_notifier, build_notifier
from notifier.notifiers.aggregator import AggregatingNotifier
from notifier.notifiers.base import DummyNotifier, Notifier
from notifier.notifiers.composite import CompositeNotifier
from notifier.notifiers.registry import NotifierRegistry


class _NoopNotifier(Notifier):
    async def send(self, content: NotificationContent) -> None:
        return None


def _registry() -> NotifierRegistry:
    registry = NotifierRegistry()
    registry.register("alpha")(_NoopNotifier)
    registry.register("beta")(_NoopNotifier)
    return registry


def test_build_base_notifier_parses_string_false_composite_flags() -> None:
    settings = SimpleNamespace(
        NOTIFIER_DRY_RUN=False,
        NOTIFIER_TYPES="alpha,beta",
        CONFIG_STRICT=True,
        NOTIFIER_SEND_PARALLEL="false",
        NOTIFIER_SEND_REQUIRE_ALL="0",
        NOTIFIER_CHANNEL_TIMEOUT_SEC=1,
    )

    notifier = build_base_notifier(settings, registry=_registry())

    assert isinstance(notifier, CompositeNotifier)
    assert notifier._parallel is False
    assert notifier._require_all is False


def test_build_base_notifier_parses_string_false_dry_run_flag() -> None:
    settings = SimpleNamespace(
        NOTIFIER_DRY_RUN="false",
        NOTIFIER_TYPES="alpha",
        CONFIG_STRICT=True,
        NOTIFIER_CHANNEL_TIMEOUT_SEC=1,
    )

    notifier = build_base_notifier(settings, registry=_registry())

    assert isinstance(notifier, _NoopNotifier)
    assert not isinstance(notifier, DummyNotifier)


def test_build_base_notifier_parses_string_false_config_strict() -> None:
    class _PermissiveRegistry:
        def is_registered(self, name: str) -> bool:
            return False

        def list_registered(self) -> list[str]:
            return []

        def create(self, name: str, settings) -> Notifier:
            return _NoopNotifier()

    settings = SimpleNamespace(
        NOTIFIER_DRY_RUN=False,
        NOTIFIER_TYPES="dynamic",
        NOTIFIER_STRICT=None,
        CONFIG_STRICT="false",
        NOTIFIER_CHANNEL_TIMEOUT_SEC=1,
    )

    notifier = build_base_notifier(settings, registry=_PermissiveRegistry())  # type: ignore[arg-type]

    assert isinstance(notifier, _NoopNotifier)


def test_build_base_notifier_parses_string_false_notifier_strict() -> None:
    class _PermissiveRegistry:
        def is_registered(self, name: str) -> bool:
            return False

        def list_registered(self) -> list[str]:
            return []

        def create(self, name: str, settings) -> Notifier:
            return _NoopNotifier()

    settings = SimpleNamespace(
        NOTIFIER_DRY_RUN=False,
        NOTIFIER_TYPES="dynamic",
        NOTIFIER_STRICT="false",
        CONFIG_STRICT=True,
        NOTIFIER_CHANNEL_TIMEOUT_SEC=1,
    )

    notifier = build_base_notifier(settings, registry=_PermissiveRegistry())  # type: ignore[arg-type]

    assert isinstance(notifier, _NoopNotifier)


def test_build_base_notifier_survives_invalid_channel_timeout() -> None:
    settings = SimpleNamespace(
        NOTIFIER_DRY_RUN=False,
        NOTIFIER_TYPES="alpha,beta",
        CONFIG_STRICT=True,
        NOTIFIER_SEND_PARALLEL=False,
        NOTIFIER_SEND_REQUIRE_ALL=True,
        NOTIFIER_CHANNEL_TIMEOUT_SEC="oops",
    )

    notifier = build_base_notifier(settings, registry=_registry())

    assert isinstance(notifier, CompositeNotifier)
    assert notifier._timeout_sec == 15.0


def test_build_notifier_survives_invalid_aggregate_window() -> None:
    settings = SimpleNamespace(NOTIFIER_AGGREGATE_WINDOW="oops")
    base = _NoopNotifier()

    notifier = build_notifier(settings, downstream=base)

    assert notifier is base
    assert not isinstance(notifier, AggregatingNotifier)
