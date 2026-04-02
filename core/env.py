"""Backwards-compatible env parsing helpers.

.. deprecated::
    This module is deprecated. Use :mod:`core.env_utils` instead.

Historically the project had multiple implementations of env parsing helpers.
The canonical implementation now lives in :mod:`core.env_utils`.

This module remains as a thin wrapper to avoid breaking older imports.
"""

from __future__ import annotations

import warnings

from core.env_utils import env_bool, env_float, env_int, env_str  # noqa: F401, E402

warnings.warn(
    "core.env is deprecated; use core.env_utils instead：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
    DeprecationWarning,
    stacklevel=2,
)

# Re-export all functions from env_utils for backwards compatibility

__all__ = ["env_int", "env_float", "env_bool", "env_str"]
