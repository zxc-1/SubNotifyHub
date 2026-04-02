"""Backward-compatible shim.

.. deprecated::
    This module is deprecated. Use ``settings.all`` instead:
    ``from settings.all import Settings``

Settings was moved to the top-level :mod:`settings` package to avoid
core/api importing from the notifier layer.
"""

import warnings

from settings.all import Settings

warnings.warn(
    "notifier.settings is deprecated; use settings.all.Settings instead：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
    DeprecationWarning,
    stacklevel=2,
)


__all__ = ["Settings"]
