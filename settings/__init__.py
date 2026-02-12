from __future__ import annotations

"""Application settings package.

This package exists to avoid cross-layer dependency inversions.

Historically, Settings lived under ``notifier.settings`` which caused modules
in ``core`` and ``api`` to import from the notifier layer.

Canonical locations:
  - :class:`settings.all.Settings`
  - :func:`settings.runtime.get_settings`
"""

from .all import Settings  # noqa: F401
from .runtime import (
    get_settings,
    get_settings_optional,
    bind_settings,
    reset_settings,
    reload_settings,
    set_settings,
)  # noqa: F401
