from __future__ import annotations

import re
from typing import Optional, Tuple

from core.logging import get_biz_logger, get_biz_logger_adapter

from .tmdb_norm import normalize_title

logger = get_biz_logger_adapter(__name__)
biz = get_biz_logger(__name__)


# Optional: guessit (industry-grade release name parser).
# Loaded lazily to avoid import-time overhead/log noise.
_guessit = None
_guessit_tried = False


def _ensure_guessit():
    global _guessit, _guessit_tried
    if _guessit_tried:
        return _guessit
    _guessit_tried = True
    try:
        from guessit import guessit as g  # type: ignore

        _guessit = g
    except ImportError:  # pragma: no cover
        _guessit = None
    return _guessit


_YEAR_RE = re.compile(r"(?:19\d{2}|20\d{2})")

# Season markers (best-effort):
_SXX_RE = re.compile(r"\bS(\d{1,2})(?:\b|E\d{1,3}\b)", re.IGNORECASE)
_SEASON_WORD_RE = re.compile(r"\bSeason\s*[._-]?(\d{1,2})\b", re.IGNORECASE)
_CN_SEASON_RE = re.compile(r"第\s*(\d{1,2})\s*季")
_EXX_RE = re.compile(r"\bE(\d{1,3})\b", re.IGNORECASE)
_EP_WORD_RE = re.compile(r"\bEP\s*(\d{1,3})\b", re.IGNORECASE)
_CN_EP_RE = re.compile(r"第\s*(\d{1,3})\s*(?:集|話|话)")
_TV_HINT_WORDS = re.compile(
    r"(全集|全\d+集|完结|完結|更新至|第\d+集|第\d+话|番外|(?:\bOVA\b)|(?:\bSP\b)|Series|Season|S\d{1,2}E\d{1,3})",
    re.IGNORECASE,
)

# Remove @handles and #tags from TV-hint detection to avoid false positives
# like "@Lsp115" triggering "SP".
_HANDLE_TAG_RE = re.compile(r"[@#][^\s]+")


def _basename_without_extension(name: str) -> str:
    base = (name or "").rsplit("/", 1)[-1]
    base = base.rsplit("\\", 1)[-1]
    return ".".join(base.split(".")[:-1]) if "." in base else base


def _first_match(base: str, regexes: tuple[re.Pattern[str], ...]):
    for rx in regexes:
        match = rx.search(base)
        if match:
            return match
    return None


def _parse_int_match(match, *, label: str) -> Optional[int]:
    if not match:
        return None
    try:
        return int(match.group(1) if label == "season" else match.group(0))
    except (ValueError, TypeError) as e:
        biz.detail(f"{label}解析失败 - 匹配值={match.group(0)!r}, 原因={type(e).__name__}")
        return None


def _candidate_before(base: str, match) -> str:
    if match and match.start() > 0:
        return base[: match.start()].strip(" ._-[](){}")
    return ""


def _inner_bracket_candidates(base: str) -> str:
    inner = re.findall(r"\[([^\]]+)\]|\(([^\)]+)\)|\{([^\}]+)\}", base)
    return " ".join((a or b or c or "").strip() for a, b, c in inner if (a or b or c or "").strip())


def _finalize_title_candidate(candidate: str, *, year: Optional[int]) -> str:
    title = normalize_title(candidate)
    title = _SXX_RE.sub(" ", title)
    title = _SEASON_WORD_RE.sub(" ", title)
    title = _CN_SEASON_RE.sub(" ", title)
    if year:
        title = re.sub(str(year), " ", title)
    return re.sub(r"\s+", " ", title).strip()


def _is_bad_before_year_title(title: str) -> bool:
    value = (title or "").strip()
    if not value or len(value) < 2:
        return True
    if re.fullmatch(r"[A-Za-z]", value) or re.fullmatch(r"\d{1,4}", value):
        return True
    if re.fullmatch(r"[Ss]\s*\d{1,2}", value) or re.fullmatch(r"season\s*\d{1,2}", value, flags=re.I):
        return True

    tokens = value.lower().split()
    junk = {"s", "season", "ep", "episode", "e", "complete", "全集", "完结", "合集", "更新"}
    only_junk = tokens and all((re.fullmatch(r"s\d{1,2}", x) or re.fullmatch(r"e\d{1,3}", x) or x in junk) for x in tokens)
    return bool(only_junk or not re.search(r"[A-Za-z\u4e00-\u9fff]", value))


def _candidate_quality(
    title: str,
    *,
    season: Optional[int],
    before_year_final: str,
    before_season_final: str,
    before_episode_final: str,
) -> float:
    if not title:
        return 0.0
    cjk = len(re.findall(r"[\u4e00-\u9fff]", title))
    alpha = len(re.findall(r"[A-Za-z]", title))
    tokens = len(title.split())
    quality = min(10, tokens) * 0.15 + min(30, cjk) * 0.03 + min(60, alpha) * 0.01 + min(60, len(title)) * 0.002
    if before_year_final and title == before_year_final and len(title) >= 2:
        quality += 0.22
    if season is not None and before_season_final and title == before_season_final and len(title) >= 2:
        quality += 0.35
    if season is not None and before_episode_final and title == before_episode_final and len(title) >= 2:
        quality += 0.28
    return quality


