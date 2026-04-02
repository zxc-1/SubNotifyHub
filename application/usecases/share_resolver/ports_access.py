from __future__ import annotations

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger_adapter
from ports.app_context import get_ctx_optional
from ports.share115 import Share115Gateway
from ports.tmdb_matcher import TmdbMatcher

from .port_registry import get_share115_gateway, get_tmdb_matcher

"""Access injected ports for share_resolver.

This module keeps share_resolver code dependency-light:
- Application code must NOT import integrations directly.
- Infrastructure is accessed via AppContext ports (injected during bootstrap).

Design goal:
- share_resolver should remain usable in unit tests / CLI even when no AppContext
  is bound. In that case the bootstrap-registered port registry provides the
  same adapters without importing integrations from application code.
"""


logger = get_biz_logger_adapter(__name__)


def tmdb() -> TmdbMatcher:
    ctx = get_ctx_optional()
    if ctx is not None:
        v = getattr(ctx, "tmdb_matcher", None)
        if v is not None:
            return v  # type: ignore[return-value]
    v = get_tmdb_matcher()
    if v is not None:
        if ctx is not None:
            try:
                ctx.tmdb_matcher = v
            except (AttributeError, TypeError) as e:
                logger.warn_once(
                    (
                        "⚠️ 非关键异常已忽略：TMDB匹配器注入失败（已忽略） - "
                        f"原因={type(e).__name__}。建议：请检查相关配置与网络连通性，"
                        "并查看日志字段中的原因后重试。"
                    )
                )
        return v
    raise ConfigurationError("tmdb_matcher is not available (bootstrap registry missing)")


def share115() -> Share115Gateway:
    ctx = get_ctx_optional()
    if ctx is not None:
        v = getattr(ctx, "share115_gateway", None)
        if v is not None:
            return v  # type: ignore[return-value]
    v = get_share115_gateway()
    if v is not None:
        if ctx is not None:
            try:
                ctx.share115_gateway = v
            except (AttributeError, TypeError) as e:
                logger.warn_once(
                    (
                        "⚠️ 非关键异常已忽略：115网关注入失败（已忽略） - "
                        f"原因={type(e).__name__}。建议：请检查相关配置与网络连通性，"
                        "并查看日志字段中的原因后重试。"
                    )
                )
        return v
    raise ConfigurationError("share115_gateway is not available (bootstrap registry missing)")
