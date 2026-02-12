from __future__ import annotations

"""tg_bot storage adapter for share resolver persistence.

This module is *infrastructure*:
  - it depends on tg_bot.storage (SQLite)
  - it registers the adapter into the share resolver port

It exists to eliminate the reverse dependency from application -> tg_bot.
"""

import logging
from core.logging import get_biz_logger
from typing import Any, Dict, List

from ports.share_resolver_repo import ShareResolverRepo, get_share_resolver_repo_optional, set_share_resolver_repo

biz = get_biz_logger(__name__)


class TgBotStorageShareResolverRepo(ShareResolverRepo):
    def __init__(self) -> None:
        # Lazy import to keep import graphs shallow.
        from tg_bot import storage as _storage

        self._s = _storage

    def init_db(self) -> None:
        self._s.init_db()

    def cleanup_pending(self, ttl_sec: int = 1800) -> None:
        self._s.cleanup_pending(int(ttl_sec))

    def create_pending_choice(
        self,
        *,
        chat_id: int,
        user_id: int,
        share_url: str,
        share_host: str | None = None,
        share_code: str | None,
        receive_code: str | None,
        season: int | None,
        evidence_title: str | None,
        evidence_year: int | None,
        evidence_media_type: str | None,
        file_sig: str | None = None,
        candidates: List[Dict[str, Any]],
    ) -> str:
        return self._s.create_pending_choice(
            chat_id=int(chat_id),
            user_id=int(user_id),
            share_url=str(share_url or ""),
            share_host=(str(share_host) if share_host is not None else None),
            share_code=(str(share_code) if share_code is not None else None),
            receive_code=(str(receive_code) if receive_code is not None else None),
            season=(int(season) if season is not None else None),
            evidence_title=(str(evidence_title) if evidence_title is not None else None),
            evidence_year=(int(evidence_year) if evidence_year is not None else None),
            evidence_media_type=(str(evidence_media_type) if evidence_media_type is not None else None),
            file_sig=(str(file_sig) if file_sig else None),
            candidates=list(candidates or []),
        )

    def get_mapping(self, share_code: str):
        return self._s.get_mapping(share_code)

    def upsert_mapping(self, **kwargs):
        return self._s.upsert_mapping(**kwargs)

    def get_title_mapping(self, fp: str):
        return self._s.get_title_mapping(fp)

    def upsert_title_mapping(self, **kwargs):
        return self._s.upsert_title_mapping(**kwargs)

    def get_series_mapping(self, sk: str):
        return self._s.get_series_mapping(sk)

    def upsert_series_mapping(self, **kwargs):
        return self._s.upsert_series_mapping(**kwargs)


def register_default_share_resolver_repo(*, force: bool = False) -> ShareResolverRepo:
    """Register default adapter if none is configured (idempotent)."""

    existing = get_share_resolver_repo_optional()
    if existing is not None and not force:
        return existing

    repo = TgBotStorageShareResolverRepo()
    set_share_resolver_repo(repo)
    biz.detail(
        "ℹ️ 分享解析器仓库已注册：使用 Telegram 机器人存储作为持久化后端。"
        "影响：分享链接的 TMDB 映射将保存到本地数据库",
        类型=type(repo).__name__,
    )
    return repo
