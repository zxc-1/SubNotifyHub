from __future__ import annotations

"""Port for share->TMDB resolver persistence.

The share resolver lives in the *application* layer, but it needs persistence
for:
  - share_code -> tmdb mapping
  - learned title/series fingerprints
  - pending user pick tokens

To avoid a reverse dependency from ``application`` -> ``tg_bot`` (storage), we
expose this port and let bootstrap / tg_bot infra provide the concrete adapter.
"""
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


from typing import Any, Dict, List, Optional, Protocol


class ShareResolverRepo(Protocol):
    # Schema lifecycle
    def init_db(self) -> None: ...

    # Pending choice tokens
    def cleanup_pending(self, ttl_sec: int = 1800) -> None: ...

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
    ) -> str: ...

    # Share map
    def get_mapping(self, share_code: str): ...

    def upsert_mapping(self, **kwargs): ...

    # Learned title mapping
    def get_title_mapping(self, fp: str): ...

    def upsert_title_mapping(self, **kwargs): ...

    # Learned series mapping
    def get_series_mapping(self, sk: str): ...

    def upsert_series_mapping(self, **kwargs): ...


_REPO: ShareResolverRepo | None = None


def set_share_resolver_repo(repo: ShareResolverRepo | None) -> None:
    """Set the global share resolver repo adapter (process-wide).

    This should be called once during bootstrap.
    """

    global _REPO
    _REPO = repo


def get_share_resolver_repo_optional() -> Optional[ShareResolverRepo]:
    return _REPO


def get_share_resolver_repo() -> ShareResolverRepo:
    # Prefer a repo wired into the current AppContext (request/task scoped).
    try:
        from ports.app_context import get_ctx_optional

        ctx = get_ctx_optional()
        repo = getattr(ctx, "share_resolver_repo", None) if ctx is not None else None
        if repo is not None:
            return repo
    except Exception:
        biz.detail("⚠️ 获取 AppContext 时发生异常", exc_info=True)
        pass

    # Fallback to the legacy process-wide singleton.
    repo = _REPO
    if repo is None:
        raise RuntimeError(
            "ShareResolverRepo is not configured. "
            "Bootstrap must call tg_bot.infra.share_resolver_repo.register_default_share_resolver_repo() "
            "or ports.share_resolver_repo.set_share_resolver_repo(...)."
        )
    return repo
