from __future__ import annotations

import importlib
import sys
import warnings

import pytest


def _fresh_import(module_name: str):
    if module_name in sys.modules:
        del sys.modules[module_name]
    return importlib.import_module(module_name)


@pytest.mark.parametrize(
    ("module_name", "warning_fragment"),
    [
        ("forward_bridge.subscriptions", "forward_bridge.subscriptions is a compatibility re-export surface"),
        ("forward_bridge.subscriptions_core", "forward_bridge.subscriptions_core is a compatibility facade"),
    ],
)
def test_forward_bridge_subscription_facades_emit_debug_import_warning(
    monkeypatch: pytest.MonkeyPatch,
    module_name: str,
    warning_fragment: str,
) -> None:
    monkeypatch.setenv("EMBY_NOTIFIER_DEBUG_IMPORTS", "1")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)
        _fresh_import(module_name)

    messages = [str(item.message) for item in caught if issubclass(item.category, DeprecationWarning)]
    assert any(warning_fragment in message for message in messages)


def test_subscriptions_facade_re_exports_stable_entrypoints() -> None:
    facade = _fresh_import("forward_bridge.subscriptions")
    api = importlib.import_module("forward_bridge.subscription_api")
    tasks = importlib.import_module("forward_bridge.subscriptions_tasks")

    assert facade.build_subscribe_payload is api.build_payload
    assert facade.ensure_mediahelp_subscription is api.ensure_mediahelp_subscription
    assert facade.ensure_mediahelp_subscription_from_payload is api.ensure_mediahelp_subscription_from_payload
    assert facade.create_mediahelp_sub_task is tasks.create_mediahelp_sub_task
    assert facade.unsubscribe_with_season is tasks.unsubscribe_with_season
