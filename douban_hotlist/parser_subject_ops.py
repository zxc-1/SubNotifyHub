from __future__ import annotations

import html as _html
import json
import re
import unicodedata
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger_adapter

from .client import validate_page_response
from .request_control import DoubanFetchError

biz = get_biz_logger_adapter(__name__)
logger = get_biz_logger_adapter(__name__)

_IMDB_LINK_RE = re.compile(r"(?is)https?://(?:www\.)?imdb\.com/title/(tt\d{7,9})")
_IMDB_LABEL_RE = re.compile(r"(?is)IMDb\s*[:：]?\s*(tt\d{7,9})")
_IMDB_RE = re.compile(r"(?i)tt\d{7,9}")
_INFO_DIV_RE = re.compile(r"(?is)<div[^>]{0,200}id=[\"']info[\"'][^>]*>(.*?)</div>")
_RE_BRACKETS = re.compile(r"[\(\[\{（【『「].*?[\)\]\}）】』」]", re.UNICODE)
_RE_SEASON_CN = re.compile(r"第\s*(\d+)\s*季", re.UNICODE)
_RE_SEASON_EN = re.compile(r"\bseason\s*(\d+)\b", re.IGNORECASE)
_RE_SEASON_SX = re.compile(r"\bS(\d{1,2})\b", re.IGNORECASE)
_RE_PUNCT = re.compile(r"[\W_]+", re.UNICODE)
_SEASON_ZH_RE = re.compile(r"(?i)(第\s*([0-9]{1,3}|[一二三四五六七八九十百两]{1,6})\s*季)")
_SEASON_EN_RE = re.compile(r"(?i)\b(?:season\s*(\d{1,3})|s(\d{1,2})\b)")
_YEAR_PAREN_RE = re.compile(r"[（(]\s*(\d{4})\s*[）)]")
_YEAR_SPAN_RE = re.compile(r"(?is)<span[^>]{0,200}class=[\"']year[\"'][^>]*>\s*[（(](\d{4})[）)]\s*</span>")
_RELEASE_Y_RE = re.compile(r"(?is)property=\"v:initialReleaseDate\"[^>]{0,300}content=\"(\d{4})[-/]")
_GENRE_RE = re.compile(r"(?is)property=[\"']v:genre[\"'][^>]{0,200}>([^<]{1,40})<")
_OG_TYPE_RE = re.compile(r"(?is)property=\"og:type\"[^>]{0,200}content=\"([^\"]{1,80})\"")

_ROMAN_SUFFIX_MAP: Dict[str, int] = {
    "Ⅰ": 1,
    "Ⅱ": 2,
    "Ⅲ": 3,
    "Ⅳ": 4,
    "Ⅴ": 5,
    "Ⅵ": 6,
    "Ⅶ": 7,
    "Ⅷ": 8,
    "Ⅸ": 9,
    "Ⅹ": 10,
}

_CHN_SUFFIX_MAP: Dict[str, int] = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
    "十一": 11,
    "十二": 12,
    "十三": 13,
    "十四": 14,
    "十五": 15,
    "十六": 16,
    "十七": 17,
    "十八": 18,
    "十九": 19,
    "二十": 20,
}


