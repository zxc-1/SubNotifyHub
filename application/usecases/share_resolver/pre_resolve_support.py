"""Pre-resolve module for TMDB recognition.

This module handles the pre-resolution stage (Stage-④ pre-resolve):
- Extract explicit TMDB IDs from filenames/hints
- Extract IMDb IDs and lookup via TMDB /find
- Build query evidence and media type preference helpers
- Validate explicit TMDB IDs and derive seed candidates

Extracted from tmdb_lookup.py for better maintainability.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from core.exceptions import build_degraded_context
from core.log_helper import log_helper
from core.logging import get_biz_logger_adapter
from core.suppress import safe_float, safe_int, suppress

from .cache_validation import compute_cache_seed_score

logger = get_biz_logger_adapter(__name__)


@log_helper
def _warn_pre_resolve_support(
    message: str,
    *,
    site: str,
    reason: str,
    exc_info: Any = False,
    **kwargs: Any,
) -> None:
    logger.warn_once(
        message,
        key=f"share_resolver.pre_resolve_support:{reason}",
        site=site,
        reason=reason,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="share_resolver.pre_resolve_support.warn_once",
                impact_scope="share_resolver_pre_resolve",
            )
        ),
        exc_info=exc_info,
        **kwargs,
    )


@dataclass
class CandidateShim:
    """Lightweight candidate representation for pre-resolve stage."""

    tmdb_id: int
    media_type: str
    title: str
    year: Optional[int] = None
    rating: Optional[float] = None
    vote_count: Optional[int] = None
    score: Optional[float] = None
    extra: Dict[str, Any] | None = None


def extract_explicit_tmdb_id(
    sources: List[str],
    tmdb_explicit_re: re.Pattern,
    tmdb_matcher: Any,
) -> Tuple[Optional[int], bool]:
    """Extract explicit TMDB ID from sources.

    Searches for patterns like:
    - tmdb:123 / tmdbid-123 / {tmdbid-123}
    - Relaxed patterns via tmdb_matcher.extract_tmdb_id_from_text()

    Args:
        sources: List of strings to search (filename, hint_name, share_title, etc.)
        tmdb_explicit_re: Compiled regex for explicit TMDB ID patterns
        tmdb_matcher: TMDB matcher instance for relaxed extraction

    Returns:
        Tuple of (tmdb_id, is_explicit_marker)
        - tmdb_id: Extracted ID or None
        - is_explicit_marker: True if from explicit pattern (tmdb:123), False if relaxed
    """
    explicit_tid: Optional[int] = None
    is_explicit = False

    # First pass: explicit patterns (tmdb:123, tmdbid-123, etc.)
    for src in sources:
        try:
            mx = tmdb_explicit_re.search(str(src or ""))
        except Exception:
            _warn_pre_resolve_support(
                f"⚠️ 非关键异常已忽略：explicit id 搜索失败（已忽略） - 源={str(src)[:80]}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.pre_resolve_support.extract_explicit_tmdb_id.explicit_search",
                reason="explicit_id_search_failed",
            )
            mx = None
        if mx:
            try:
                explicit_tid = int(mx.group(1))
                is_explicit = True
                return explicit_tid, is_explicit
            except Exception:
                _warn_pre_resolve_support(
                    f"⚠️ 非关键异常已忽略：explicit tid 转换失败（已忽略） - 匹配值={mx.group(1) if mx else None}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    site="share_resolver.pre_resolve_support.extract_explicit_tmdb_id.explicit_tid_parse",
                    reason="explicit_tid_parse_failed",
                )

    # Second pass: relaxed extraction
    for src in sources:
        try:
            tid = tmdb_matcher.extract_tmdb_id_from_text(str(src or ""))
        except Exception:
            _warn_pre_resolve_support(
                f"⚠️ 非关键异常已忽略：tmdb id 提取失败（已忽略） - 源={str(src)[:80]}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.pre_resolve_support.extract_explicit_tmdb_id.relaxed_extract",
                reason="relaxed_tmdb_id_extract_failed",
            )
            tid = None
        if tid:
            return int(tid), False

    return None, False


def extract_imdb_id(
    sources: List[str],
    tmdb_matcher: Any,
) -> Optional[str]:
    """从可信来源中提取 IMDb ID（tt1234567）。

    规则（用于防止“目录/路径污染导致误识别”）：
    1) **只从调用方提供的来源中提取**（调用方应传入 filename / hint_name / share_title 等高可信来源）
    2) **默认要求至少在两个独立来源中同时出现**，才认为可信
    3) 若来源里出现明确的 “imdb” 标记（如 `imdb:ttxxxxxxx` / `imdb_id=ttxxxxxxx`），允许单次命中通过

    返回：
      - 命中且可信：返回 IMDb ID
      - 否则：返回 None（让后续标题/缓存/候选决策接管）
    """
    hits: Dict[str, int] = {}
    explicit_hit: Optional[str] = None

    for src in sources:
        s = str(src or "")
        try:
            imdb_id = tmdb_matcher.extract_imdb_id_from_text(s)
        except Exception:
            _warn_pre_resolve_support(
                f"⚠️ IMDb ID 提取失败：已跳过该来源并继续，不影响主流程。建议：如频繁出现，请检查来源文本是否包含异常字符或升级解析器。 - 源={s[:80]}",
                site="share_resolver.pre_resolve_support.extract_imdb_id.extract_source",
                reason="imdb_id_extract_failed",
            )
            imdb_id = None

        if not imdb_id:
            continue

        # 明确标记：用户/系统显式写了 imdb 信息（可信度更高）
        # NOTE: must use word-boundary; avoid accidental substring matches.
        if re.search(r"(?i)\bimdb\b", s):
            explicit_hit = imdb_id

        hits[imdb_id] = int(hits.get(imdb_id, 0)) + 1

        # 规则 2：至少两处独立来源一致，才认为可信
        if hits[imdb_id] >= 2:
            return imdb_id

        # 规则 3：出现明确 imdb 标记，允许单次命中
        if explicit_hit:
            return explicit_hit

    return None


def determine_media_type_preference(
    season_hint_eff: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    hints2: List[str],
    tmdb_matcher: Any,
) -> str:
    """Determine media type preference based on evidence.

    Args:
        season_hint_eff: Effective season hint
        tvish: True if evidence suggests TV
        vc_reliable: True if video count is reliable
        video_count: Number of video files
        hints2: List of hints
        tmdb_matcher: TMDB matcher instance

    Returns:
        "tv" or "movie"
    """
    if season_hint_eff is not None:
        return "tv"
    if tvish:
        return "tv"
    if vc_reliable and int(video_count or 0) >= 6:
        return "tv"
    # Check first few hints for TV patterns
    for hint in (hints2 or [])[:3]:
        try:
            if tmdb_matcher.detect_tv_hint(hint):
                return "tv"
        except Exception as e:
            suppress(site="share_resolver/pre_resolve:detect_tv_hint", exc=e, fallback=None)
    return "movie"


def _derive_title_year_from_evidence_without_tmdbid(
    share_title: str,
    hint_name: str,
    filename: str,
    dir_path: List[str],
    hints2: List[str],
    tmdb_explicit_re: re.Pattern,
    tmdb_matcher: Any,
) -> Tuple[str, Optional[int]]:
    """Derive title and year from evidence after removing explicit TMDB ID tokens.

    Used when we have an explicit TMDB ID but no query title - we try to recover
    a usable title by stripping the ID token and parsing again.

    Returns:
        Tuple of (title, year)
    """
    sources = [share_title, hint_name, filename, *(dir_path or []), *(hints2 or [])]

    for src in sources:
        s0 = str(src or "").strip()
        if not s0:
            continue

        # Remove explicit TMDB ID markers
        try:
            s1 = tmdb_explicit_re.sub("", s0)
        except Exception:
            _warn_pre_resolve_support(
                f"⚠️ 非关键异常已忽略：explicit id 移除失败（已忽略） - 原始字符串={s0[:80]}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.pre_resolve_support._derive_title_year_from_evidence_without_tmdbid.strip_explicit_id",
                reason="explicit_id_strip_failed",
            )
            s1 = s0

        # Remove relaxed patterns like "tmdbid-123" / "tmdb:123"
        s1 = re.sub(r"(?i)(?:\b(?:tmdb|tmdbid)\s*[:#-]?\s*\d{3,10}\b)", "", s1)
        s1 = s1.strip(" _-·.()[]{}")

        if not s1:
            continue

        try:
            t, y, _ = tmdb_matcher.parse_title_year_from_filename(s1)
        except Exception:
            _warn_pre_resolve_support(
                f"⚠️ 非关键异常已忽略：标题/年份解析失败（已忽略） - 字符串={s1[:80]}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.pre_resolve_support._derive_title_year_from_evidence_without_tmdbid.parse_title_year",
                reason="title_year_parse_failed",
            )
            continue

        t = str(t or "").strip()
        if t:
            return t, (int(y) if y is not None else None)

    return "", None


def _append_support_trace(decision_trace: Optional[List[str]], value: str) -> None:
    if isinstance(decision_trace, list):
        decision_trace.append(value)


async def _fetch_explicit_tmdb_detail(explicit_tid: int, prefer_mt: str, tmdb_matcher: Any) -> Optional[Dict[str, Any]]:
    try:
        return await tmdb_matcher.fetch_tmdb_detail(int(explicit_tid), prefer_media_type=prefer_mt)
    except Exception:
        _warn_pre_resolve_support(
            f"⚠️ 非关键异常已忽略：TMDB 详情获取失败（已忽略） - tmdb_id={explicit_tid}, prefer_mt={prefer_mt}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.pre_resolve_support._validate_explicit_tmdb_id.fetch_tmdb_detail",
            reason="explicit_tmdb_detail_failed",
        )
        return None


def _load_tmdb_api_key() -> str:
    from ports.settings_provider import get_settings

    try:
        return str(getattr(get_settings(), "TMDB_API_KEY", "") or "").strip()
    except Exception:
        _warn_pre_resolve_support(
            "⚠️ 非关键异常已忽略：TMDB API KEY 获取失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.pre_resolve_support._validate_explicit_tmdb_id.load_tmdb_api_key",
            reason="tmdb_api_key_read_failed",
        )
        return ""


def _explicit_detail_candidate(detail: Dict[str, Any], explicit_tid: int, prefer_mt: str) -> CandidateShim:
    return CandidateShim(
        tmdb_id=int(explicit_tid),
        media_type=str(detail.get("media_type") or prefer_mt).strip().lower() or prefer_mt,
        title=str(detail.get("title") or "").strip(),
        year=detail.get("year"),
        rating=safe_float(detail.get("rating"), default=0.0) or 0.0,
        vote_count=safe_int(detail.get("vote_count"), default=0) or 0,
        score=1.0,
        extra=detail,
    )


def _explicit_seed_reject_traces(*, evidence_tvish: bool, media_type: str, q_title: str, conf_score: float, explicit_is_explicit: bool) -> List[str]:
    traces: List[str] = []
    if evidence_tvish and media_type == "movie":
        traces.append("pre:name_tmdb_reject_tvish_movie")
    elif q_title and conf_score < 0.72:
        traces.append("pre:name_tmdb_reject_low_title_match")
    if (not explicit_is_explicit) and q_title and conf_score < 0.82:
        traces.append("pre:name_tmdb_low_conf")
    return traces


def _build_explicit_tmdb_seed(
    *,
    explicit_tid: int,
    explicit_is_explicit: bool,
    q_title: str,
    cand: CandidateShim,
    conf_score: float,
    coverage: float,
) -> Dict[str, Any]:
    return {
        "tmdb_id": int(explicit_tid),
        "title": cand.title,
        "year": cand.year,
        "media_type": cand.media_type,
        "score": conf_score if q_title else compute_cache_seed_score(conf_score, is_explicit_id=explicit_is_explicit, has_query_title=bool(q_title)),
        "coverage": float(coverage),
        "vote_count": cand.vote_count,
        "rating": cand.rating,
        "_seed_reason": "explicit_tmdb",
    }


async def _validate_explicit_tmdb_id(
    explicit_tid: int,
    explicit_is_explicit: bool,
    q_title: str,
    q_year: Optional[int],
    prefer_mt: str,
    evidence_tvish: bool,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    """Validate explicit TMDB ID and return seed candidate if valid.

    Returns:
        Seed candidate dict or None if rejected
    """
    detail = await _fetch_explicit_tmdb_detail(explicit_tid, prefer_mt, tmdb_matcher)
    api_key = _load_tmdb_api_key()

    if api_key and not detail:
        return None
    if not (detail and str(detail.get("title") or "").strip()):
        return None

    cand = _explicit_detail_candidate(detail, explicit_tid, prefer_mt)
    conf, cov, _ = tmdb_matcher.score_candidate_meta(q_title, q_year, cand)
    conf_score = float(conf)
    reject_traces = _explicit_seed_reject_traces(
        evidence_tvish=evidence_tvish,
        media_type=cand.media_type,
        q_title=q_title,
        conf_score=conf_score,
        explicit_is_explicit=explicit_is_explicit,
    )
    for trace in reject_traces:
        _append_support_trace(decision_trace, trace)
    if reject_traces:
        return None

    _append_support_trace(decision_trace, "pre:name_tmdb_seed")
    return _build_explicit_tmdb_seed(
        explicit_tid=explicit_tid,
        explicit_is_explicit=explicit_is_explicit,
        q_title=q_title,
        cand=cand,
        conf_score=conf_score,
        coverage=float(cov),
    )


async def _resolve_from_imdb_id(
    imdb_id: str,
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    strong_tv_evidence: bool,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    """通过 IMDb ID（/find）获得一个“种子候选”（seed）。

    关键策略（防误识别）：
    - **永远不在这里做强绑定/直接 return picked**；只产生 seed，交给后续候选合并与评分决策。
    - 若 TV 证据很强（SxxExx / season_hint / 多视频等），但 /find 返回 movie：
      **视为证据冲突**，禁止注入该 seed（避免 tv→movie 锁死）。

    返回：
      - seed dict（包含 tmdb_id/media_type/title/year/score/coverage 等）或 None
    """
    from .gateways import tmdb_find_by_external_id_safe

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    try:
        found = await tmdb_find_by_external_id_safe(imdb_id, external_source="imdb_id")
    except Exception:
        _warn_pre_resolve_support(
            f"⚠️ TMDB 外部 ID 查询失败：IMDb={imdb_id}。已降级继续（不影响主流程）。"
            f"影响：本次识别将更多依赖标题/缓存/搜索结果。"
            f"建议：检查 TMDB_API_KEY、网络代理与超时配置。",
            site="share_resolver.pre_resolve_support._resolve_from_imdb_id.tmdb_find",
            reason="imdb_external_find_failed",
        )
        found = []

    if len(found) != 1:
        return None

    c0 = found[0]
    mt = str(getattr(c0, "media_type", None) or prefer_mt or "movie").strip().lower() or (prefer_mt or "movie")
    extra = getattr(c0, "extra", None) or {}
    title0 = str(extra.get("title") or extra.get("name") or getattr(c0, "title", "") or "").strip()
    year0 = getattr(c0, "year", None)
    vote_count = safe_int(extra.get("vote_count") or getattr(c0, "vote_count", 0), default=0) or 0

    _trace("pre:imdb_find_hit")

    # 证据冲突：强 TV 证据 + /find movie => 禁止注入 seed
    if strong_tv_evidence and mt == "movie":
        _trace("pre:imdb_find_conflict_tv_vs_movie")
        _warn_pre_resolve_support(
            f"⚠️ 识别证据冲突：文件/目录看起来像剧集（TV），但 IMDb /find 返回电影（movie）。已禁止自动绑定，将继续走标题/缓存/搜索（无需操作）。"  # 人话
            f"影响：可能需要人工确认或等待候选决策。"  # 影响
            f"建议：1) 检查分享目录/文件名是否混入了其他 tt 号；2) 如已确认正确 TMDB，可在标题中显式标注 tmdb:ID。"  # 建议
            f" - imdb_id={imdb_id} tmdb_id={int(getattr(c0, 'tmdb_id', 0) or 0)}",
            site="share_resolver.pre_resolve_support._resolve_from_imdb_id.conflict_guard",
            reason="imdb_tv_movie_conflict",
        )
        return None

    # 计算 seed 的基础相似度分数（用于后续合并/排序）
    sc0, cov0 = 0.0, 0.0
    try:
        cand0 = CandidateShim(
            tmdb_id=int(getattr(c0, "tmdb_id", 0) or 0),
            media_type=mt,
            title=title0,
            year=year0,
            rating=None,
            vote_count=vote_count,
            score=1.0,
            extra=extra,
        )
        sc0, cov0, _ = tmdb_matcher.score_candidate_meta(str(q_title or ""), q_year, cand0)
    except Exception:
        _warn_pre_resolve_support(
            f"⚠️ seed 候选评分失败：将使用默认分数继续，不影响主流程。"
            f"建议：如频繁出现，请检查 score_candidate_meta 的输入字段（title/year/media_type）。"
            f" - imdb_id={imdb_id} tmdb_title={title0[:40]} q_title={str(q_title or '')[:40]}",
            site="share_resolver.pre_resolve_support._resolve_from_imdb_id.score_candidate_meta",
            reason="imdb_seed_score_failed",
            exc_info=True,
        )
        sc0, cov0 = 0.0, 0.0

    tid0 = int(getattr(c0, "tmdb_id", 0) or 0)
    if tid0 <= 0:
        return None

    return {
        "tmdb_id": tid0,
        "title": title0,
        "year": year0,
        "media_type": mt,
        "score": float(sc0),
        "coverage": float(cov0),
        "vote_count": vote_count,
        "rating": None,
        "_seed": 1,
        "_seed_reason": "imdb_find_seed",
        "_seed_external_id": str(imdb_id),
    }


def _build_pre_resolve_sources(
    *,
    filename: str,
    hint_name: str,
    share_title: str,
    dir_path: List[str],
    hints2: List[str],
) -> Tuple[List[str], List[str]]:
    """Build full vs. trusted evidence source lists."""
    sources_all = [filename, hint_name, share_title, *(dir_path or []), *(hints2 or [])]
    sources_trusted = [filename, hint_name, share_title]
    return sources_all, sources_trusted


def _has_strong_tv_evidence(
    *,
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
) -> bool:
    """Whether current evidence strongly points to TV content."""
    return bool(used_season is not None or tvish or (vc_reliable and int(video_count or 0) >= 6))


def _has_tvish_evidence(
    *,
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    hints2: List[str],
    tmdb_matcher: Any,
) -> bool:
    """Include hint-level TV cues on top of strong TV evidence."""
    if _has_strong_tv_evidence(used_season=used_season, tvish=tvish, vc_reliable=vc_reliable, video_count=video_count):
        return True
    return any(tmdb_matcher.detect_tv_hint(x) for x in (hints2 or [])[:3])


def _recover_explicit_query_title(
    *,
    explicit_tid: Optional[int],
    q_title: str,
    q_year: Optional[int],
    share_title: str,
    hint_name: str,
    filename: str,
    dir_path: List[str],
    hints2: List[str],
    tmdb_explicit_re: re.Pattern,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Tuple[Optional[int], str, Optional[int]]:
    """Recover query title/year when only an explicit TMDB ID is present."""
    if not explicit_tid or q_title:
        return explicit_tid, q_title, q_year

    def _trace(x: str) -> None:
        if isinstance(decision_trace, list):
            decision_trace.append(x)

    title, year = _derive_title_year_from_evidence_without_tmdbid(
        share_title,
        hint_name,
        filename,
        dir_path,
        hints2,
        tmdb_explicit_re,
        tmdb_matcher,
    )
    if not title:
        _trace("explicit_id_no_title: fallback_to_search")
        return None, q_title, q_year

    _trace(f"explicit_id_recover_title: '{title}' y={year}")
    next_year = q_year if q_year is not None else (int(year) if year is not None else None)
    return explicit_tid, title, next_year


async def _maybe_seed_explicit_tmdb_id(
    *,
    explicit_tid: Optional[int],
    explicit_is_explicit: bool,
    q_title: str,
    q_year: Optional[int],
    prefer_mt: str,
    used_season: Optional[int],
    tvish: bool,
    vc_reliable: bool,
    video_count: int,
    hints2: List[str],
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    """Validate explicit TMDB evidence into a non-authoritative seed."""
    if not explicit_tid:
        return None

    evidence_tvish = _has_tvish_evidence(
        used_season=used_season,
        tvish=tvish,
        vc_reliable=vc_reliable,
        video_count=video_count,
        hints2=hints2,
        tmdb_matcher=tmdb_matcher,
    )
    return await _validate_explicit_tmdb_id(
        explicit_tid,
        explicit_is_explicit,
        q_title,
        q_year,
        prefer_mt,
        evidence_tvish,
        tmdb_matcher,
        decision_trace,
    )


async def _maybe_seed_imdb_id(
    *,
    sources_trusted: List[str],
    q_title: str,
    q_year: Optional[int],
    used_season: Optional[int],
    prefer_mt: str,
    strong_tv: bool,
    tmdb_matcher: Any,
    decision_trace: Optional[List[str]],
) -> Optional[Dict[str, Any]]:
    """Resolve IMDb evidence into a seed candidate when enabled."""
    imdb_id = extract_imdb_id(sources_trusted, tmdb_matcher)
    if not imdb_id:
        return None

    return await _resolve_from_imdb_id(
        imdb_id,
        q_title,
        q_year,
        used_season,
        prefer_mt,
        strong_tv,
        tmdb_matcher,
        decision_trace,
    )
