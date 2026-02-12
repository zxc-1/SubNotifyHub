from __future__ import annotations

"""Backward-compatible shim.

.. deprecated::
    This module is deprecated. Use ``settings.all`` instead:
    ``from settings.all import Settings``

The canonical Settings model now lives at :mod:`settings.all`.
"""

import warnings

warnings.warn(
    "notifier.settings.all is deprecated; "
    "use settings.all instead",
    DeprecationWarning,
    stacklevel=2,
)

from settings.all import *  # noqa: F403
