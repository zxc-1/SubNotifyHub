"""Share TMDB resolver orchestration."""

from __future__ import annotations

from functools import partial
from typing import Any

from core.logging import get_biz_logger, get_biz_logger_adapter, get_trace_id

from .cache import resolve_from_caches_initial, resolve_from_caches_with_sig
from .decision_rules import decide_best_candidate
from .flow_candidate_helpers import resolve_candidate_flow
from .flow_explicit import resolve_explicit_flow
from .flow_finalize import finalize_share_resolution
from .flow_prepare import prepare_share_resolution
from .flow_types import ResolveShareCommand, ResolveShareState
from .gateways import tmdb_detail_safe
from .hints.hints_core import build_hint_pack
from .persist import finalize
from .ports_access import share115, tmdb
from .pre_resolve import pre_resolve_from_names_and_caches
from .repo import cleanup_pending, get_mapping, init_db, upsert_mapping
from .snapshot_scan_flow import fetch_share_evidence
from .tmdb_candidate_flow import build_candidate_sets

logger = get_biz_logger_adapter(__name__)
biz = get_biz_logger(__name__)


async def _resolve_tmdb_for_share(
    *,
    chat_id: int,
    user_id: int,
    share_url: str,
    hint_text: str | None = None,
    hint_text_raw: str | None = None,
    season_hint: int | None = None,
    explicit_tmdb_id: int | None = None,
) -> dict[str, Any]:
    command = ResolveShareCommand(
        chat_id=chat_id,
        user_id=user_id,
        share_url=share_url,
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=season_hint,
        explicit_tmdb_id=explicit_tmdb_id,
    )
    state = ResolveShareState(trace_id=str(get_trace_id() or ""))

    branch_result = await prepare_share_resolution(
        command,
        state,
        init_db_func=init_db,
        cleanup_pending_func=cleanup_pending,
        get_mapping_func=get_mapping,
        share115_factory=share115,
        tmdb_factory=tmdb,
        biz=biz,
        logger=logger,
    )
    if branch_result is None:
        if command.explicit_tmdb_id:
            branch_result = await resolve_explicit_flow(
                command,
                state,
                tmdb_detail_safe_func=tmdb_detail_safe,
                fetch_share_evidence_func=fetch_share_evidence,
                biz=biz,
                logger=logger,
            )
        else:
            branch_result = await resolve_candidate_flow(
                command,
                state,
                resolve_from_caches_initial_func=resolve_from_caches_initial,
                resolve_from_caches_with_sig_func=resolve_from_caches_with_sig,
                fetch_share_evidence_func=fetch_share_evidence,
                build_hint_pack_func=build_hint_pack,
                pre_resolve_func=pre_resolve_from_names_and_caches,
                build_candidate_sets_func=partial(build_candidate_sets, tmdb_factory=tmdb),
                decide_best_candidate_func=decide_best_candidate,
                upsert_mapping_func=upsert_mapping,
                biz=biz,
                logger=logger,
            )

    return await finalize_share_resolution(
        command,
        state,
        branch_result=branch_result,
        finalize_func=finalize,
        upsert_mapping_func=upsert_mapping,
        biz=biz,
    )


__all__ = ["_resolve_tmdb_for_share"]
