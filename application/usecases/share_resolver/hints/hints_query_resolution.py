# -*- coding: utf-8 -*-
"""Title/year query resolution helpers for hint packs."""

from __future__ import annotations

import datetime
import re
from collections import Counter
from typing import Any, Callable, List, Optional


def pick_best_title_year(
    *,
    sources: List[str],
    share_title: str,
    clean_title: str,
    tmdb_matcher: Any,
    title_quality_score: Callable[[str], float],
    warn: Callable[..., None],
) -> tuple[str, Optional[int]]:
    """Choose the best title/year pair from available evidence sources."""
    best_t = ""
    best_y: Optional[int] = None
    best_sc = -1e9
    for s0 in sources:
        try:
            t0, y0, _s = tmdb_matcher.parse_title_year_from_filename(str(s0 or ""))
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            warn(
                f"⚠️ 非关键异常已忽略：标题年份解析失败（已忽略） - s0={s0}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.hints_support._pick_best_title_year.parse_title_year",
                reason="title_year_parse_failed",
            )
            continue
        if not t0:
            continue
        t0s = str(t0).strip()
        sc = title_quality_score(t0s)
        try:
            if share_title and str(s0 or "").strip() == share_title:
                sc += 14.0
            if clean_title and str(s0 or "").strip().startswith(clean_title):
                sc += 18.0
        except (ValueError, TypeError, AttributeError) as e:
            warn(
                f"⚠️ 非关键异常已忽略：share_title 比较失败（已忽略） - s0={s0}, share_title={share_title}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                site="share_resolver.hints_support._pick_best_title_year.compare_share_title",
                reason="share_title_compare_failed",
            )
        if sc > best_sc:
            best_sc = sc
            best_t = t0s
            best_y = int(y0) if y0 is not None else None
    return best_t, best_y


def derive_batch_title(
    video_file_names: List[str],
    tmdb_matcher: Any,
    *,
    warn: Callable[..., None],
    warn_adapter: Any,
) -> str:
    """Derive a stable common title from a batch of filenames."""
    batch_title = ""
    try:
        if isinstance(video_file_names, list) and len(video_file_names) >= 2:
            t_cands = []
            for nm in video_file_names[:50]:
                try:
                    t0, _y0, _ = tmdb_matcher.parse_title_year_from_filename(str(nm or ""))
                except Exception:
                    warn(
                        "⚠️ 已忽略异常并继续执行：_pick_best_title_year 内部发生异常，已降级继续（不影响主流程）。"
                        "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
                        site="share_resolver.hints_support._derive_batch_title.parse_title_year",
                        reason="batch_title_parse_failed",
                        adapter=warn_adapter,
                        exc_info=True,
                    )
                    continue
                t0 = str(t0 or "").strip()
                if t0:
                    t_cands.append(t0)
            if t_cands:
                batch_title = Counter(t_cands).most_common(1)[0][0]
    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：批量标题提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._derive_batch_title",
            reason="batch_title_derive_failed",
        )
    return batch_title


def rescue_year_from_texts(texts: List[str], *, warn: Callable[..., None]) -> Optional[int]:
    """Pick a plausible year from raw evidence texts when parser missed it."""
    try:
        yr_re = re.compile(r"(?:19\d{2}|20\d{2})")
        cands: List[int] = []
        for text in texts:
            if not text:
                continue
            for match in yr_re.findall(str(text)):
                try:
                    cands.append(int(match))
                except (ValueError, TypeError) as e:
                    warn(
                        f"⚠️ 非关键异常已忽略：年份候选提取失败（已忽略） - _m={match}, 原因={type(e).__name__}。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        site="share_resolver.hints_support._rescue_year_from_texts.year_candidate",
                        reason="year_candidate_parse_failed",
                    )
        if not cands:
            return None
        now = datetime.datetime.now().year
        cnt = Counter(cands)
        return int(sorted(cnt.items(), key=lambda kv: (-kv[1], abs(kv[0] - now)))[0][0])
    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as e:
        warn(
            f"⚠️ 非关键异常已忽略：年份选择失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            site="share_resolver.hints_support._rescue_year_from_texts",
            reason="year_select_failed",
        )
        return None


def resolve_query_title_year(
    *,
    clean_title: str,
    clean_year: Optional[int],
    share_title: str,
    filename: str,
    hint_name: str,
    dir_path: List[str],
    hints2: List[str],
    hint_text: Optional[str],
    share_url: str,
    video_file_names: List[str],
    tmdb_matcher: Any,
    title_quality_score: Callable[[str], float],
    warn: Callable[..., None],
    warn_adapter: Any,
) -> tuple[str, str, Optional[int]]:
    """Resolve batch title plus the best query title/year pair."""
    batch_title = derive_batch_title(video_file_names, tmdb_matcher, warn=warn, warn_adapter=warn_adapter)
    sources = [
        *([f"{clean_title} ({clean_year})"] if (clean_title and clean_year is not None) else []),
        share_title,
        batch_title,
        filename,
        hint_name,
        *(dir_path or []),
        *(hints2 or []),
    ]
    q_title, q_year = pick_best_title_year(
        sources=sources,
        share_title=share_title,
        clean_title=clean_title,
        tmdb_matcher=tmdb_matcher,
        title_quality_score=title_quality_score,
        warn=warn,
    )
    if q_year is None:
        q_year = rescue_year_from_texts([filename, hint_name, share_title, hint_text, share_url, *(dir_path or []), *(hints2 or [])], warn=warn)
    return batch_title, q_title, q_year
