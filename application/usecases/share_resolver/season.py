"""Season inference helpers for share TMDB resolver.

Pure functions.

Regression note (vs 1.5.8):
- Older code accepted Chinese numerals like “第二季/第五季”.
- The refactor in 1.6.x accidentally only matched digits (“第2季”), causing
  season hints to be dropped and TV subscriptions to fall back to "全季".

This module restores Chinese numeral support.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from core.logging import get_biz_logger_adapter
from core.suppress import suppress

logger = get_biz_logger_adapter(__name__)


@dataclass(frozen=True)
class SeasonGuess:
    """Season inference result with explainability.

    level:
      - explicit: explicit season markers (S01/Season 1/第X季)
      - weak: loose fallback (e.g. LokiS01 glued without separators)
      - none: no season inferred
    source:
      A short human-readable description of where the season came from.
    """

    season: Optional[int]
    level: str
    source: str


# Season markers (best-effort):
# - S01 / S1 / Season 1
# - 第1季 / 第01季 / 第二季 / 第五季
_SEASON_RE = re.compile(r"\b(?:S|Season)\s*[._-]?(\d{1,2})(?:[EP]\d{1,3})?\b", re.IGNORECASE)
_CN_SEASON_RE = re.compile(r"第\s*([0-9]{1,3}|[一二三四五六七八九十百两〇零]{1,6})\s*季", re.UNICODE)

# Guard: avoid false-positive seasons from audio channel tags such as "DTS5.1".
# Note: many release names use dot as separator, so we cannot rely on word boundaries.
_AUDIO_GUARD_RE = re.compile(r"(?i)DTS(?:[-._ ]?HD(?:[-._ ]?MA)?)?\s*\d{1,2}(?:\.\d)?")


def _strip_audio_tokens(text: str) -> str:
    """Remove common audio tokens that can create fake 'S\\d' season hits (e.g. DTS5.1)."""
    try:
        return _AUDIO_GUARD_RE.sub(" ", str(text or ""))
    except Exception as e:
        return suppress(site="share_resolver/season:strip_audio_tokens", exc=e, fallback=str(text or ""))


def _has_explicit_season_marker(texts: List[str]) -> bool:
    """Whether texts contain explicit season markers (NOT counting the loose fallback S\\d)."""
    for raw in texts or []:
        t = _strip_audio_tokens(str(raw or "").strip())
        if not t:
            continue
        if _SEASON_RE.search(t):
            return True
        if _CN_SEASON_RE.search(t):
            return True
    return False


def _zh_num_to_int(s: str) -> Optional[int]:
    """Very small Chinese numeral -> int converter (1..199).

    Supports: 一二三四五六七八九十百两〇零 and arabic digits.
    """
    if not s:
        return None
    s0 = str(s).strip()
    if not s0:
        return None
    if s0.isdigit():
        try:
            v = int(s0)
            return v if v > 0 else None
        except (ValueError, TypeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：数字字符串转换失败（已忽略） - s0={s0}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            return None

    m = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }

    # "十" special cases
    if s0 == "十":
        return 10

    total = 0
    try:
        if "百" in s0:
            a, b = s0.split("百", 1)
            total += (m.get(a, 0) or 0) * 100
            s0 = b
        if "十" in s0:
            a, b = s0.split("十", 1)
            # "十X" means 10+X; "二十" means 20; "二十三" means 23
            total += ((m.get(a, 1) if a else 1) or 1) * 10
            s0 = b
        if s0:
            total += m.get(s0, 0) or 0
    except (ValueError, TypeError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：中文数字转换失败（已忽略） - s={s!r}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None

    return total if total > 0 else None


def _infer_season_from_texts(texts: List[str]) -> Optional[int]:
    """Backward-compatible wrapper returning only the season number (if any)."""
    return _infer_season_guess_from_texts(texts).season


def _collect_audio_hits(texts: List[str]) -> List[str]:
    hits: List[str] = []
    for raw in texts or []:
        try:
            raw_text = str(raw or "")
        except Exception as e:
            suppress(site="share_resolver/season:str_raw", exc=e, fallback="")
            raw_text = ""
        if not raw_text:
            continue
        try:
            hits.extend([x.strip() for x in (_AUDIO_GUARD_RE.findall(raw_text) or []) if str(x).strip()])
        except Exception as e:
            suppress(site="share_resolver/season:audio_guard_findall", exc=e, fallback=None)
    return hits


def _guess_explicit_season(text: str) -> Optional[SeasonGuess]:
    match = _SEASON_RE.search(text)
    if match:
        try:
            season = int(match.group(1))
            if 0 < season <= 60:
                return SeasonGuess(season=season, level="explicit", source=f"显式季标记:{match.group(0)}")
        except (ValueError, TypeError, AttributeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：季数解析失败（已忽略） - text={text!r}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

    match = _CN_SEASON_RE.search(text)
    if not match:
        return None
    season = _zh_num_to_int(match.group(1) or "")
    if season is not None and 0 < season <= 60:
        return SeasonGuess(season=season, level="explicit", source=f"显式季标记:{match.group(0)}")
    return None


def _guess_weak_season(text: str) -> Optional[SeasonGuess]:
    match = re.search(r"S(\d{1,2})", text, re.IGNORECASE)
    if not match:
        return None
    try:
        season = int(match.group(1))
        if not (0 < season <= 60):
            return None
        end = match.end(1)
        if end < len(text) and text[end] == "." and (end + 1 < len(text) and text[end + 1].isdigit()):
            if (end + 2 >= len(text)) or (not text[end + 2].isdigit()):
                return None
        return SeasonGuess(season=season, level="weak", source=f"粘连季推断:{match.group(0)}")
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：季数解析失败（已忽略） - text={text!r}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None


def _infer_season_guess_from_texts(texts: List[str]) -> SeasonGuess:
    """Best-effort season inference from filenames/dir names.

    Returns SeasonGuess with level+source for human-readable logs.
    """
    # Record any audio-channel tokens we filtered out, so the caller can log it.
    audio_hits = _collect_audio_hits(texts)

    for raw in texts or []:
        t0 = str(raw or "")
        t = _strip_audio_tokens(t0).strip()
        if not t:
            continue

        explicit = _guess_explicit_season(t)
        if explicit is not None:
            return explicit

        weak = _guess_weak_season(t)
        if weak is not None:
            return weak

    if audio_hits:
        # Tell the user we explicitly filtered audio tokens to avoid fake seasons.
        _uniq = list(dict.fromkeys(audio_hits))
        return SeasonGuess(season=None, level="none", source=f"音轨已过滤:{'|'.join(_uniq[:3])}")
    return SeasonGuess(season=None, level="none", source="无")