def _uniq(parts: List[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for p in parts or []:
        s = str(p or "").strip()
        if not s:
            continue
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _extract_imdb_from_info_block(html: str) -> str:
    m_info = _INFO_DIV_RE.search(html)
    if not m_info:
        return ""
    info = m_info.group(1) or ""
    m = _IMDB_LINK_RE.search(info)
    if m:
        return str(m.group(1)).lower()
    m = _IMDB_LABEL_RE.search(info)
    if m:
        return str(m.group(1)).lower()
    ids = [str(x).lower() for x in _IMDB_RE.findall(info) if x]
    return ids[0] if len(ids) == 1 else ""


def _extract_imdb_from_page_links(html: str) -> str:
    all_links = [str(x).lower() for x in _IMDB_LINK_RE.findall(html) if x]
    if not all_links:
        return ""
    if len(all_links) == 1:
        return all_links[0]

    label_pos = None
    m_lab = re.search(r"(?is)IMDb\s*[:：]", html)
    if m_lab:
        label_pos = m_lab.start()
    if label_pos is None:
        return all_links[-1]

    best = all_links[0]
    best_dist = 10**18
    for m in _IMDB_LINK_RE.finditer(html):
        tid = str(m.group(1)).lower()
        dist = abs(m.start() - label_pos)
        if dist < best_dist:
            best_dist = dist
            best = tid
    return best


def _extract_imdb_from_label(html: str) -> str:
    m = _IMDB_LABEL_RE.search(html)
    return str(m.group(1)).lower() if m else ""


def _extract_imdb_from_tokens(html: str) -> str:
    h = html.lower()
    ids = [str(x).lower() for x in _IMDB_RE.findall(h) if x]
    if not ids:
        return ""
    if len(ids) == 1:
        return ids[0]

    imdb_pos = [m.start() for m in re.finditer("imdb", h)]
    if not imdb_pos:
        return ids[-1]

    best_id = ids[0]
    best_dist = 10**18
    for m in _IMDB_RE.finditer(h):
        tid = str(m.group(0)).lower()
        p = m.start()
        dist = min(abs(p - ip) for ip in imdb_pos)
        if dist < best_dist:
            best_dist = dist
            best_id = tid
    return best_id


def extract_imdb_id_from_html(html: str) -> str:
    if not html:
        return ""
    try:
        imdb = _extract_imdb_from_info_block(html)
        if imdb:
            return imdb
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：info 块解析失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    try:
        imdb = _extract_imdb_from_page_links(html)
        if imdb:
            return imdb
    except (ValueError, TypeError, AttributeError, IndexError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：IMDb 链接提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    try:
        imdb = _extract_imdb_from_label(html)
        if imdb:
            return imdb
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：IMDb 标签提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )

    try:
        return _extract_imdb_from_tokens(html)
    except (ValueError, TypeError, AttributeError, IndexError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：IMDb ID 回退提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return ""


def normalize_title_for_tmdb_search(title: str) -> str:
    if not title:
        return ""
    t = unicodedata.normalize("NFC", str(title)).strip()
    t = _RE_BRACKETS.sub(" ", t)
    t = _RE_SEASON_CN.sub(" ", t)
    t = _RE_SEASON_EN.sub(" ", t)
    t = _RE_SEASON_SX.sub(" ", t)
    t = _RE_PUNCT.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def title_consistent(expected_title: str, resolved_name: str) -> bool:
    e = normalize_title_for_tmdb_search(expected_title or "")
    r = normalize_title_for_tmdb_search(resolved_name or "")
    e2 = re.sub(r"\s+", "", e.lower())
    r2 = re.sub(r"\s+", "", r.lower())
    if not e2 or not r2:
        return True
    if e2 in r2 or r2 in e2:
        return True
    return False


def _zh_num_to_int(s: str) -> Optional[int]:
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
                f"⚠️ 非关键异常已忽略：数字转换失败（已忽略） - s0={s0}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            return None

    m = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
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
            total += ((m.get(a, 1) if a else 1) or 1) * 10
            s0 = b
        if s0:
            total += m.get(s0, 0) or 0
    except (ValueError, TypeError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：中文数字转换失败（已忽略） - s0={s0}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None
    return total if total > 0 else None


def extract_season_and_clean_title(title: str) -> tuple[str, Optional[int]]:
    t = str(title or "").strip()
    if not t:
        return "", None

    season: Optional[int] = None
    m = _SEASON_ZH_RE.search(t)
    if m:
        season = _zh_num_to_int(m.group(2) or "")
        t = (t[: m.start()] + " " + t[m.end() :]).strip()

    if season is None:
        m2 = _SEASON_EN_RE.search(t)
        if m2:
            season = _zh_num_to_int(m2.group(1) or m2.group(2) or "")
            t = (t[: m2.start()] + " " + t[m2.end() :]).strip()

    t = _YEAR_PAREN_RE.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t, season


def _match_digit_suffix(title: str) -> tuple[str, Optional[int], Optional[str]]:
    m = re.match(r"^(.*?)[\s·\-—_]*([1-9]\d?)$", title)
    if not m:
        return title, None, None
    base = m.group(1).strip()
    n = int(m.group(2))
    if base and n <= 20:
        return base, n, "suffix_digit"
    return title, None, None


def _match_unicode_roman_suffix(title: str) -> tuple[str, Optional[int], Optional[str]]:
    for sym, n in _ROMAN_SUFFIX_MAP.items():
        if title.endswith(sym):
            base = title[: -len(sym)].strip().rstrip("·-—_")
            if base and 1 <= n <= 20:
                return base, n, "suffix_roman"
    return title, None, None


def _match_ascii_roman_suffix(title: str) -> tuple[str, Optional[int], Optional[str]]:
    ascii_map = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
    for sym, n in sorted(ascii_map.items(), key=lambda x: -len(x[0])):
        if re.search(rf"\b{re.escape(sym)}$", title):
            base = re.sub(rf"\b{re.escape(sym)}$", "", title).strip().rstrip("·-—_")
            if base and 1 <= n <= 20:
                return base, n, "suffix_roman_ascii"
    return title, None, None


def _match_chinese_suffix(title: str) -> tuple[str, Optional[int], Optional[str]]:
    for sym, n in sorted(_CHN_SUFFIX_MAP.items(), key=lambda x: -len(x[0])):
        if title.endswith(sym):
            base = title[: -len(sym)].strip().rstrip("·-—_")
            if base and 1 <= n <= 20:
                return base, n, "suffix_chn"
    return title, None, None


def infer_season_candidate_from_suffix(title: str) -> tuple[str, Optional[int], Optional[str]]:
    raw = (title or "").strip()
    if not raw:
        return raw, None, None
    if re.fullmatch(r"\d+", raw):
        return raw, None, None
    if re.search(r"(19\d{2}|20\d{2})$", raw):
        return raw, None, None

    t = raw.rstrip()
    for matcher in (_match_digit_suffix, _match_unicode_roman_suffix, _match_ascii_roman_suffix, _match_chinese_suffix):
        base, season, reason = matcher(t)
        if season:
            return base, season, reason
    return raw, None, None


def _parse_subject_year(html: str) -> Optional[int]:
    for matcher in (_YEAR_SPAN_RE, _RELEASE_Y_RE):
        m = matcher.search(html)
        if not m:
            continue
        try:
            year = int(m.group(1))
            return year if 1800 <= year <= 2199 else None
        except (ValueError, TypeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：年份提取失败（已忽略） - year_str={m.group(1)}, 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
    return None


def _parse_subject_tags(html: str) -> List[str]:
    tags: List[str] = []
    try:
        for mm in _GENRE_RE.finditer(html):
            t = str(mm.group(1) or "").strip()
            if t:
                tags.append(t)
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：标签提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    return _uniq(tags)


def _infer_subject_media_type_hint(html: str) -> str:
    for match in re.finditer(r"(?is)<meta\b[^>]*>", html):
        element = match.group()
        if not re.search(r"\bproperty=[\"']og:type[\"']", element, re.I):
            continue
        content = re.search(r"\bcontent=[\"']([^\"']+)[\"']", element, re.I)
        og = content.group(1).lower().strip() if content else ""
        mapped = {"tv": "tv", "tvshow": "tv", "video.tv_show": "tv", "video.episode": "tv", "movie": "movie", "film": "movie", "video.movie": "movie"}.get(og)
        if mapped:
            return mapped

    info = _INFO_DIV_RE.search(html)
    if info and re.search(r"(?is)(?:集数|单集片长)\s*[:：]", _strip_tags(info.group(1))):
        return "tv"
    return ""


def parse_subject_meta(html: str) -> Dict[str, Any]:
    validate_page_response(html)
    out: Dict[str, Any] = {"imdb_id": "", "year": None, "media_type_hint": "", "tags": [], "known_fields": [], "field_sources": {}}
    info = re.search(r"(?is)<div\b[^>]*\bid\s*=\s*[\"']info[\"'][^>]*>", html)
    structured = _subject_json(html)
    if not info and not structured and not (_parse_subject_year(html) and _infer_subject_media_type_hint(html)):
        raise DoubanFetchError("invalid_payload")
    out["imdb_id"] = extract_imdb_id_from_html(html)
    out["year"] = _parse_subject_year(html)
    out["tags"] = _parse_subject_tags(html)
    out["media_type_hint"] = _infer_subject_media_type_hint(html)
    known: set[str] = {field for field in ("imdb_id", "year", "media_type_hint", "tags") if out[field]}
    sources = {field: "subject_html" for field in known}
    # An empty genre element is explicit evidence; a missing element is unknown.
    if re.search(r"(?is)<(?P<tag>[a-z][a-z0-9]*)\b[^>]*\bproperty\s*=\s*[\"']v:genre[\"'][^>]*>\s*</(?P=tag)\s*>", html):
        known.add("tags")
        sources["tags"] = "subject_html"
    if structured:
        year = structured.get("year") or str(structured.get("datePublished") or "")[:4]
        if isinstance(year, (int, str)) and not isinstance(year, bool) and re.fullmatch(r"\d{4}", str(year)) and 1800 <= int(year) <= 2199:
            out["year"] = int(year)
            known.add("year")
            sources["year"] = "subject_json"
        kind = str(structured.get("type") or structured.get("@type") or "").lower()
        media_type = {"movie": "movie", "film": "movie", "tv": "tv", "tvseries": "tv", "tvshow": "tv", "tv_series": "tv"}.get(kind)
        if media_type:
            out["media_type_hint"] = media_type
            known.add("media_type_hint")
            sources["media_type_hint"] = "subject_json"
        for key in ("tags", "genres", "genre"):
            if key in structured and isinstance(structured[key], list) and all(isinstance(tag, str) for tag in structured[key]):
                out["tags"] = _uniq(structured[key])
                known.add("tags")
                sources["tags"] = "subject_json"
                break
    out["aka"] = parse_subject_aka(html)
    aliases = structured.get("aka") if structured else None
    json_aka = isinstance(aliases, list) and all(isinstance(alias, str) for alias in aliases)
    if json_aka:
        out["aka"] = _uniq(aliases)
    explicit_empty = re.search(r"(?is)又名\s*[:：]\s*(?:</span>\s*)?(?:<br\b[^>]*>|</div>)", html)
    if out["aka"] or explicit_empty or json_aka:
        known.add("aka")
        sources["aka"] = "subject_json" if json_aka else "subject_html"
    out["known_fields"] = sorted(known)
    out["field_sources"] = sources
    return out


def _subject_json(html: str) -> dict[str, Any]:
    candidates: list[Any] = [_find_next_data_json(html)]
    for match in re.finditer(r"(?is)<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", html):
        try:
            candidates.append(json.loads(match.group(1)))
        except (TypeError, ValueError):
            continue
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        root = candidate.get("props", {}).get("pageProps", candidate) if isinstance(candidate.get("props", {}), dict) else candidate
        if not isinstance(root, dict):
            continue
        subject = root.get("subject") if isinstance(root.get("subject"), dict) else root
        if (subject.get("id") and (subject.get("title") or subject.get("name"))) or str(subject.get("@type", "")).lower() in {"movie", "tvseries"}:
            return subject
    return {}


def _strip_tags(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"(?is)<[^>]{1,500}>", " ", s)
    s = _html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extend_aka_from_label(aka: List[str], html: str) -> None:
    m = re.search(r"又名\s*[:：]\s*(?:</span>\s*)?([^<]{1,2000})", html)
    if not m:
        return
    raw = _strip_tags(m.group(1))
    if not raw:
        return
    aka.extend([p.strip() for p in re.split(r"\s*/\s*", raw) if p.strip()])


def _find_next_data_json(html: str) -> Optional[dict[str, Any]]:
    if not html:
        return None
    marker = 'id="__NEXT_DATA__"'
    idx = html.find(marker)
    if idx < 0:
        idx = html.find("id='__NEXT_DATA__'")
    if idx < 0:
        return None
    try:
        gt = html.find(">", idx)
        if gt < 0:
            return None
        end = html.find("</script>", gt)
        if end < 0:
            return None
        payload = html[gt + 1 : end].strip()
        if not payload:
            return None
        return json.loads(payload)
    except (ValueError, TypeError, json.JSONDecodeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：__NEXT_DATA__ JSON 解析失败（已忽略） - 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None


def _extend_aka_from_next_data(aka: List[str], html: str) -> None:
    data = _find_next_data_json(html)
    if not data:
        return
    txt = json.dumps(data, ensure_ascii=False)
    mm = re.search(r'"aka"\s*:\s*\[(.*?)\]', txt)
    if not mm:
        return
    payload = "[" + mm.group(1) + "]"
    try:
        arr = json.loads(payload)
    except (TypeError, ValueError, json.JSONDecodeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：AKA JSON 解析失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return
    if not isinstance(arr, list) or not all(isinstance(value, str) for value in arr):
        return
    for x in arr:
        s = str(x).strip()
        if s:
            aka.append(s)


def parse_subject_aka(html: str) -> List[str]:
    if not html:
        return []
    aka: List[str] = []
    try:
        _extend_aka_from_label(aka, html)
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：parse_subject_aka 内部发生异常，已降级继续（不影响主流程）。"
            "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:parse_subject_aka",
            site="parse_subject_aka",
            exc_info=True,
        )
    try:
        _extend_aka_from_next_data(aka, html)
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：parse_subject_aka 内部发生异常，已降级继续（不影响主流程）。"
            "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:parse_subject_aka",
            site="parse_subject_aka",
            exc_info=True,
        )
    return _uniq([a for a in aka if a])


__all__ = [
    "_find_next_data_json",
    "_strip_tags",
    "extract_imdb_id_from_html",
    "extract_season_and_clean_title",
    "infer_season_candidate_from_suffix",
    "normalize_title_for_tmdb_search",
    "parse_subject_aka",
    "parse_subject_meta",
    "title_consistent",
]
