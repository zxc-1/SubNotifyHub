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


_CONFIG = TmdbMatchRuntimeConfig()


def configure_tmdb_match_runtime(
    *,
    build_api_url: TmdbApiUrlBuilder | None = None,
    timeout_s: float | None = None,
    retry_max_attempts: int | None = None,
    retry_backoff: tuple[float, float] | None = None,
) -> None:
    global _CONFIG
    _CONFIG = TmdbMatchRuntimeConfig(
        build_api_url=build_api_url or _CONFIG.build_api_url,
        timeout_s=float(timeout_s if timeout_s is not None else _CONFIG.timeout_s),
        retry_max_attempts=int(retry_max_attempts if retry_max_attempts is not None else _CONFIG.retry_max_attempts),
        retry_backoff=tuple(retry_backoff if retry_backoff is not None else _CONFIG.retry_backoff),
    )


def get_tmdb_match_runtime() -> TmdbMatchRuntimeConfig:
    return _CONFIG
