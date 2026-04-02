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
    "notifier.settings.all is deprecated; use settings.all instead：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
    DeprecationWarning,
    stacklevel=2,
)
