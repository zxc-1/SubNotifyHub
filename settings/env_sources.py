"""Helpers to detect whether a Settings key is overridden.

Why this exists
--------------
Most callers should *not* care whether a value came from DEFAULT vs ENV/.env.
However a few legacy helpers (e.g. get_timeout(..., default=...)) provide a
"call-site default" that should only apply when there is *no* config override.

We therefore need a tiny predicate that checks both:
  - process ENV (os.environ)
  - the single supported dotenv file (/data/.env)

Note: We do NOT parse values here (pydantic-settings does that). We only check
presence of non-empty strings.
"""

from __future__ import annotations

import os
from typing import Dict, Optional

from core.logging import get_biz_logger
from core.runtime_env import get_env_path

biz = get_biz_logger(__name__)

_DOTENV_CACHE: Optional[Dict[str, str]] = None
_DOTENV_CACHE_PATH: Optional[str] = None


def invalidate_dotenv_cache() -> None:
    """Invalidate cached dotenv content (called on settings reload)."""

    global _DOTENV_CACHE, _DOTENV_CACHE_PATH
    _DOTENV_CACHE = None
    _DOTENV_CACHE_PATH = None


def _load_dotenv_once() -> Dict[str, str]:
    global _DOTENV_CACHE, _DOTENV_CACHE_PATH

    path = None
    try:
        from core.storage.fs import load_env_file

        path = get_env_path()
        cache_key = str(path)
        if _DOTENV_CACHE is not None and _DOTENV_CACHE_PATH == cache_key:
            return _DOTENV_CACHE

        _DOTENV_CACHE = load_env_file(path)
        _DOTENV_CACHE_PATH = cache_key
    except Exception:
        # Dotenv file is optional. Fail quietly.
        biz.warn_once("⚠️ 非关键异常已忽略：dotenv 读取失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
        _DOTENV_CACHE = {}
        _DOTENV_CACHE_PATH = str(path) if path is not None else None
    return _DOTENV_CACHE


def has_override(key: str) -> bool:
    """Return True if `key` is set in ENV or .env with a non-empty value.

    This matches `env_ignore_empty=True` in Settings config.
    """

    k = str(key or "").strip()
    if not k:
        return False

    v = os.environ.get(k)
    if v is not None and str(v).strip() != "":
        return True

    dotenv = _load_dotenv_once()
    dv = dotenv.get(k)
    if dv is not None and str(dv).strip() != "":
        return True

    return False
