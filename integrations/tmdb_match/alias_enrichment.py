"""Alias enrichment for TMDB candidate scoring.

This module handles fetching and scoring alternative titles/translations
from TMDB to improve candidate matching accuracy.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, List, Optional

import httpx

from core.logging import get_biz_logger, get_biz_logger_adapter
from core.loop_local import loop_local
from ports.settings_provider import get_settings

from .cache import alias_cache_get
from .tmdb_match_api import fetch_tmdb_alias_titles
from .tmdb_match_core import Candidate, _key_tokens, score_candidate_meta

if TYPE_CHECKING:
    pass

logger = get_biz_logger_adapter(__name__)
biz = get_biz_logger(__name__)


@dataclass
class _AliasEnrichState:
    sem: Optional[asyncio.Semaphore] = None
    sem_n: int = 0


def _get_alias_enrich_sem() -> asyncio.Semaphore:
    """Get or create the alias enrichment semaphore."""
    state = loop_local("tmdb_match:alias_enrichment:state", _AliasEnrichState)
    try:
        n = int(getattr(get_settings(), "TMDB_ALIAS_ENRICH_CONCURRENCY", 4) or 4)
    except (ValueError, TypeError, AttributeError):
        n = 4
    n = max(1, min(8, n))
    if state.sem is None or state.sem_n != n:
        state.sem = asyncio.Semaphore(n)
        state.sem_n = n
    return state.sem


def alias_match_quality(query_title: str, cand: Candidate) -> Optional[float]:
    """Return [0,1] quality for alias/translation match against query title.

    Lightweight heuristic: token overlap of query tokens covered by an alias.

    Args:
        query_title: The original query title
        cand: The candidate to check aliases for

    Returns:
        Quality score between 0 and 1, or None if no aliases available
    """
    try:
        aliases = (cand.extra or {}).get("_aliases") or []
    except (KeyError, TypeError, AttributeError):
        aliases = []
    if not aliases:
        return None
    qt = set(_key_tokens(query_title))
    if not qt:
        return None
    best = 0.0
    for a in aliases:
        if not a:
            continue
        at = set(_key_tokens(str(a)))
        if not at:
            continue
        cov = len(qt & at) / max(1, len(qt))
        if cov > best:
            best = cov
    return best


def softcap_alias_score(score_raw: float, alias_q: Optional[float]) -> float:
    """Soft-cap near-1.0 scores to keep headroom for tie-break signals.

    If score_raw is effectively 1.0, map it into ~[0.990, 0.999] based on alias quality.
    This preserves headroom so year/episode/votes signals can separate candidates.

    Args:
        score_raw: The raw score (0.0-1.0)
        alias_q: The alias quality score (0.0-1.0), or None

    Returns:
        The soft-capped score
    """
    if score_raw < 0.999:
        return score_raw
    q = 0.5 if alias_q is None else max(0.0, min(1.0, float(alias_q)))
    return min(0.999, 0.990 + 0.009 * q)


def should_enrich_aliases(
    merged: Dict[Any, Any],
    title: str,
    year: Optional[int],
    enable_alias_enrich: bool,
) -> bool:
    """Determine if alias enrichment should be performed.

    Skip enrichment if the best candidate is already extremely strong.

    Args:
        merged: Dictionary of merged candidates
        title: The query title
        year: The query year
        enable_alias_enrich: Whether alias enrichment is enabled by mode

    Returns:
        True if alias enrichment should be performed
    """
    if not enable_alias_enrich:
        return False

    try:
        _tmp = sorted(list(merged.values()), key=lambda x: float(x[1]), reverse=True)
        if _tmp:
            _best_c, _best_sc, _ = _tmp[0]
            _second_sc = float(_tmp[1][1]) if len(_tmp) > 1 else 0.0
            _gap = float(_best_sc) - float(_second_sc)
            try:
                _sc2, _cov2, _ = score_candidate_meta(title, year, _best_c)
            except (ValueError, TypeError, AttributeError):
                _cov2 = 0.0

            # Check year mismatch
            if isinstance(year, int) and isinstance(_best_c.year, int):
                if abs(int(_best_c.year) - int(year)) > 1:
                    return True

            # Skip if already very confident
            if (float(_best_sc) >= 0.92) and (_gap >= 0.18) and (float(_cov2) >= 0.62):
                return False
    except (ValueError, TypeError, AttributeError):
        biz.detail(
            "ℹ️ [TMDB匹配]alias 决策失败：无法判断是否需要进行别名增强。"
            "可能原因：候选对象数据结构异常、字段缺失、或数据类型转换失败。"
            "影响：将默认执行别名增强,可能增加不必要的 API 调用",
            exc_info=True,
        )

    return True


def _apply_alias_cache(candidate: Candidate, lang: str) -> bool | None:
    try:
        media_type = "movie" if str(candidate.media_type).strip().lower() == "movie" else "tv"
        key = (media_type, int(candidate.tmdb_id), lang)
        cached = alias_cache_get(key)
        if cached is None:
            return None
        if candidate.extra is None:
            candidate.extra = {}
        candidate.extra["_aliases"] = cached
        return True
    except (ValueError, TypeError, KeyError, AttributeError):
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：alias cache 查询失败（已忽略） - tmdb_id={getattr(candidate, 'tmdb_id', None)}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None


def _split_alias_cache_hits(candidates: List[Candidate], lang: str) -> tuple[int, List[Candidate]]:
    cache_hit = 0
    miss: List[Candidate] = []
    for candidate in candidates:
        hit = _apply_alias_cache(candidate, lang)
        if hit:
            cache_hit += 1
        else:
            miss.append(candidate)
    return cache_hit, miss


async def _enrich_alias_candidate(candidate: Candidate, sem: asyncio.Semaphore, lang: str) -> None:
    try:
        async with sem:
            aliases = await fetch_tmdb_alias_titles(tmdb_id=int(candidate.tmdb_id), media_type=str(candidate.media_type), lang=lang)
        if aliases:
            if candidate.extra is None:
                candidate.extra = {}
            candidate.extra["_aliases"] = sorted(set((candidate.extra.get("_aliases") or []) + (aliases or [])))
    except (httpx.HTTPError, OSError, asyncio.TimeoutError, RuntimeError, ValueError, TypeError):
        biz.warn_once(
            "⚠️ 非关键异常已忽略：alias fetch 失败（已忽略） - "
            f"tmdb_id={getattr(candidate, 'tmdb_id', None)}, "
            f"media_type={getattr(candidate, 'media_type', None)}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def _log_alias_task_exceptions(results: List[Any]) -> None:
    for result in results or []:
        if not isinstance(result, Exception):
            continue
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(result).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            错误=str(result),
        )
        biz.detail(
            "ℹ️ [TMDB匹配]alias_enrich 并行任务失败：获取别名的并行任务抛出异常。"
            "可能原因：网络连接失败、TMDB API 超时、响应解析异常。"
            "影响：部分候选缺少别名增强,可能降低召回/合并质量",
            exc_info=result,
        )


def _log_alias_summary(candidates: List[Candidate], *, cache_hit: int, miss_count: int, started_at: float) -> None:
    try:
        biz.detail(
            "alias_enrich：操作异常：fetched",
            n=len(candidates),
            cache_hit=cache_hit,
            miss=miss_count,
            http_calls_est=(miss_count * 2),
            duration_ms=int((time.monotonic() - started_at) * 1000),
        )
    except (ValueError, TypeError, AttributeError):
        biz.detail(
            "ℹ️ [TMDB匹配]alias_enrich fetched log 失败：无法记录别名增强获取日志。"
            "可能原因：候选对象数据结构异常、字段缺失、或数据类型转换失败。"
            "影响：仅影响日志记录,不影响别名增强功能",
            exc_info=True,
        )


async def enrich_candidates_with_aliases(
    candidates: List[Candidate],
    lang: str = "en-US",
) -> int:
    """Enrich candidates with alternative titles from TMDB."""
    cache_hit, miss = _split_alias_cache_hits(candidates, lang)
    sem = _get_alias_enrich_sem()
    started_at = time.monotonic()

    if miss:
        results = await asyncio.gather(*[_enrich_alias_candidate(candidate, sem, lang) for candidate in miss], return_exceptions=True)
        _log_alias_task_exceptions(list(results))

    _log_alias_summary(candidates, cache_hit=cache_hit, miss_count=len(miss), started_at=started_at)
    return cache_hit


def pool_is_low_quality(
    merged: Dict[Any, Any],
    title: str,
    year: Optional[int],
) -> bool:
    """Check if the candidate pool still needs recall/enrichment help."""
    if not merged:
        return True
    try:
        ranked = sorted(list(merged.values()), key=lambda item: float(item[1]), reverse=True)
        best_candidate, best_score, _ = ranked[0]
        second_score = float(ranked[1][1]) if len(ranked) > 1 else 0.0
        gap = float(best_score) - float(second_score)
        try:
            _score, coverage, _ = score_candidate_meta(title, year, best_candidate)
            coverage = float(coverage)
        except (ValueError, TypeError, AttributeError):
            coverage = 0.0

        if (float(best_score) >= 0.90) and (coverage >= 0.80):
            return False
        return (float(best_score) < 0.62) or (gap < 0.06) or (coverage < 0.35)
    except (ValueError, TypeError, IndexError, AttributeError):
        return True
