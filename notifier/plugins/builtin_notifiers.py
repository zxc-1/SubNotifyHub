"""Built-in notifier channel registrations.

This module is loaded via core.plugin_loader (Settings.PLUGINS) so notifier channels
use the same plugin mechanism as routers/services.

It contributes:
- registry.data['notifiers']: mapping of notifier_name -> Notifier class
"""

from __future__ import annotations

from typing import Any

# Plugin API version gate (see core.plugins.api.PLUGIN_API_VERSION)
PLUGIN_API_VERSION = 1

PLUGIN_INFO = {
    "name": "Built-in Notifiers",
    "version": "1",
    "description": "Registers built-in notifier channels into PluginRegistry.",
}


def register(registry, *, app=None, settings: Any | None = None, **_: Any) -> None:
    # Lazy imports to keep plugin import cheap.
    from notifier.telegram.telegram_notifier import TelegramNotifier

    notifiers = registry.data.setdefault("notifiers", {})
    if isinstance(notifiers, dict):
        notifiers.setdefault("telegram", TelegramNotifier)
