"""Integration module for TMDB recognition optimization.

.. deprecated:: 1.7.0
    This module is deprecated. Use `tmdb_lookup.py` directly instead.
    All functions from this module are re-exported from `tmdb_lookup.py`.

This module provides the main entry point for the optimized TMDB recognition
pipeline, integrating all new components:
- Evidence level management
- Stage strategy optimization
- Alias matching
- Episode scoring
- Consensus scoring
- Auto-pick decision
- Cache validation
- Retry mechanism
- Observability

Requirement Coverage: All requirements (1-20)
"""

from __future__ import annotations

import warnings
from importlib import import_module
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger_adapter

# Emit deprecation warning on import
warnings.warn(
    "integration.py is deprecated. Use tmdb_lookup.py directly instead.：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
    DeprecationWarning,
    stacklevel=2,
)


# Re-export from tmdb_lookup.py for backward compatibility

logger = get_biz_logger_adapter(__name__)


def _integration_support_module():
    return import_module("application.usecases.share_resolver.integration_support")


# =============================================================================
# Content Detection Functions (Requirement 11)
# =============================================================================


def detect_multi_season_markers(
    share_title: str,
    filename: str,
    video_samples: List[str],
) -> Dict[str, Any]:
    """Compatibility wrapper around canonical integration support."""
    return _integration_support_module().detect_multi_season_markers(
        share_title=share_title,
        filename=filename,
        video_samples=video_samples,
    )


def detect_mixed_content(
    share_title: str,
    filename: str,
    video_samples: List[str],
) -> Dict[str, Any]:
    """Compatibility wrapper around canonical integration support."""
    return _integration_support_module().detect_mixed_content(
        share_title=share_title,
        filename=filename,
        video_samples=video_samples,
    )


def detect_part_markers(
    share_title: str,
    filename: str,
) -> Dict[str, Any]:
    """Compatibility wrapper around canonical integration support."""
    return _integration_support_module().detect_part_markers(share_title, filename)


# =============================================================================
# Main Integration Function
# =============================================================================


async def resolve_share_to_tmdb_optimized(
    *,
    share_code: str,
    receive_code: str,
    hint_pack: Dict[str, Any],
    cached_strong: Optional[Dict[str, Any]] = None,
    cached_weak: Optional[Dict[str, Any]] = None,
    file_sig: Optional[str] = None,
    debug_mode: bool = False,
) -> Dict[str, Any]:
    """Compatibility wrapper around the canonical integration support module."""
    return await _integration_support_module().resolve_share_to_tmdb_optimized(
        share_code=share_code,
        receive_code=receive_code,
        hint_pack=hint_pack,
        cached_strong=cached_strong,
        cached_weak=cached_weak,
        file_sig=file_sig,
        debug_mode=debug_mode,
    )
