"""Stage-B owner for staged TMDB lookup."""

from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger_adapter

from .scoring import _title_quality_score
from .stage_strategy import normalize_hint_query_key as _hint_query_key
from .tmdb_stage_a import build_locked_pack

biz = get_biz_logger_adapter(__name__)
logger = get_biz_logger_adapter(__name__)


def _hint_query_key_extended(
    hint: str,
    tmdb_matcher: Any,
) -> tuple[str, int, int]:
    """Deduplicate stage-B hints by normalized query key."""
    text = str(hint or "").strip()
    if not text:
        return ("", 0, 0)
    base_key = _hint_query_key(text)
    try:
        title0, year0, _mt0 = tmdb_matcher.parse_title_year_from_filename(text)
    except Exception:
        logger.warn_once(
            "⚠️ Stage-B 去重：解析标题/年份失败：已降级继续（不影响主流程）。建议：可忽略；如频繁出现请检查文件名格式或解析器实现。",
            key="suppressed:tmdb_lookup:parse_title_year",
            exc_info=True,
        )
        title0, year0 = "", None
    title = base_key if base_key else (str(title0 or "").strip() or text)
    title = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", " ", title).strip().lower()
    year = int(year0) if isinstance(year0, int) else 0
    sm = re.search(r"(?i)\bS(\d{1,2})\b|\bSeason\s*(\d{1,2})\b", text)
    season = 0
    if sm:
        try:
            season = int(sm.group(1) or sm.group(2) or 0)
        except Exception:
            logger.warn_once(
                "⚠️ Stage-B 去重：解析季号失败：已按 0 处理。建议：如需识别季号请确保文件名包含 S01/Season 1 等标准格式。",
                key="suppressed:tmdb_lookup:parse_season",
                exc_info=True,
            )
            season = 0
    return (title, year, season)


def dedupe_stage_b_hints(
    *,
    selected_hints: List[str],
    primary_hint: str,
    tmdb_matcher: Any,
) -> List[str]:
    """Keep only one strongest non-redundant stage-B hint."""
    hs_b = [hint for hint in selected_hints if hint and hint != primary_hint]
    try:
        seen = set()
        if primary_hint:
            seen.add(_hint_query_key_extended(primary_hint, tmdb_matcher))
        uniq: list[str] = []
        for hint in hs_b:
            key = _hint_query_key_extended(hint, tmdb_matcher)
            if key in seen:
                continue
            seen.add(key)
            uniq.append(hint)
        uniq.sort(key=lambda item: _title_quality_score(str(item or "")), reverse=True)
        return uniq[:1]
    except Exception:
        logger.warn_once("⚠️ 非关键异常已忽略：stage B dedupe 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        return hs_b


async def run_stage_b(
    *,
    hs_b: List[str],
    force_mt: Optional[str],
    tmdb_matcher: Any,
) -> Dict[str, Dict[str, Any]]:
    """Run stage-B light guesses for surviving secondary hints."""
    if not hs_b:
        return {}

    sem = asyncio.Semaphore(1)

    async def _guess_one_light(hint: str) -> Tuple[str, Dict[str, Any]]:
        async with sem:
            return hint, await tmdb_matcher.guess_tmdb_from_filename(hint, force_media_type=force_mt, mode="light")

    updates: Dict[str, Dict[str, Any]] = {}
    try:
        results = await asyncio.gather(*[_guess_one_light(hint) for hint in hs_b], return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(result).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    错误=str(result),
                )
                continue
            if isinstance(result, tuple) and len(result) == 2:
                hint, guess = result
                if isinstance(guess, dict):
                    updates[str(hint)] = guess
    except Exception as e:
        logger.warn_once("stageB concurrent guess 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
    return updates


def locked_pack_from_gmap(
    *,
    gmap: Dict[str, Dict[str, Any]],
    hint_src: Dict[str, str],
    has_main_hint: bool,
    force_mt: Optional[str],
    season_hint_eff: Optional[int],
) -> Optional[Dict[str, Any]]:
    """Short-circuit on stage-B lock hits."""
    try:
        for hint, guess in (gmap or {}).items():
            try:
                if isinstance(guess, dict) and bool(guess.get("locked")) and int(guess.get("locked_tmdb_id") or 0) > 0:
                    return build_locked_pack(
                        hint=str(hint or ""),
                        guess=guess,
                        lock_stage="stage_b",
                        hint_src=hint_src,
                        has_main_hint=has_main_hint,
                        force_mt=force_mt,
                        season_hint_eff=season_hint_eff,
                    )
            except Exception:
                logger.warn_once(
                    "⚠️ Stage-B 锁定候选解析失败：已跳过该候选并继续。建议：请检查候选数据结构（locked/locked_tmdb_id）是否正确。",
                    key="suppressed:tmdb_lookup:stage_b_lock_parse_item",
                    exc_info=True,
                )
    except Exception:
        logger.warn_once(
            "⚠️ Stage-B 锁定候选扫描失败：已降级继续（不影响主流程）。建议：请检查 gmap/candidates 数据结构与上游 guess 输出。",
            key="suppressed:tmdb_lookup:stage_b_lock_scan",
            exc_info=True,
        )
    return None


__all__ = ["dedupe_stage_b_hints", "locked_pack_from_gmap", "run_stage_b"]
