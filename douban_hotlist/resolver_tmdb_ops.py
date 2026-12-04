from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger, get_biz_logger_adapter, is_detail_enabled
from integrations.tmdb_match.search_result import TmdbSearchError
from ports.stores import get_kv_store_async

from . import resolver_context_ops
from .flow_types import HotlistResolveContext

logger = get_biz_logger_adapter("douban_hotlist.resolver")
biz = get_biz_logger("douban_hotlist.resolver")

TITLE_MATCH_MIN_SCORE = 0.7
TITLE_MATCH_MIN_COVERAGE = 0.8
TITLE_MATCH_AMBIGUITY_MARGIN = 0.05
TITLE_MATCH_MAX_YEAR_DELTA = 1
TMDB_MATCH_CACHE_VERSION = "v2"
TMDB_TITLE_MATCH_CACHE_VERSION = "v3"


def normalize_tmdb_prefer_media_type(prefer_media_type: str) -> str:
    return resolver_context_ops._normalize_tmdb_prefer_media_type(prefer_media_type)


def _tmdb_identity_year(ctx: HotlistResolveContext, year_hint: Optional[int]) -> Optional[int]:
    # A later season's release year cannot constrain the series' first-air year.
    if ctx.prefer_media_type == "tv" and isinstance(ctx.season_hint, int) and ctx.season_hint > 1:
        return None
    return year_hint


