from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence

if TYPE_CHECKING:
    from domain.models import MediaInfo

from core.logging import get_biz_logger
from domain.models import LocalMeta, NfoMeta, TmdbMeta
from notifier.errors import categorize_exc

biz = get_biz_logger(__name__)

_REGION_CN_HINTS = (
    "华语",
    "大陆",
    "内地",
    "港台",
    "港澳",
    "中国",
    "國",
    "国语",
    "国語",
    "普通话",
    "普通話",
    "粤语",
    "粵語",
    "台湾",
    "臺灣",
    "香港",
    "澳門",
    "澳门",
    "新加坡",
)
_REGION_JP_HINTS = ("日本", "日本語", "日剧", "日影")
_REGION_KR_HINTS = ("韩国", "韓國", "韩剧", "韓劇", "韩影", "韓影", "한국", "한국어")
_REGION_WEST_HINTS = ("欧美", "歐美", "英美")
_WESTERN_NAME_HINTS = (
    "united states",
    "usa",
    "us",
    "united kingdom",
    "uk",
    "england",
    "britain",
    "france",
    "germany",
    "italy",
    "spain",
    "canada",
    "australia",
    "europe",
    "america",
)


def _contains_any(text: str, needles: Sequence[str]) -> bool:
    return any(needle in text for needle in needles)


def _match_region_keyword(text: str) -> Optional[str]:
    if _contains_any(text, _REGION_CN_HINTS):
        return "华语"
    if _contains_any(text, _REGION_JP_HINTS):
        return "日本"
    if _contains_any(text, _REGION_KR_HINTS):
        return "韩国"
    if _contains_any(text, _REGION_WEST_HINTS):
        return "欧美"
    return None


def _match_region_code_or_name(upper: str, lower: str) -> Optional[str]:
    if upper in {"CN", "CHN", "CHI", "ZH", "HK", "HKG", "TW", "TWN", "TAIWAN", "MO", "MAC", "MACAU", "SG", "SGP", "SINGAPORE"}:
        return "华语"
    if _contains_any(lower, ("china", "chinese", "hong kong", "taiwan", "macau", "singapore")):
        return "华语"
    if upper in {"JP", "JPN", "JA"} or "japan" in lower or "japanese" in lower:
        return "日本"
    if upper in {"KR", "KOR", "KO"} or "korea" in lower or "korean" in lower:
        return "韩国"
    if re.fullmatch(r"[A-Z]{2,3}", upper):
        return "欧美"
    if _contains_any(lower, _WESTERN_NAME_HINTS):
        return "欧美"
    return None


def _append_tmdb_region_candidates(candidates: List[str], tmdb: Optional[TmdbMeta]) -> None:
    if not tmdb:
        return
    _append_str_candidates(candidates, getattr(tmdb, "origin_countries", None))
    _append_production_country_candidates(candidates, getattr(tmdb, "production_countries", None))
    _append_tmdb_language_region_hints(candidates, tmdb)


def _append_str_candidates(candidates: List[str], values: Any) -> None:
    if not isinstance(values, list):
        return
    for value in values:
        if isinstance(value, str):
            candidates.append(value)


def _append_production_country_candidates(candidates: List[str], values: Any) -> None:
    if not isinstance(values, list):
        return
    for value in values:
        if isinstance(value, str):
            candidates.append(value)
            continue
        if not isinstance(value, dict):
            continue
        iso = value.get("iso_3166_1")
        name = value.get("name")
        if iso:
            candidates.append(iso)
        if name:
            candidates.append(name)


