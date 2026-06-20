from __future__ import annotations

from typing import Optional

from pydantic import Field, field_validator

from core.exceptions.base import ValidationError


class TmdbSettings:
    """TMDB related settings."""

    TMDB_SEARCH_FETCH_N: int = Field(default=40, ge=1, le=400)
    TMDB_SEARCH_MAX_PAGES: int = Field(default=5, ge=1, le=20)
    TMDB_ENABLE_DUAL_LANGUAGE_SEARCH: bool = True
    TMDB_SEARCH_CACHE_TTL: int = Field(default=900, ge=0)
    TMDB_DETAIL_CACHE_TTL: int = Field(default=86400, ge=0)
    TMDB_FIND_CACHE_TTL: int = Field(default=604800, ge=0)
    # Plan-3: keep external API stable under load. Recommended 4~8.
    TMDB_HTTP_CONCURRENCY: int = Field(default=8, ge=1, le=64)
    TMDB_NEGATIVE_CACHE_TTL: int = Field(default=180, ge=0, le=86400)
    TMDB_API_KEY: Optional[str] = None
    TMDB_LANGUAGE: str = "zh-CN"
    TMDB_REGION: str = "CN"
    TMDB_CACHE_TTL: int = 3600
    TMDB_CACHE_MAX_SIZE: int = 512
    TMDB_ENABLE_EXTERNAL_ID_FIND: bool = True
    TMDB_SAFE_EARLY_STOP: bool = True
    TMDB_ENABLE_EXTERNAL_ID_RECALL: bool = True
    TMDB_EXTERNAL_ID_RECALL_TIMEOUT_SEC: float = Field(default=6.0, ge=0.1, le=60.0)
    TMDB_EXTERNAL_ID_RECALL_PROVIDERS: str = "imdb_suggest,douban_suggest"
    TMDB_ENABLE_GUESSIT: bool = True
    TMDB_TV_YEAR_FALLBACK: bool = True
    # When TMDB detail has empty backdrop_path, optionally fallback to images.backdrops (requires append_to_response=images).
    TMDB_BACKDROP_FROM_IMAGES_ENABLED: bool = True
    TMDB_CN_TAG_CLEANUP_MODE: str = "conservative"
    TMDB_USE_OPENCC: bool = True
    TMDB_ALIAS_ENRICH_CONCURRENCY: int = Field(default=4, ge=1, le=10)

    @field_validator("TMDB_CN_TAG_CLEANUP_MODE")
    @classmethod
    def _validate_cn_tag_cleanup_mode(cls, v: str) -> str:
        raw = (v or "").strip().lower()
        if raw not in {"conservative", "aggressive", "off"}:
            raise ValidationError("TMDB_CN_TAG_CLEANUP_MODE 仅支持 conservative / aggressive / off")
        return raw


__all__ = ["TmdbSettings"]
