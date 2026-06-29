from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger, get_biz_logger_adapter, is_detail_enabled
from ports.stores import get_kv_store_async

from . import resolver_context_ops
from .flow_types import HotlistResolveContext

logger = get_biz_logger_adapter("douban_hotlist.resolver")
biz = get_biz_logger("douban_hotlist.resolver")


def normalize_tmdb_prefer_media_type(prefer_media_type: str) -> str:
    return resolver_context_ops._normalize_tmdb_prefer_media_type(prefer_media_type)


async def resolve_tmdb_by_imdb(imdb_id: str, *, prefer_media_type: str = "") -> Optional[Dict[str, Any]]:
    imdb = str(imdb_id or "").strip()
    biz.detail_step("IMDb→TMDB 外部ID映射", i=1, total=2, imdb_id=imdb, prefer_media_type=prefer_media_type)
    if not imdb:
        return None

    cache_key = f"hotlist:tmdb:imdb:{imdb}"
    try:
        cached = await get_kv_store_async().get_json(cache_key)
        if isinstance(cached, dict) and cached.get("tmdb_id"):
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

        candidate = candidates[0]
        pref = str(prefer_media_type or "").lower().strip()
        if pref in ("movie", "tv"):
            for item in candidates:
                media_type = getattr(item, "media_type", None) or getattr(item, "type", None) or ""
                if str(media_type).lower() == pref:
                    candidate = item
                    break

        tmdb_id = getattr(candidate, "tmdb_id", None) or getattr(candidate, "id", None)
        media_type = getattr(candidate, "media_type", None) or getattr(candidate, "type", None)
        name = getattr(candidate, "name", None) or getattr(candidate, "title", None)
        year = getattr(candidate, "year", None) or getattr(candidate, "release_year", None)

        if not tmdb_id:
            await get_kv_store_async().set_json(cache_key, {"tmdb_id": 0}, ttl_sec=24 * 3600)
            return None

        payload = {
            "tmdb_id": int(tmdb_id),
            "media_type": str(media_type or ""),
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
    return f"hotlist:tmdb:title:{title.lower()}:{year or 0}:{prefer_media_type or 'any'}"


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
        return await search_fn(query_title, year=year, limit=12)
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
        return []


async def _search_tmdb_title_candidates(
    search_fn: Any,
    *,
    query_title: str,
    year: Optional[int],
    detail: bool,
) -> tuple[list[Any], List[str]]:
    tried: List[str] = []
    search_year = int(year) if isinstance(year, int) else None
    variants = _build_title_query_variants(query_title)
    if detail:
        biz.detail_step("标题→TMDB", i=1, total=3, query_title=query_title, year=search_year)

    for idx, variant in enumerate(variants, start=1):
        if not variant:
            continue
        tried.append(f"{variant}|y={search_year or 0}")
        if detail:
            biz.detail_item("尝试查询", i=idx, total=len(variants), query=variant, year=search_year or 0)
        candidates = await _search_tmdb_title_variant(search_fn, variant, year=search_year)
        if candidates:
            return candidates, tried
        if search_year is None:
            continue
        tried.append(f"{variant}|y=0")
        candidates = await _search_tmdb_title_variant(search_fn, variant, year=None, fallback=True)
        if candidates:
            return candidates, tried
    return [], tried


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
    try:
        score, _coverage, matched = score_fn(query_title, (int(year) if isinstance(year, int) else None), candidate)
    except (TypeError, ValueError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：评分候选失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None, ""
    bonus = 0.06 if (prefer_media_type and str(getattr(candidate, "media_type", "")).lower() == prefer_media_type) else 0.0
    vote_score = 0.00002 * min(_candidate_vote_count(candidate), 50000)
    return float(score) + float(bonus) + vote_score, str(matched or "")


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
    best = None
    best_name = ""
    best_score = -1.0
    scored: List[Tuple[float, Any]] = []
    if detail:
        biz.detail_step("候选评分", i=2, total=3, candidates=len(list(candidates or [])))

    for candidate in candidates:
        if prefer_media_type and str(getattr(candidate, "media_type", "") or "").strip().lower() != prefer_media_type:
            continue
        score, matched_name = _score_tmdb_title_candidate(
            candidate,
            query_title=query_title,
            year=year,
            prefer_media_type=prefer_media_type,
            score_fn=score_fn,
        )
        if score is None:
            continue
        if detail:
            scored.append((float(score), candidate))
        if score > best_score:
            best_score = score
            best = candidate
            best_name = matched_name

    if not best:
        return None, -1.0
    if detail:
        _log_tmdb_top_candidates(scored)
    return (
        {
            "tmdb_id": int(getattr(best, "tmdb_id", 0) or 0),
            "media_type": str(getattr(best, "media_type", "") or ""),
            "name": str(best_name or getattr(best, "title", "") or ""),
            "year": int(getattr(best, "year", 0)) if isinstance(getattr(best, "year", None), int) else None,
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

    candidates, tried = await _search_tmdb_title_candidates(search_fn, query_title=query_title, year=year, detail=detail)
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
    tmdb_payload = await resolve_tmdb_by_title(query_title, year=year_hint, prefer_media_type="tv") if query_title else None
    if tmdb_payload and tmdb_payload.get("tmdb_id"):
        ctx.tmdb = tmdb_payload


def resolve_tmdb_failure(ctx: HotlistResolveContext) -> Tuple[bool, str]:
    if not ctx.imdb_id:
        biz.warn("⚠️ 解析失败：无 IMDb 且标题搜索无结果。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", subject_id=ctx.subject_id)
        return False, "no_imdb_no_title_match"
    biz.warn("⚠️ 解析失败：无法匹配 TMDB。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", subject_id=ctx.subject_id, imdb_id=ctx.imdb_id)
    return False, "no_tmdb"