async def resolve_tmdb_by_imdb(imdb_id: str, *, prefer_media_type: str = "") -> Optional[Dict[str, Any]]:
    imdb = str(imdb_id or "").strip()
    biz.detail_step("IMDb→TMDB 外部ID映射", i=1, total=2, imdb_id=imdb, prefer_media_type=prefer_media_type)
    if not imdb:
        return None

    pref = normalize_tmdb_prefer_media_type(prefer_media_type)
    cache_key = f"hotlist:tmdb:imdb:{TMDB_MATCH_CACHE_VERSION}:{imdb}:{pref or 'any'}"
    try:
        cached = await get_kv_store_async().get_json(cache_key)
        if (
            isinstance(cached, dict)
            and cached.get("tmdb_id")
            and cached.get("media_type") in ("movie", "tv")
            and (not pref or cached.get("media_type") == pref)
        ):
            biz.detail("IMDb→TMDB 缓存命中", imdb_id=imdb)
            return cached
    except (TypeError, ValueError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：读取TMDB缓存失败（已忽略） - imdb_id={imdb}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    try:
        from integrations.tmdb_match.tmdb_match_api import find_by_external_id

        candidates = await find_by_external_id(imdb, external_source="imdb_id")
        if not candidates:
            await get_kv_store_async().set_json(cache_key, {"tmdb_id": 0}, ttl_sec=24 * 3600)
            return None

        qualified = [
            item
            for item in candidates
            if normalize_tmdb_prefer_media_type(getattr(item, "media_type", None) or getattr(item, "type", None))
            and (not pref or normalize_tmdb_prefer_media_type(getattr(item, "media_type", None) or getattr(item, "type", None)) == pref)
        ]
        identities = {
            (
                normalize_tmdb_prefer_media_type(getattr(item, "media_type", None) or getattr(item, "type", None)),
                getattr(item, "tmdb_id", None) or getattr(item, "id", None),
            )
            for item in qualified
        }
        if len(identities) != 1:
            return None
        candidate = qualified[0]

        tmdb_id = getattr(candidate, "tmdb_id", None) or getattr(candidate, "id", None)
        media_type = getattr(candidate, "media_type", None) or getattr(candidate, "type", None)
        name = getattr(candidate, "name", None) or getattr(candidate, "title", None)
        year = getattr(candidate, "year", None) or getattr(candidate, "release_year", None)

        if not tmdb_id:
            await get_kv_store_async().set_json(cache_key, {"tmdb_id": 0}, ttl_sec=24 * 3600)
            return None

        payload = {
            "tmdb_id": int(tmdb_id),
            "media_type": normalize_tmdb_prefer_media_type(media_type),
            "name": str(name or ""),
            "year": int(year) if isinstance(year, int) else None,
        }
        await get_kv_store_async().set_json(cache_key, payload, ttl_sec=90 * 24 * 3600)
        biz.ok("IMDb→TMDB 解析成功", imdb_id=imdb, tmdb_id=payload.get("tmdb_id"), media_type=payload.get("media_type"))
        biz.detail_step("返回结果", i=2, total=2)
        return payload
    except Exception:
        logger.fail(
            "IMDb→TMDB 解析失败：imdb_id=%s 查询/解析过程中发生异常。建议：检查 TMDB 连通性与 API Key；如持续失败可临时关闭相关自动订阅功能。",
            imdb,
            exc_info=True,
        )
        return None


def _build_title_tmdb_cache_key(title: str, *, year: Optional[int], prefer_media_type: str) -> str:
    pref = normalize_tmdb_prefer_media_type(prefer_media_type)
    return f"hotlist:tmdb:title:{TMDB_TITLE_MATCH_CACHE_VERSION}:{title.lower()}:{year or 0}:{pref or 'any'}"


async def _read_title_tmdb_cache(
    cache_key: str,
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    detail: bool,
) -> Optional[Dict[str, Any]]:
    try:
        cached = await get_kv_store_async().get_json(cache_key)
    except (TypeError, ValueError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：读取标题TMDB缓存失败（已忽略） - query={query_title}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None
    if not (isinstance(cached, dict) and cached.get("tmdb_id")):
        return None
    if prefer_media_type:
        cached_media_type = str(cached.get("media_type") or "").strip().lower()
        if cached_media_type != prefer_media_type:
            biz.warn(
                "⚠️ 标题→TMDB 缓存：媒体类型不匹配，已忽略旧缓存并重新解析。",
                query_title=query_title,
                prefer_media_type=prefer_media_type,
                cached_media_type=cached_media_type or None,
                cached_tmdb_id=cached.get("tmdb_id"),
            )
            return None
    if detail:
        biz.detail(
            "标题→TMDB 缓存命中",
            query_title=query_title,
            year=(int(year) if isinstance(year, int) else None),
            prefer_media_type=prefer_media_type or None,
        )
    return cached


async def _write_title_tmdb_cache(cache_key: str, payload: Dict[str, Any], *, query_title: str, ttl_sec: int) -> None:
    try:
        await get_kv_store_async().set_json(cache_key, payload, ttl_sec=ttl_sec)
    except (TypeError, ValueError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：写入TMDB缓存失败（已忽略） - query={query_title}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


async def _import_tmdb_title_search_deps() -> tuple[Any, Any]:
    try:
        from integrations.tmdb_match.tmdb_match_api import search_candidates_multi_via_tmdb
        from integrations.tmdb_match.tmdb_match_core import score_candidate_meta
    except ImportError as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：导入TMDB模块失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None, None
    return search_candidates_multi_via_tmdb, score_candidate_meta


def _build_title_query_variants(query_title: str) -> List[str]:
    return resolver_context_ops._build_title_query_variants(query_title)


async def _search_tmdb_title_variant(search_fn: Any, query_title: str, *, year: Optional[int], fallback: bool = False) -> list[Any]:
    try:
        candidates = await search_fn(query_title, year=year, limit=12)
        if not getattr(candidates, "complete", True):
            biz.detail("标题→TMDB 搜索结果不完整，等待重试", query_title=query_title, candidates=len(candidates), errors=getattr(candidates, "errors", ()))
            raise TmdbSearchError("search_incomplete")
        return candidates
    except Exception:
        if fallback:
            logger.fail(
                "标题→TMDB 搜索失败（无年份兜底）：query=%s 请求过程中发生异常。建议：检查 TMDB 连通性/代理与限流情况，必要时稍后重试。",
                query_title,
                exc_info=True,
            )
        else:
            logger.fail(
                "标题→TMDB 搜索失败：query=%s, year=%s 请求过程中发生异常。建议：检查 TMDB 连通性/代理与限流情况，必要时稍后重试。",
                query_title,
                year,
                exc_info=True,
            )
        raise


async def _search_tmdb_title_candidates(
    search_fn: Any,
    *,
    query_title: str,
    year: Optional[int],
    detail: bool,
    prefer_media_type: str = "",
    score_fn: Any = None,
) -> tuple[list[Any], List[str]]:
    if score_fn is None:
        from domain.tmdb_match.scoring import score_candidate_meta

        score_fn = score_candidate_meta
    tried: List[str] = []
    collected: list[Any] = []
    search_year = int(year) if isinstance(year, int) else None
    variants = _build_title_query_variants(query_title)
    if detail:
        biz.detail_step("标题→TMDB", i=1, total=3, query_title=query_title, year=search_year)

    for idx, variant in enumerate(variants, start=1):
        if not variant:
            continue
        if detail:
            biz.detail_item("尝试查询", i=idx, total=len(variants), query=variant, year=search_year or 0)
        years = [search_year, None] if search_year is not None else [None]
        for variant_year in years:
            tried.append(f"{variant}|y={variant_year or 0}")
            candidates = await _search_tmdb_title_variant(search_fn, variant, year=variant_year, fallback=variant_year != search_year)
            collected.extend(candidates)
            resolved, _ = _pick_best_tmdb_title_candidate(
                collected,
                query_title=query_title,
                year=year,
                prefer_media_type=prefer_media_type,
                score_fn=score_fn,
                detail=False,
            )
            if resolved is not None:
                return collected, tried
    return collected, tried


def _candidate_vote_count(candidate: Any) -> int:
    try:
        return int(getattr(candidate, "vote_count", 0) or 0)
    except (TypeError, ValueError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：获取投票数失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return 0


def _score_tmdb_title_candidate(
    candidate: Any,
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    score_fn: Any,
) -> tuple[Optional[float], str]:
    pref = normalize_tmdb_prefer_media_type(prefer_media_type)
    media_type = normalize_tmdb_prefer_media_type(getattr(candidate, "media_type", ""))
    if not media_type or (pref and media_type != pref):
        return None, ""
    candidate_year = getattr(candidate, "year", None)
    if isinstance(year, int) and isinstance(candidate_year, int) and abs(year - candidate_year) > TITLE_MATCH_MAX_YEAR_DELTA:
        return None, ""
    try:
        scoring_title = resolver_context_ops.normalize_title_for_tmdb_search(query_title) or query_title
        score, coverage, matched = score_fn(scoring_title, (int(year) if isinstance(year, int) else None), candidate)
        # Single ASCII letters and digits have no tokens in the shared scorer.
        exact_short = (
            len(scoring_title) == 1
            and scoring_title.isascii()
            and scoring_title.isalnum()
            and str(matched).casefold() == query_title.strip().casefold()
            and bool(pref)
            and year is not None
            and year == candidate_year
        )
        if float(score) < TITLE_MATCH_MIN_SCORE or (float(coverage) < TITLE_MATCH_MIN_COVERAGE and not exact_short):
            return None, ""
        if not matched or not resolver_context_ops.title_consistent(query_title, str(matched)):
            return None, ""
    except (TypeError, ValueError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：评分候选失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None, ""
    return float(score), str(matched)


def _log_tmdb_top_candidates(scored: List[Tuple[float, Any]]) -> None:
    try:
        scored.sort(key=lambda item: item[0], reverse=True)
        topk = scored[: min(3, len(scored))]
        for idx, (score, candidate) in enumerate(topk, start=1):
            biz.detail_item(
                "候选",
                i=idx,
                total=len(topk),
                tmdb_id=int(getattr(candidate, "tmdb_id", 0) or 0),
                media_type=str(getattr(candidate, "media_type", "") or ""),
                score=round(float(score), 4),
                name=str(getattr(candidate, "title", "") or getattr(candidate, "name", "") or "")[:60],
            )
    except Exception as e:
        logger.warn_once("hotlist：scored_top log 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _pick_best_tmdb_title_candidate(
    candidates: list[Any],
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    score_fn: Any,
    detail: bool,
) -> tuple[Optional[Dict[str, Any]], float]:
    # Multiple search variants may return the same identity with different names.
    ranked: dict[tuple[str, int], tuple[float, Any, str, tuple[int, int]]] = {}
    normalized_query = resolver_context_ops.normalize_title_for_tmdb_search(query_title).casefold().replace(" ", "")
    if detail:
        biz.detail_step("候选评分", i=2, total=3, candidates=len(candidates))

    for candidate in candidates:
        score, matched_name = _score_tmdb_title_candidate(
            candidate,
            query_title=query_title,
            year=year,
            prefer_media_type=prefer_media_type,
            score_fn=score_fn,
        )
        if score is None:
            continue
        try:
            identity = (normalize_tmdb_prefer_media_type(getattr(candidate, "media_type", "")), int(getattr(candidate, "tmdb_id", 0) or 0))
        except (TypeError, ValueError):
            continue
        if identity[1] <= 0:
            continue
        normalized_name = resolver_context_ops.normalize_title_for_tmdb_search(matched_name).casefold().replace(" ", "")
        exact = bool(normalized_query and normalized_query == normalized_name and resolver_context_ops.title_consistent(query_title, matched_name))
        candidate_year = getattr(candidate, "year", None)
        year_evidence = 0
        if isinstance(year, int) and isinstance(candidate_year, int):
            year_evidence = 2 if year == candidate_year else 1
        evidence = (int(exact), year_evidence)
        previous = ranked.get(identity)
        if previous is None or (score, evidence, _candidate_vote_count(candidate)) > (previous[0], previous[3], _candidate_vote_count(previous[1])):
            ranked[identity] = (score, candidate, matched_name, evidence)

    if not ranked:
        return None, -1.0
    ordered = sorted(ranked.values(), key=lambda row: row[0], reverse=True)
    if detail:
        _log_tmdb_top_candidates([(row[0], row[1]) for row in ordered])
    close = [row for row in ordered if ordered[0][0] - row[0] < TITLE_MATCH_AMBIGUITY_MARGIN]
    best_evidence = max(row[3] for row in close)
    distinguished = [row for row in close if row[3] == best_evidence]
    if len(distinguished) != 1:
        return None, -1.0
    best_score, best, best_name, _ = distinguished[0]
    return (
        {
            "tmdb_id": int(best.tmdb_id),
            "media_type": normalize_tmdb_prefer_media_type(getattr(best, "media_type", "")),
            "name": best_name,
            "year": int(best.year) if isinstance(getattr(best, "year", None), int) else None,
        },
        best_score,
    )


def _log_title_tmdb_no_candidates(
    *,
    query_title: str,
    year: Optional[int],
    prefer_media_type: str,
    tried: List[str],
    detail: bool,
) -> None:
    resolved_year = int(year) if isinstance(year, int) else None
    biz.detail("标题搜索无候选结果", stage="hotlist_resolve", query_title=query_title, year=resolved_year, tried=";".join(tried)[:240])
    if detail:
        biz.warn(
            "标题→TMDB 无候选：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            query_title=query_title,
            year=resolved_year,
            prefer_media_type=prefer_media_type or None,
            tried=";".join(tried)[:240],
        )


async def resolve_tmdb_by_title(title: str, *, year: Optional[int] = None, prefer_media_type: str = "") -> Optional[Dict[str, Any]]:
    query_title = str(title or "").strip()
    if not query_title:
        return None

    detail = is_detail_enabled()
    prefer_media_type = normalize_tmdb_prefer_media_type(prefer_media_type)
    cache_key = _build_title_tmdb_cache_key(query_title, year=year, prefer_media_type=prefer_media_type)
    cached = await _read_title_tmdb_cache(
        cache_key,
        query_title=query_title,
        year=year,
        prefer_media_type=prefer_media_type,
        detail=detail,
    )
    if cached is not None:
        return cached

    search_fn, score_fn = await _import_tmdb_title_search_deps()
    if search_fn is None or score_fn is None:
        return None

    candidates, tried = await _search_tmdb_title_candidates(
        search_fn, query_title=query_title, year=year, detail=detail, prefer_media_type=prefer_media_type, score_fn=score_fn
    )
    if not candidates:
        _log_title_tmdb_no_candidates(
            query_title=query_title,
            year=year,
            prefer_media_type=prefer_media_type,
            tried=tried,
            detail=detail,
        )
        await _write_title_tmdb_cache(cache_key, {"tmdb_id": 0}, query_title=query_title, ttl_sec=24 * 3600)
        return None

    resolved, best_score = _pick_best_tmdb_title_candidate(
        candidates,
        query_title=query_title,
        year=year,
        prefer_media_type=prefer_media_type,
        score_fn=score_fn,
        detail=detail,
    )
    if not resolved:
        return None

    await _write_title_tmdb_cache(cache_key, resolved, query_title=query_title, ttl_sec=30 * 24 * 3600)
    if detail:
        biz.ok(
            "标题→TMDB 解析成功",
            query_title=query_title,
            tmdb_id=resolved.get("tmdb_id"),
            media_type=resolved.get("media_type"),
            score=round(float(best_score), 4),
        )
        biz.detail_step("返回结果", i=3, total=3)
    return resolved


async def resolve_tmdb_from_imdb(ctx: HotlistResolveContext, *, detail: bool) -> None:
    ctx.imdb_id = str(ctx.meta.get("imdb_id") or "").strip() or str(await resolver_context_ops.resolve_imdb_id(ctx.subject_id) or "").strip()
    if not ctx.imdb_id:
        return
    biz.detail("已获取 IMDb ID", subject_id=ctx.subject_id, imdb_id=ctx.imdb_id)
    if detail:
        biz.detail_step("IMDb→TMDB 外部ID映射", i=2, total=4, imdb_id=ctx.imdb_id, prefer_media_type=ctx.prefer_media_type or None)
    ctx.tmdb = await resolve_tmdb_by_imdb(ctx.imdb_id, prefer_media_type=ctx.prefer_media_type)
    if ctx.tmdb:
        actual_type = normalize_tmdb_prefer_media_type(ctx.tmdb.get("media_type"))
        actual_year = ctx.tmdb.get("year")
        expected_year = _tmdb_identity_year(ctx, ctx.meta.get("year"))
        if (
            not actual_type
            or (ctx.prefer_media_type and actual_type != ctx.prefer_media_type)
            or (ctx.season_hint and actual_type != "tv")
            or (isinstance(actual_year, int) and isinstance(expected_year, int) and abs(actual_year - expected_year) > TITLE_MATCH_MAX_YEAR_DELTA)
        ):
            ctx.tmdb = None
    if ctx.tmdb and ctx.tmdb.get("tmdb_id"):
        biz.ok(
            "✅ IMDb→TMDB 匹配成功",
            subject_id=ctx.subject_id,
            imdb_id=ctx.imdb_id,
            tmdb_id=ctx.tmdb.get("tmdb_id"),
            media_type=ctx.tmdb.get("media_type"),
            name=str(ctx.tmdb.get("name") or "")[:60] or None,
        )
    else:
        biz.detail("IMDb→TMDB 无匹配", subject_id=ctx.subject_id, imdb_id=ctx.imdb_id)
    try:
        expected = resolver_context_ops.expected_title(ctx)
        actual = str((ctx.tmdb or {}).get("name") or "").strip()
        if ctx.tmdb and expected and actual and not resolver_context_ops.title_consistent(expected, actual):
            resolver_context_ops.log_imdb_title_mismatch(ctx, ctx.tmdb)
            ctx.tmdb = None
    except (TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：标题一致性检查失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


async def resolve_tmdb_from_title(ctx: HotlistResolveContext, *, year_hint: Optional[int], detail: bool) -> None:
    query_title = resolver_context_ops.expected_title(ctx)
    if not query_title:
        return
    year_hint = _tmdb_identity_year(ctx, year_hint)
    if detail:
        biz.detail_step("标题→TMDB", i=3, total=4, query_title=query_title[:80], year=year_hint, prefer_media_type=ctx.prefer_media_type or None)
    ctx.tmdb = await resolve_tmdb_by_title(query_title, year=year_hint, prefer_media_type=ctx.prefer_media_type)
    if ctx.tmdb and ctx.tmdb.get("tmdb_id"):
        biz.ok(
            "✅ 标题→TMDB 匹配成功",
            subject_id=ctx.subject_id,
            query_title=query_title[:60],
            year=year_hint,
            tmdb_id=ctx.tmdb.get("tmdb_id"),
            media_type=ctx.tmdb.get("media_type"),
            name=str(ctx.tmdb.get("name") or "")[:60] or None,
        )
        return
    biz.detail("标题→TMDB 无匹配", subject_id=ctx.subject_id, query_title=query_title[:60], year=year_hint)


async def maybe_retry_tv_title_search(ctx: HotlistResolveContext, *, year_hint: Optional[int]) -> None:
    if not (ctx.tmdb and ctx.season_hint and ctx.prefer_media_type == "tv"):
        return
    if str(ctx.tmdb.get("media_type") or "").lower() != "movie":
        return
    biz.warn(
        "⚠️ 期望剧集但匹配到电影，将改用标题搜索剧集：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        subject_id=ctx.subject_id,
        season=int(ctx.season_hint) if isinstance(ctx.season_hint, int) else None,
    )
    query_title = resolver_context_ops.expected_title(ctx)
    ctx.tmdb = None
    tmdb_payload = await resolve_tmdb_by_title(query_title, year=_tmdb_identity_year(ctx, year_hint), prefer_media_type="tv") if query_title else None
    if tmdb_payload and tmdb_payload.get("tmdb_id") and tmdb_payload.get("media_type") == "tv":
        ctx.tmdb = tmdb_payload


def resolved_identity_error(ctx: HotlistResolveContext, *, year_hint: Optional[int]) -> Optional[str]:
    """Validate the final identity before the subscription side effect."""
    payload = ctx.tmdb or {}
    media_type = normalize_tmdb_prefer_media_type(payload.get("media_type"))
    if not media_type or (ctx.prefer_media_type and media_type != ctx.prefer_media_type) or (ctx.season_hint and media_type != "tv"):
        return "media_type_mismatch"
    year_hint = _tmdb_identity_year(ctx, year_hint)
    resolved_year = payload.get("year")
    if isinstance(year_hint, int) and isinstance(resolved_year, int) and abs(year_hint - resolved_year) > TITLE_MATCH_MAX_YEAR_DELTA:
        return "year_mismatch"
    expected = resolver_context_ops.expected_title(ctx)
    if ctx.season_hint:
        expected = f"{expected} Season {ctx.season_hint}"
    if not resolver_context_ops.title_consistent(expected, str(payload.get("name") or "")):
        return "title_mismatch"
    return None


def resolve_tmdb_failure(ctx: HotlistResolveContext) -> Tuple[bool, str]:
    if not ctx.imdb_id:
        biz.warn("⚠️ 解析失败：无 IMDb 且标题搜索无结果。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", subject_id=ctx.subject_id)
        return False, "no_imdb_no_title_match"
    biz.warn("⚠️ 解析失败：无法匹配 TMDB。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", subject_id=ctx.subject_id, imdb_id=ctx.imdb_id)
    return False, "no_tmdb"