def _append_tmdb_language_region_hints(candidates: List[str], tmdb: TmdbMeta) -> None:
    try:
        spoken_languages = getattr(tmdb, "spoken_languages", []) or []
        for lang in spoken_languages:
            if isinstance(lang, str) and lang.strip():
                candidates.append(lang)
        raw_lang = (getattr(tmdb, "raw", None) or {}).get("original_language")
        if isinstance(raw_lang, str) and raw_lang.strip():
            candidates.append(raw_lang)
    except Exception as e:
        biz.warn_once("⚠️ 获取 TMDB 语言线索失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _append_path_candidates(candidates: List[str], path: Optional[str]) -> None:
    if not path:
        return
    try:
        for part in Path(path).parts:
            candidates.append(part)
    except Exception as e:
        biz.warn_once("⚠️ 解析路径 parts 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", 错误类型=categorize_exc(e), exc=e)


def _collect_region_candidates(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    item_raw: Dict[str, Any],
) -> List[str]:
    candidates: List[str] = []

    if nfo and getattr(nfo, "country", None):
        candidates.append(str(nfo.country))

    _append_tmdb_region_candidates(candidates, tmdb)

    try:
        if getattr(local, "language", None):
            candidates.append(str(local.language))
    except Exception as e:
        biz.warn_once("⚠️ 获取本地语言字段失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    prod_locs = item_raw.get("ProductionLocations") or item_raw.get("ProductionCountries") or []
    if isinstance(prod_locs, list):
        for loc in prod_locs:
            if isinstance(loc, str):
                candidates.append(loc)

    if getattr(local, "country", None):
        candidates.append(str(local.country))
    if local.library_name:
        candidates.append(local.library_name)

    _append_path_candidates(candidates, getattr(local, "path", None))
    return candidates


def _append_path_language_hints(candidates: List[str], path: Optional[str]) -> None:
    if not path:
        return
    try:
        lowered = str(path).lower()
    except Exception as e:
        biz.warn_once("⚠️ 从路径猜测语言失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return

    def _has_token(*tokens: str) -> bool:
        return any(re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", lowered) for token in tokens)

    if any(k in lowered for k in ["mandarin", "chinese"]) or _has_token("chs", "cht", "zh"):
        candidates.append("zh")
    if "japanese" in lowered or _has_token("jpn", "ja"):
        candidates.append("ja")
    if "korean" in lowered or _has_token("kor", "ko"):
        candidates.append("ko")
    if "english" in lowered or _has_token("eng", "en"):
        candidates.append("en")


def _append_item_language_candidates(candidates: List[str], item_raw: Dict[str, Any]) -> None:
    for key in ("Language", "PreferredMetadataLanguage", "OriginalLanguage"):
        value = item_raw.get(key)
        if isinstance(value, str):
            candidates.append(value)


def _append_tmdb_spoken_languages(candidates: List[str], tmdb: Optional[TmdbMeta]) -> None:
    if not tmdb:
        return
    if tmdb.spoken_languages:
        candidates.extend(tmdb.spoken_languages)


def _append_tmdb_language_hints(candidates: List[str], tmdb: Optional[TmdbMeta]) -> None:
    if not tmdb:
        return
    try:
        original_language = (tmdb.raw or {}).get("original_language")
        if original_language:
            candidates.append(str(original_language))
        for lang in getattr(tmdb, "spoken_languages", []) or []:
            if lang:
                candidates.append(str(lang))
    except Exception as e:
        biz.warn_once("⚠️ 获取 TMDB 语言信息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _collect_language_candidates(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    item_raw: Dict[str, Any],
) -> List[str]:
    candidates: List[str] = []

    if mediainfo and mediainfo.audios:
        for audio in mediainfo.audios:
            if audio.language:
                candidates.append(audio.language)

    _append_tmdb_spoken_languages(candidates, tmdb)
    _append_item_language_candidates(candidates, item_raw)
    _append_tmdb_language_hints(candidates, tmdb)

    try:
        if getattr(local, "language", None):
            candidates.append(str(local.language))
    except Exception as e:
        biz.warn_once("⚠️ 获取本地语言信息失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    _append_path_language_hints(candidates, getattr(local, "path", None))
    return candidates


def _map_to_region_bucket_from_string(s: str) -> Optional[str]:
    """Map various country/language/path hints into a coarse region bucket.

    Returns one of: 华语 / 日本 / 韩国 / 欧美, or None when unknown.

    Notes:
    - This is intentionally heuristic and biased towards the buckets used by v40 UI/TG.
    - When a string looks like a non-Asian country code/name (US/FR/DE/IN...), we treat it as 欧美.
    """
    if not s:
        return None

    t = str(s).strip()
    if not t:
        return None

    upper = t.upper()
    lower = t.lower()

    return _match_region_keyword(t) or _match_region_code_or_name(upper, lower)


def _guess_region_bucket(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    nfo: Optional[NfoMeta],
    item_raw: Dict[str, Any],
) -> Optional[str]:
    """
    综合 NFO / TMDB / Emby JSON / 库名 / 路径，猜测地区桶：
    - 华语
    - 日本
    - 韩国
    - 欧美

    有一个命中就返回，全部猜不到就返回 None。
    """

    candidates = _collect_region_candidates(local, tmdb, nfo, item_raw)

    # 依次尝试所有候选字符串，找到第一个命中的桶就返回
    for txt in candidates:
        bucket = _map_to_region_bucket_from_string(txt)
        if bucket:
            return bucket

    # 兜底：如果看起来是英语环境，默认归到 欧美，避免 UI 出现大量『未知地区』
    try:
        for txt in candidates:
            s = str(txt or "").lower()
            if s in {"en", "eng", "english"} or "english" in s:
                return "欧美"
    except Exception as e:
        biz.warn_once("⚠️ 英语环境兜底检测失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    return None


def _map_language_from_string(s: str) -> Optional[str]:
    """
    把各种语言表示（代码/英文/中文）映射成：中文 / 日语 / 韩语 / 英语 之一。
    映射不了就返回 None。
    """
    if not s:
        return None

    text = s.strip()
    if not text:
        return None

    lower = text.lower()

    # 1) 中文（各种写法）
    if any(k in lower for k in ["zh", "zho", "chi", "chs", "cht", "chinese", "mandarin"]):
        return "中文"
    if any(k in text for k in ["国语", "国語", "普通话", "普通話", "粤语", "粵語"]):
        return "中文"

    # 2) 日语
    if any(k in lower for k in ["ja", "jpn", "japanese"]):
        return "日语"
    if any(k in text for k in ["日语", "日文", "日本語"]):
        return "日语"

    # 3) 韩语
    if any(k in lower for k in ["ko", "kor", "korean"]):
        return "韩语"
    if any(k in text for k in ["韩语", "韓語", "韩国语", "한국어"]):
        return "韩语"

    # 4) 英语
    if any(k in lower for k in ["en", "eng", "english"]):
        return "英语"
    if "英语" in text or "英文" in text:
        return "英语"

    return None


def _guess_language(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    item_raw: Dict[str, Any],
) -> Optional[str]:
    """
    综合 MediaInfo / TMDB / Emby JSON，猜测主要音轨语言：
    返回：中文 / 日语 / 韩语 / 英语 之一，或 None。
    """

    # 1) 如果已经有 language，就不要覆盖（给你以后从 Emby 直接填预留）
    if getattr(local, "language", None):
        mapped = _map_language_from_string(local.language)
        return mapped or local.language

    candidates = _collect_language_candidates(local, tmdb, mediainfo, item_raw)

    for c in candidates:
        lang = _map_language_from_string(c)
        if lang:
            return lang

    return None
