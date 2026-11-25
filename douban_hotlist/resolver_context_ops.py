from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger, get_biz_logger_adapter
from ports.stores import get_kv_store_async

from .fetcher import fetch_subject_html
from .flow_types import HotlistResolveContext
from .parser import (
    extract_season_and_clean_title,
    infer_season_candidate_from_suffix,
    normalize_title_for_tmdb_search,
    parse_subject_meta,
)
from .parser import (
    title_consistent as _title_consistent,
)
from .parser_hotlist_ops import _trusted_media_type, _trusted_year
from .request_control import get_request_control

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


_META_FIELDS = {"imdb_id", "year", "media_type_hint", "tags"}


def _normalize_meta(value: Any) -> Dict[str, Any]:
    cached = value if isinstance(value, dict) else {}
    imdb = str(cached.get("imdb_id") or "")
    tags = cached.get("tags")
    aka = cached.get("aka")
    out: Dict[str, Any] = {
        "schema_version": 2,
        "imdb_id": imdb if re.fullmatch(r"tt\d{7,9}", imdb) else "",
        "year": _trusted_year(cached.get("year")),
        "media_type_hint": _trusted_media_type(cached.get("media_type_hint")) or "",
        "tags": _uniq(tags) if isinstance(tags, list) and all(isinstance(tag, str) for tag in tags) else [],
        "aka": _uniq(aka) if isinstance(aka, list) and all(isinstance(alias, str) for alias in aka) else [],
    }
    known = {field for field in _META_FIELDS | {"aka"} if out[field]}
    if cached.get("schema_version") == 2:
        explicit = cached.get("known_fields")
        if isinstance(explicit, list):
            for field in ("tags", "aka"):
                raw = cached.get(field)
                if field in explicit and isinstance(raw, list) and all(isinstance(item, str) for item in raw):
                    known.add(field)
    aka_expiry = cached.get("aka_refresh_after")
    if isinstance(aka_expiry, (int, float)) and not isinstance(aka_expiry, bool):
        out["aka_refresh_after"] = aka_expiry
        if time.time() >= aka_expiry:
            out["aka"] = []
            known.discard("aka")
    sources = cached.get("field_sources")
    out["known_fields"] = sorted(known)
    out["field_sources"] = {field: str(sources.get(field) or "legacy_cache") if isinstance(sources, dict) else "legacy_cache" for field in known}
    for field in ("fetched_at", "refresh_after"):
        value = cached.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[field] = value
    return out


async def _cache_read(key: str) -> Any:
    try:
        return await get_kv_store_async().get_json(key)
    except Exception as exc:
        logger.warn_once(f"豆瓣缓存读取失败：本次查询将继续按缓存未命中处理（{type(exc).__name__}）")
        return None


async def _cache_write(key: str, payload: Any, ttl: int) -> None:
    try:
        await get_kv_store_async().set_json(key, payload, ttl_sec=ttl)
    except Exception as exc:
        logger.warn_once(f"豆瓣缓存写入失败：不影响本次查询结果（{type(exc).__name__}）")


async def _refresh_subject(sid: str) -> Dict[str, Any]:
    async def refresh() -> Dict[str, Any]:
        previous = _normalize_meta(await _cache_read(f"hotlist:meta:{sid}"))
        parsed = parse_subject_meta(await fetch_subject_html(sid))
        # A queued/fetching request may cross the independently recorded AKA expiry.
        previous = _normalize_meta(previous)
        known = set(previous["known_fields"])
        sources = dict(previous["field_sources"])
        for field in parsed["known_fields"]:
            previous[field] = parsed[field]
            known.add(field)
            sources[field] = parsed["field_sources"][field]
        if "aka" in parsed["known_fields"]:
            previous["aka_refresh_after"] = time.time() + (30 * 24 * 3600 if parsed["aka"] else 300)
        previous["known_fields"] = sorted(known)
        previous["field_sources"] = sources
        ttl = 90 * 24 * 3600 if _META_FIELDS <= known else 300
        previous["fetched_at"] = time.time()
        previous["refresh_after"] = time.time() + ttl
        await _cache_write(f"hotlist:meta:{sid}", previous, ttl)
        if "aka" in parsed["known_fields"]:
            await _cache_write(
                f"hotlist:aka:{sid}",
                {"schema_version": 2, "known": True, "aka": previous["aka"], "refresh_after": previous["aka_refresh_after"]},
                30 * 24 * 3600 if previous["aka"] else 300,
            )
        if previous["imdb_id"]:
            await _cache_write(f"hotlist:imdb:{sid}", previous["imdb_id"], 90 * 24 * 3600)
        return previous

    return await get_request_control().singleflight(f"metadata:{sid}", refresh)


async def resolve_subject_meta(subject_id: str, *, required_fields: set[str] | None = None) -> Dict[str, Any]:
    sid = str(subject_id or "").strip()
    cached = _normalize_meta(await _cache_read(f"hotlist:meta:{sid}")) if sid else _normalize_meta(None)
    required = set(required_fields or ())
    known = set(cached["known_fields"])
    if not sid or (known and (not required or required <= known)):
        return cached
    return await _refresh_subject(sid)


def _recent_document(meta: Dict[str, Any]) -> bool:
    return bool(meta.get("fetched_at") and meta["fetched_at"] + 300 > time.time())


async def resolve_subject_aka(subject_id: str) -> List[str]:
    sid = str(subject_id or "").strip()
    if not sid:
        return []
    meta = _normalize_meta(await _cache_read(f"hotlist:meta:{sid}"))
    if "aka" in meta["known_fields"]:
        return meta["aka"]
    cached = await _cache_read(f"hotlist:aka:{sid}")
    if isinstance(cached, list) and cached and all(isinstance(value, str) for value in cached):
        return _uniq(cached)
    if isinstance(cached, dict) and cached.get("schema_version") == 2 and cached.get("known") is True and isinstance(cached.get("aka"), list):
        expires = cached.get("refresh_after", meta.get("aka_refresh_after"))
        if expires is None or (isinstance(expires, (int, float)) and time.time() < expires):
            return _uniq(cached["aka"])
    expired_aka = meta.get("aka_refresh_after", float("inf")) <= time.time()
    if _recent_document(meta) and not expired_aka:
        return []
    return (await _refresh_subject(sid))["aka"]


async def resolve_imdb_id(subject_id: str, *, cache_only: bool = False) -> Optional[str]:
    sid = str(subject_id or "").strip()
    if not sid:
        return None
    meta = _normalize_meta(await _cache_read(f"hotlist:meta:{sid}"))
    if meta["imdb_id"]:
        return meta["imdb_id"] or None
    cached = await _cache_read(f"hotlist:imdb:{sid}")
    if isinstance(cached, str) and re.fullmatch(r"tt\d{7,9}", cached):
        return cached
    if cache_only or _recent_document(meta):
        return None
    return (await _refresh_subject(sid))["imdb_id"] or None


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
