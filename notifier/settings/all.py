"""Backward-compatible shim.

.. deprecated::
    This module is deprecated. Use ``settings.all`` instead:
    ``from settings.all import Settings``

The canonical Settings model now lives at :mod:`settings.all`.
"""

from __future__ import annotations

import warnings

from settings.all import *  # noqa: F403

warnings.warn(
    "notifier.settings.all is deprecated; use settings.all instead",
    DeprecationWarning,
    stacklevel=2,
)