def _prefer_before_year(base: str, before_year_final: str, year: Optional[int]) -> bool:
    if not year or not before_year_final or _is_bad_before_year_title(before_year_final):
        return False
    has_cjk_any = bool(re.search(r"[\u4e00-\u9fff]", base))
    has_cjk_before = bool(re.search(r"[\u4e00-\u9fff]", before_year_final))
    return not (has_cjk_any and not has_cjk_before)


def _build_title_candidates(base: str, year: Optional[int], season_match, episode_match, year_match) -> tuple[list[str], str, str, str]:
    cand_before_year = _candidate_before(base, year_match)
    cand_before_season = _candidate_before(base, season_match)
    cand_before_episode = _candidate_before(base, episode_match)
    cand_no_brackets = re.sub(r"\[[^\]]*\]|\([^\)]*\)|\{[^\}]*\}", " ", base)

    candidates = []
    for candidate in (cand_before_season, cand_before_episode, cand_before_year):
        if candidate:
            candidates.append(_finalize_title_candidate(candidate, year=year))
    candidates.extend(
        [
            _finalize_title_candidate(cand_no_brackets, year=year),
            _finalize_title_candidate(base, year=year),
            _finalize_title_candidate(_inner_bracket_candidates(base), year=year),
        ]
    )
    return (
        candidates,
        _finalize_title_candidate(cand_before_year, year=year) if cand_before_year else "",
        _finalize_title_candidate(cand_before_season, year=year) if cand_before_season else "",
        _finalize_title_candidate(cand_before_episode, year=year) if cand_before_episode else "",
    )


def parse_title_year_from_filename(name: str) -> Tuple[str, Optional[int], Optional[int]]:
    """Return (title, year, season).

    Notes:
      - season is best-effort parsed from Sxx markers (tv hints)
      - year is extracted from any 4-digit 19xx/20xx substring
      - for titles, we try a few variants because some releases put the real title in []/()
    """
    base = _basename_without_extension(name)
    season_match = _first_match(base, (_SXX_RE, _SEASON_WORD_RE, _CN_SEASON_RE))
    episode_match = _first_match(base, (_EXX_RE, _EP_WORD_RE, _CN_EP_RE))
    year_match = _YEAR_RE.search(base)
    season = _parse_int_match(season_match, label="season")
    year = _parse_int_match(year_match, label="年份")

    candidates, before_year_final, before_season_final, before_episode_final = _build_title_candidates(base, year, season_match, episode_match, year_match)
    if _prefer_before_year(base, before_year_final, year):
        return before_year_final, year, season
    if season is not None and before_season_final and not _is_bad_before_year_title(before_season_final):
        return before_season_final, year, season
    if season is not None and before_episode_final and not _is_bad_before_year_title(before_episode_final):
        return before_episode_final, year, season

    best_title = max(
        candidates,
        key=lambda title: _candidate_quality(
            title,
            season=season,
            before_year_final=before_year_final,
            before_season_final=before_season_final,
            before_episode_final=before_episode_final,
        ),
    )
    return best_title, year, season


def detect_tv_hint(raw: str, season: Optional[int] = None) -> bool:
    """Heuristic TV hint detector (best-effort).

    This function is called in hot paths; it must never raise.
    When regex-based normalization fails (extremely rare), we keep the raw
    string and log a de-duplicated warning for troubleshooting.
    """

    if season is not None:
        return True
    s = (raw or "").strip()
    if not s:
        return False

    # Strip handles/tags to avoid false positives from channel names.
    try:
        s = _HANDLE_TAG_RE.sub(" ", s)
        s = re.sub(r"\s+", " ", s).strip()
    except Exception as e:
        # best-effort only; keep original input but留下可见痕迹
        try:
            from core.suppress import suppress

            suppress(site="tmdb_guess:detect_tv_hint:strip_handles", exc=e, fallback=None)
        except Exception:
            # suppress() 也可能因极端环境失败：仍需保证本函数不抛异常
            s = (raw or "").strip()

    if _SXX_RE.search(s) or _SEASON_WORD_RE.search(s) or _CN_SEASON_RE.search(s):
        return True
    if _EXX_RE.search(s) or _EP_WORD_RE.search(s) or _CN_EP_RE.search(s):
        return True
    if _TV_HINT_WORDS.search(s):
        return True
    return False


def has_tv_hints(raw: str) -> bool:
    s = (raw or "").strip()
    if not s:
        return False
    if _SXX_RE.search(s) or _SEASON_WORD_RE.search(s) or _CN_SEASON_RE.search(s):
        return True
    if _EXX_RE.search(s) or _EP_WORD_RE.search(s) or _CN_EP_RE.search(s):
        return True
    if _TV_HINT_WORDS.search(s):
        return True
    return False
