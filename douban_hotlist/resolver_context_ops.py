from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger, get_biz_logger_adapter
from ports.stores import get_kv_store_async

from .fetcher import fetch_subject_html
from .flow_types import HotlistResolveContext
from .parser import (
    extract_imdb_id_from_html,
    extract_season_and_clean_title,
    infer_season_candidate_from_suffix,
    normalize_title_for_tmdb_search,
    parse_subject_aka,
    parse_subject_meta,
)
from .parser import (
    title_consistent as _title_consistent,
)

logger = get_biz_logger_adapter("douban_hotlist.resolver")
biz = get_biz_logger("douban_hotlist.resolver")


def _normalize_tmdb_prefer_media_type(prefer_media_type: str) -> str:
    pref = str(prefer_media_type or "").lower().strip()
    return pref if pref in ("movie", "tv") else ""


def _uniq(parts: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for part in parts or []:
        value = str(part or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _aka_confirms_season(aka_list: List[str], season: int) -> bool:
    if not aka_list or not season or season < 1 or season > 99:
        return False
    s = int(season)
    zh_patterns = [rf"第\s*{s}\s*季", rf"第\s*{s}\s*部"]
    zh_num = {
        1: "一",
        2: "二",
        3: "三",
        4: "四",
        5: "五",
        6: "六",
        7: "七",
        8: "八",
        9: "九",
        10: "十",
        11: "十一",
        12: "十二",
        13: "十三",
        14: "十四",
        15: "十五",
        16: "十六",
        17: "十七",
        18: "十八",
        19: "十九",
        20: "二十",
    }.get(s)
    if zh_num:
        zh_patterns.extend([rf"第\s*{re.escape(zh_num)}\s*季", rf"第\s*{re.escape(zh_num)}\s*部"])

    en_patterns = [rf"\bSeason\s*0*{s}\b", rf"\bS\s*0*{s}\b"]
    pats = [re.compile(pattern, re.IGNORECASE) for pattern in (zh_patterns + en_patterns)]
    for aka in aka_list:
        title = str(aka or "").strip()
        if not title:
            continue
        for pat in pats:
            if pat.search(title):
                return True
    return False


async def resolve_subject_meta(subject_id: str) -> Dict[str, Any]:
    sid = str(subject_id or "").strip()
    biz.detail_step("解析条目元信息", i=1, total=3, subject_id=sid)
    if not sid:
        return {"imdb_id": "", "year": None, "media_type_hint": "", "tags": []}

    cache_key = f"hotlist:meta:{sid}"
    try:
        cached = await get_kv_store_async().get_json(cache_key)
        if isinstance(cached, dict) and (cached.get("imdb_id") or cached.get("year") or cached.get("tags") is not None):
            biz.detail("元信息缓存命中", subject_id=sid)
            return cached
    except (TypeError, ValueError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：读取元信息缓存失败（已忽略） - subject_id={sid}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    try:
        html = await fetch_subject_html(sid)
    except Exception as e:
        logger.warn_once("resolve_subject_meta fetch 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        html = ""

    meta = parse_subject_meta(html or "")
    ttl = 90 * 24 * 3600 if (meta.get("imdb_id") or meta.get("year") or meta.get("tags")) else 24 * 3600
    biz.detail_step("抓取并解析", i=2, total=3, subject_id=sid)
    try:
        await get_kv_store_async().set_json(cache_key, meta, ttl_sec=int(ttl))
    except (TypeError, ValueError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：写入元信息缓存失败（已忽略） - subject_id={sid}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    biz.detail("元信息已解析", subject_id=sid, imdb_id=str(meta.get("imdb_id") or ""), year=meta.get("year"))
    biz.detail_step("写入缓存", i=3, total=3, subject_id=sid)
    return meta


async def resolve_subject_aka(subject_id: str) -> List[str]:
    sid = str(subject_id or "").strip()
    if not sid:
        return []

    cache_key = f"hotlist:aka:{sid}"
    try:
        cached = await get_kv_store_async().get_json(cache_key)
        if isinstance(cached, list):
            return [str(x) for x in cached if str(x).strip()]
    except (TypeError, ValueError, KeyError):
        pass

    try:
        html = await fetch_subject_html(sid)
    except Exception as e:
        logger.warn_once("resolve_subject_aka fetch 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        html = ""

    aka_list = parse_subject_aka(html or "")
    try:
        await get_kv_store_async().set_json(cache_key, aka_list, ttl_sec=30 * 24 * 3600)
    except (TypeError, ValueError):
        pass
    return aka_list


async def resolve_imdb_id(subject_id: str) -> Optional[str]:
    sid = str(subject_id or "").strip()
    if not sid:
        return None
    try:
        meta = await get_kv_store_async().get_json(f"hotlist:meta:{sid}")
        if isinstance(meta, dict):
            imdb_id = str(meta.get("imdb_id") or "").strip()
            if imdb_id.startswith("tt"):
                return imdb_id
    except (TypeError, ValueError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：读取元信息缓存失败（已忽略） - subject_id={sid}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    cache_key = f"hotlist:imdb:{sid}"
    try:
        cached = await get_kv_store_async().get_json(cache_key)
        if isinstance(cached, str) and cached.startswith("tt"):
            return cached
    except (TypeError, ValueError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：读取IMDb缓存失败（已忽略） - subject_id={sid}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    try:
        html = await fetch_subject_html(sid)
    except Exception as e:
        logger.warn_once("resolve_imdb_id fetch 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        html = ""

    imdb = extract_imdb_id_from_html(html) or None if html else None
    try:
        await get_kv_store_async().set_json(cache_key, imdb or "", ttl_sec=24 * 3600)
    except (TypeError, ValueError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：写入IMDb缓存失败（已忽略） - subject_id={sid}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    return imdb


def _build_title_query_variants(query_title: str) -> List[str]:
    normalized = normalize_title_for_tmdb_search(query_title)
    return _uniq([query_title, normalized, query_title.replace(" ", ""), normalized.replace(" ", "")])


def build_resolve_context(
    subject_id: str,
    *,
    title_hint: Optional[str],
    prefer_media_type: Optional[str],
    source_tag: Optional[str],
    source_label: Optional[str],
    source_value: Optional[str],
) -> HotlistResolveContext:
    clean_title, season_hint = extract_season_and_clean_title(str(title_hint or ""))
    prefer = _normalize_tmdb_prefer_media_type(prefer_media_type)
    if season_hint and not prefer:
        prefer = "tv"
    return HotlistResolveContext(
        subject_id=str(subject_id or "").strip(),
        title_hint=str(title_hint or ""),
        clean_title=clean_title,
        season_hint=season_hint,
        prefer_media_type=_normalize_tmdb_prefer_media_type(prefer),
        source_tag=source_tag,
        source_label=source_label,
        source_value=source_value,
    )


def log_resolve_start(ctx: HotlistResolveContext) -> None:
    biz.detail(
        "▶️ 开始解析豆瓣条目",
        stage="douban_resolve",
        subject_id=ctx.subject_id,
        title_hint=ctx.title_hint[:80] or None,
        prefer_media_type=ctx.prefer_media_type[:12] or None,
        source_tag=str(ctx.source_tag or "")[:40] or None,
    )
    if ctx.clean_title or ctx.season_hint:
        biz.detail(
            "标题规范化处理",
            subject_id=ctx.subject_id,
            原始标题=ctx.title_hint[:60] or None,
            清理后标题=ctx.clean_title[:60] or None,
            季度提示=int(ctx.season_hint) if isinstance(ctx.season_hint, int) else None,
        )


async def load_resolve_meta(ctx: HotlistResolveContext, *, detail: bool) -> Optional[int]:
    if detail:
        biz.detail_step(
            "解析元信息",
            i=1,
            total=4,
            subject_id=ctx.subject_id,
            title_hint=(ctx.title_hint[:80] if ctx.title_hint else None),
            season_hint=(int(ctx.season_hint) if isinstance(ctx.season_hint, int) else None),
        )
    try:
        ctx.meta = await resolve_subject_meta(ctx.subject_id)
    except (TypeError, ValueError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：解析条目元信息失败（已忽略） - subject_id={ctx.subject_id}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        ctx.meta = {}
    biz.detail(
        "豆瓣元信息已获取",
        subject_id=ctx.subject_id,
        imdb_id=str(ctx.meta.get("imdb_id") or "") or None,
        year=ctx.meta.get("year"),
        media_type_hint=str(ctx.meta.get("media_type_hint") or "") or None,
    )
    ctx.prefer_media_type = _normalize_tmdb_prefer_media_type(str(ctx.prefer_media_type or ctx.meta.get("media_type_hint") or ""))
    return ctx.meta.get("year") if isinstance(ctx.meta.get("year"), int) else None


async def maybe_confirm_suffix_season(ctx: HotlistResolveContext) -> None:
    if ctx.prefer_media_type != "tv" or ctx.season_hint:
        return
    base_title, season_candidate, reason = infer_season_candidate_from_suffix(ctx.title_hint)
    if not season_candidate:
        return
    biz.detail(
        "🎬 识别季号候选",
        subject_id=ctx.subject_id,
        原始标题=ctx.title_hint[:80] or None,
        基础名=str(base_title or "")[:80] or None,
        推断季=int(season_candidate),
        推断依据=reason,
    )
    aka_list = await resolve_subject_aka(ctx.subject_id)
    if _aka_confirms_season(aka_list, int(season_candidate)):
        ctx.season_hint = int(season_candidate)
        ctx.clean_title = base_title or ctx.clean_title
        biz.ok(
            "🔎 证实季号：Douban 又名命中",
            subject_id=ctx.subject_id,
            确认为=f"S{ctx.season_hint}",
            又名示例=(aka_list[0][:80] if aka_list else None),
        )
        return
    biz.warn(
        "⚠️ 降级：季号未证实，按全季处理。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        subject_id=ctx.subject_id,
        推断季=int(season_candidate),
        推断依据=reason,
        又名条目数=len(aka_list),
    )


def expected_title(ctx: HotlistResolveContext) -> str:
    return str(ctx.clean_title or ctx.title_hint or "").strip()


def log_imdb_title_mismatch(ctx: HotlistResolveContext, tmdb_payload: Dict[str, Any]) -> None:
    biz.warn(
        "⚠️ IMDb 匹配标题不一致，将改用标题搜索：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        subject_id=ctx.subject_id,
        imdb_id=ctx.imdb_id,
        期望标题=expected_title(ctx)[:60],
        实际标题=str((tmdb_payload or {}).get("name") or "")[:60],
    )


def title_numbers_consistent(expected_title: str, resolved_name: str) -> bool:
    expected_clean, expected_season = extract_season_and_clean_title(expected_title)
    actual_clean, actual_season = extract_season_and_clean_title(resolved_name)
    if expected_season and actual_season and expected_season != actual_season:
        return False
    expected_clean, expected_suffix, _ = infer_season_candidate_from_suffix(expected_clean.upper())
    actual_clean, actual_suffix, _ = infer_season_candidate_from_suffix(actual_clean.upper())
    if expected_suffix != actual_suffix:
        return False
    expected_numbers = re.findall(r"\d+", normalize_title_for_tmdb_search(expected_clean))
    actual_numbers = re.findall(r"\d+", normalize_title_for_tmdb_search(actual_clean))
    return expected_numbers == actual_numbers


def title_consistent(expected_title: str, resolved_name: str) -> bool:
    if not title_numbers_consistent(expected_title, resolved_name):
        return False
    expected_clean, _ = extract_season_and_clean_title(expected_title)
    actual_clean, _ = extract_season_and_clean_title(resolved_name)
    expected_base, _, _ = infer_season_candidate_from_suffix(expected_clean.upper())
    actual_base, _, _ = infer_season_candidate_from_suffix(actual_clean.upper())
    return _title_consistent(expected_base, actual_base)
