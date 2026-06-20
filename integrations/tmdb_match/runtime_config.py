from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

TmdbApiUrlBuilder = Callable[[str], str]


def _default_tmdb_api_url_builder(path: str) -> str:
    normalized = str(path or "")
    if normalized and not normalized.startswith("/"):
        normalized = "/" + normalized
    return f"https://api.themoviedb.org/3{normalized}"


@dataclass(frozen=True)
class TmdbMatchRuntimeConfig:
    build_api_url: TmdbApiUrlBuilder = _default_tmdb_api_url_builder
    timeout_s: float = 8.0
    retry_max_attempts: int = 3
    retry_backoff: tuple[float, float] = (0.0, 1.0)


_runtime_config = TmdbMatchRuntimeConfig()


def _normalize_retry_backoff(value: tuple[float, float] | None) -> tuple[float, float]:
    if value is None:
        return _runtime_config.retry_backoff
    try:
        if len(value) < 2:
            return _runtime_config.retry_backoff
        return (float(value[0]), float(value[1]))
    except (TypeError, ValueError, IndexError):
        return _runtime_config.retry_backoff


def _positive_float(value: float | None, default: float) -> float:
    try:
        parsed = float(default if value is None else value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _min_int(value: int | None, default: int, minimum: int) -> int:
    try:
        parsed = int(default if value is None else value)
    except (TypeError, ValueError):
        return default
    return max(minimum, parsed)


def configure_tmdb_match_runtime(
    *,
    build_api_url: TmdbApiUrlBuilder | None = None,
    timeout_s: float | None = None,
    retry_max_attempts: int | None = None,
    retry_backoff: tuple[float, float] | None = None,
) -> None:
    global _runtime_config
    _runtime_config = TmdbMatchRuntimeConfig(
        build_api_url=build_api_url or _runtime_config.build_api_url,
        timeout_s=_positive_float(timeout_s, _runtime_config.timeout_s),
        retry_max_attempts=_min_int(retry_max_attempts, _runtime_config.retry_max_attempts, 1),
        retry_backoff=_normalize_retry_backoff(retry_backoff),
    )


def get_tmdb_match_runtime() -> TmdbMatchRuntimeConfig:
    return _runtime_config
