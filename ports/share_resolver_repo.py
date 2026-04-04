"""Port for share->TMDB resolver persistence.

The share resolver lives in the *application* layer, but it needs persistence
for:
  - share_code -> tmdb mapping
  - learned title/series fingerprints
  - pending user pick tokens

To avoid a reverse dependency from ``application`` -> ``tg_bot`` (storage), we
expose this port and let bootstrap / tg_bot infra provide the concrete adapter.
"""

from __future__ import annotations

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
    def get_mapping(self, share_code: str) -> Optional[Dict[str, Any]]: ...

    def upsert_mapping(self, **kwargs: Any) -> None: ...

    # Learned title mapping
    def get_title_mapping(self, fp: str) -> Optional[Dict[str, Any]]: ...

    def upsert_title_mapping(self, **kwargs: Any) -> None: ...

    # Learned series mapping
    def get_series_mapping(self, sk: str) -> Optional[Dict[str, Any]]: ...

    def upsert_series_mapping(self, **kwargs: Any) -> None: ...


def get_share_resolver_repo() -> ShareResolverRepo:
    """Get the share resolver repo from the current AppContext.

    Fail-fast by design:
      - If AppContext is missing, or the repo is not wired, raise RuntimeError.

    This avoids the historical "ghost fallback" where a hidden global `_REPO`
    masked missing dependency injection.
    """

    from ports.app_context import get_ctx_optional

    ctx = get_ctx_optional()
    repo = getattr(ctx, "share_resolver_repo", None) if ctx is not None else None
    if repo is None:
        raise RuntimeError(
            "ShareResolverRepo is not available in AppContext. "
            "Ensure bootstrap wires `share_resolver_repo` into AppContext, "
            "and the call-chain binds context (ports.app_context.bind_ctx/expose_ctx)."
        )
    return repo
