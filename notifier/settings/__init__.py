"""Backward-compatible shim.

.. deprecated::
    This module is deprecated. Use ``settings.all`` instead:
    ``from settings.all import Settings``

Settings was moved to the top-level :mod:`settings` package to avoid
core/api importing from the notifier layer.
"""

import warnings

warnings.warn(
    "notifier.settings is deprecated; "
    "use settings.all.Settings instead",
    DeprecationWarning,
    stacklevel=2,
)

from settings.all import Settings

__all__ = ["Settings"]
