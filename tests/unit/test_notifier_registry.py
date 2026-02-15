from __future__ import annotations

from notifier.notifiers.registry import list_registered


def test_registry_contains_builtins():
    # Importing notifier_factory should import telegram notifier module
    # and register built-in channels.
    from notifier import notifier_factory  # noqa: F401

    regs = set(list_registered())
    assert "dummy" in regs
    assert "telegram" in regs
