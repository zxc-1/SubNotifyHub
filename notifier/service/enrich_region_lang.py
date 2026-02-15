from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from domain.models import MediaInfo

from core.logging import get_biz_logger
from notifier.errors import categorize_exc
from notifier.models import LocalMeta, NfoMeta, TmdbMeta

biz = get_biz_logger(__name__)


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

    # ---- explicit keywords first ----
    if any(
        k in t
        for k in [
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
        ]
    ):
        return "华语"
    if any(k in t for k in ["日本", "日本語", "日剧", "日影"]):
        return "日本"
    if any(k in t for k in ["韩国", "韓國", "韩剧", "韓劇", "韩影", "韓影", "한국", "한국어"]):
        return "韩国"
    if any(k in t for k in ["欧美", "歐美", "英美"]):
        return "欧美"

    # ---- ISO codes / common english names ----
    # Chinese world
    if upper in {"CN", "CHN", "CHI", "ZH"}:
        return "华语"
    if upper in {"HK", "HKG"}:
        return "华语"
    if upper in {"TW", "TWN", "TAIWAN"}:
        return "华语"
    if upper in {"MO", "MAC", "MACAU"}:
        return "华语"
    if upper in {"SG", "SGP", "SINGAPORE"}:
        return "华语"
    if any(k in lower for k in ["china", "chinese", "hong kong", "taiwan", "macau", "singapore"]):
        return "华语"

    # Japan
    if upper in {"JP", "JPN", "JA"} or "japan" in lower or "japanese" in lower:
        return "日本"

    # Korea
    if upper in {"KR", "KOR", "KO"} or "korea" in lower or "korean" in lower:
        return "韩国"

    # If it looks like a country code/name and is not one of above, bucket to 欧美.
    # - 2-letter/3-letter uppercase codes
    if re.fullmatch(r"[A-Z]{2,3}", upper):
        return "欧美"

    # - common western hints
    if any(
        k in lower
        for k in [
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
        ]
    ):
        return "欧美"

    return None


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

    # 收集所有可能的“线索字符串”，按优先级排序
    candidates: List[str] = []

    # 1) NFO 的 country（AV 场景下最靠谱）
    if nfo and getattr(nfo, "country", None):
        candidates.append(str(nfo.country))

    # 2) TMDB 国家信息（尽量兼容不同字段名）
    if tmdb:
        # origin_country: List[str]，例如 ["KR"]
        origin_countries = getattr(tmdb, "origin_countries", None)
        if origin_countries:
            for oc in origin_countries:
                if isinstance(oc, str):
                    candidates.append(oc)
        # production_countries: List[dict{name, iso_3166_1}] 或 List[str]
        prod_countries = getattr(tmdb, "production_countries", None)
        if prod_countries:
            for pc in prod_countries:
                if isinstance(pc, str):
                    candidates.append(pc)
                elif isinstance(pc, dict):
                    name = pc.get("name")
                    iso = pc.get("iso_3166_1")
                    if iso:
                        candidates.append(iso)
                    if name:
                        candidates.append(name)

    # 2.5) 语言线索（当国家字段缺失时兜底）
    try:
        if tmdb:
            # spoken_languages 可能是英文名或本地化名
            for lang in getattr(tmdb, "spoken_languages", []) or []:
                if isinstance(lang, str) and lang.strip():
                    candidates.append(lang)
            raw_lang = (getattr(tmdb, "raw", None) or {}).get("original_language")
            if isinstance(raw_lang, str) and raw_lang.strip():
                candidates.append(raw_lang)
    except Exception:
        biz.detail("⚠️ 获取 TMDB 语言线索失败", exc_info=True)

    try:
        if getattr(local, "language", None):
            candidates.append(str(local.language))
    except Exception:
        biz.detail("⚠️ 获取本地语言字段失败", exc_info=True)
    # 3) Emby JSON 中的 ProductionLocations / 其它字段
    prod_locs = item_raw.get("ProductionLocations") or item_raw.get("ProductionCountries") or []
    if isinstance(prod_locs, list):
        for loc in prod_locs:
            if isinstance(loc, str):
                candidates.append(loc)

    # 4) LocalMeta 自身的 country
    if getattr(local, "country", None):
        candidates.append(str(local.country))

    # 5) 库名 / 路径里的中文关键字（兜底）
    if local.library_name:
        candidates.append(local.library_name)
    if local.path:
        try:
            p = Path(local.path)
            # 把路径的各级目录名都当成候选
            for part in p.parts:
                candidates.append(part)
        except Exception as e:
            biz.detail("⚠️ 解析路径 parts 失败", 错误类型=categorize_exc(e), exc_info=True)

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
    except Exception:
        biz.detail("⚠️ 英语环境兜底检测失败", exc_info=True)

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

    candidates: List[str] = []

    # 2) MediaInfo 音轨语言（优先）
    if mediainfo and mediainfo.audios:
        for a in mediainfo.audios:
            if a.language:
                candidates.append(a.language)

    # 3) TMDB spoken_languages（iso 639-1）
    if tmdb and tmdb.spoken_languages:
        candidates.extend(tmdb.spoken_languages)

    # 4) Emby JSON 里的语言字段（兜底）
    for key in ("Language", "PreferredMetadataLanguage", "OriginalLanguage"):
        val = item_raw.get(key)
        if isinstance(val, str):
            candidates.append(val)

    # 依次尝试所有候选字符串
    # extra language/location hints
    try:
        if tmdb:
            # TMDB original language code (movie: original_language, tv: original_language)
            ol = None
            try:
                ol = (tmdb.raw or {}).get("original_language")
            except Exception:
                biz.detail("⚠️ 获取 TMDB original_language 失败", exc_info=True)
                ol = None
            if ol:
                candidates.append(str(ol))
            # Spoken languages may contain names (e.g. English/Chinese)
            for lang in getattr(tmdb, "spoken_languages", []) or []:
                if lang:
                    candidates.append(str(lang))
    except Exception:
        biz.detail("⚠️ 获取 TMDB 语言信息失败", exc_info=True)

    try:
        # Local language hint (may be like 中文/英语/日语)
        if getattr(local, "language", None):
            candidates.append(str(local.language))
    except Exception:
        biz.detail("⚠️ 获取本地语言信息失败", exc_info=True)

    try:
        # Filename/path hints (common tags: CHS/CHT/JPN/KOR/ENG)
        if getattr(local, "path", None):
            s = str(local.path).lower()
            if any(k in s for k in ["chs", "cht", "mandarin", "chinese", "zh"]):
                candidates.append("zh")
            if any(k in s for k in ["jpn", "japanese", "ja"]):
                candidates.append("ja")
            if any(k in s for k in ["kor", "korean", "ko"]):
                candidates.append("ko")
            if any(k in s for k in ["eng", "english", "en"]):
                candidates.append("en")
    except Exception:
        biz.detail("⚠️ 从路径猜测语言失败", exc_info=True)

    for c in candidates:
        lang = _map_language_from_string(c)
        if lang:
            return lang

    return None
