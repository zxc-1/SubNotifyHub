from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import List, Optional

from core.logging import get_biz_logger
from domain.models import NfoMeta, NfoRating

biz = get_biz_logger(__name__)


def _get_text(root: ET.Element, tag: str) -> Optional[str]:
    el = root.find(tag)
    if el is not None and el.text:
        return el.text.strip()
    return None


_TAG_PREFIXES_TO_DROP = (
    "片商:",
    "系列:",
    "导演:",
    "演员:",
    "发行:",
    "标签:",
)


def _clean_tag(text: str) -> Optional[str]:
    t = text.strip()
    for p in _TAG_PREFIXES_TO_DROP:
        if t.startswith(p):
            t = t[len(p) :].strip()
    if not t:
        return None
    if t in ("無分類", "未知", "-", "N/A"):
        return None
    return t


def _load_nfo_root(path: str) -> Optional[ET.Element]:
    if not path:
        return None
    if not os.path.isfile(path):
        biz.warn_once("⚠️ NFO 解析已跳过：NFO 文件不存在，将无法补全封面/标签等元数据。建议：请确认刮削器是否生成 NFO，或检查媒体目录结构。", 路径=path)
        return None
    try:
        return ET.parse(path).getroot()
    except Exception:
        biz.fail(
            "❌ 解析 AV NFO 失败：无法解析 XML，将跳过 NFO 元数据补全。建议检查 NFO 是否为合法 XML、编码是否正确，或重新刮削生成。", 路径=path, exc_info=True
        )
        return None


def _fill_av_basic_fields(meta: NfoMeta, root: ET.Element) -> None:
    meta.title = _get_text(root, "title")
    meta.original_title = _get_text(root, "originaltitle") or _get_text(root, "sorttitle")
    year = _get_text(root, "year")
    if year and year.isdigit():
        meta.year = int(year)
    meta.plot = _get_text(root, "plot") or _get_text(root, "originalplot")
    meta.mpaa = _get_text(root, "mpaa") or _get_text(root, "customrating")
    meta.website = _get_text(root, "website")
    meta.code = _get_text(root, "num") or _get_text(root, "id")
    meta.studio = _get_text(root, "studio") or _get_text(root, "maker") or _get_text(root, "publisher") or _get_text(root, "label")
    meta.country = _get_text(root, "country") or _get_text(root, "countrycode")


def _parse_av_actresses(root: ET.Element) -> List[str]:
    actresses: List[str] = []
    for actor in root.findall("actor"):
        name_el = actor.find("name")
        if name_el is not None and name_el.text:
            actresses.append(name_el.text.strip())
    return actresses


def _append_rating(ratings: List[NfoRating], *, source: str, value: str, max_value: Optional[float]) -> None:
    try:
        ratings.append(NfoRating(source=source, value=float(value), max_value=max_value))
    except Exception as e:
        biz.warn_once("av_nfo: 解析评分失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _parse_rating_max(max_attr: Optional[str]) -> Optional[float]:
    if not max_attr:
        return None
    try:
        return float(max_attr)
    except (ValueError, TypeError):
        biz.detail(
            "ℹ️ [NFO 评分最大值转换]失败：无法将评分最大值转换为浮点数。"
            "可能原因：max 属性值为空、非数字、或格式异常。"
            "影响：评分将没有最大值参考，可能影响评分显示的准确性",
            raw=repr(max_attr),
        )
        return None


def _parse_av_ratings(root: ET.Element) -> List[NfoRating]:
    ratings: List[NfoRating] = []
    local_rating = _get_text(root, "rating")
    critic_rating = _get_text(root, "criticrating")
    if local_rating:
        _append_rating(ratings, source="local", value=local_rating, max_value=10.0)
    if critic_rating:
        _append_rating(ratings, source="critic", value=critic_rating, max_value=100.0)

    ratings_node = root.find("ratings")
    if ratings_node is not None:
        _append_named_ratings(ratings, ratings_node)
    return ratings


def _append_named_ratings(ratings: List[NfoRating], ratings_node: ET.Element) -> None:
    for rnode in ratings_node.findall("rating"):
        value_node = rnode.find("value")
        if value_node is None or not value_node.text:
            continue
        source = (rnode.get("name") or "").strip().lower() or "unknown"
        _append_rating(ratings, source=source, value=value_node.text, max_value=_parse_rating_max(rnode.get("max")))


def _fill_av_release_date(meta: NfoMeta, root: ET.Element) -> None:
    for name in ("premiered", "releasedate", "release"):
        value = _get_text(root, name)
        if _try_set_av_release_date(meta, value):
            return


def _try_set_av_release_date(meta: NfoMeta, value: Optional[str]) -> bool:
    if not value:
        return False
    try:
        meta.release_date = datetime.strptime(value[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return True
    except Exception as e:
        biz.warn_once("av_nfo: 解析发行日期失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return False


def _fill_av_date_added(meta: NfoMeta, root: ET.Element) -> None:
    value = _get_text(root, "dateadded")
    if not value:
        return
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            meta.date_added = datetime.strptime(value[:19], fmt).replace(tzinfo=timezone.utc)
            return
        except Exception as e:
            biz.warn_once("av_nfo: 解析入库时间失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)


def _fill_av_assets(meta: NfoMeta, root: ET.Element) -> None:
    cover = _get_text(root, "cover")
    fanart = _get_text(root, "fanart") or _get_text(root, "thumb") or _get_text(root, "poster")
    trailer = _get_text(root, "trailer") or _get_text(root, "trailerurl") or _get_text(root, "trailer_url")
    if cover:
        meta.cover_url = cover
    if fanart:
        meta.fanart_file = fanart
    if trailer:
        meta.trailer_url = trailer


def _parse_av_tags(root: ET.Element) -> List[str]:
    cleaned: List[str] = []
    for node in [*root.findall("genre"), *root.findall("tag")]:
        if not node.text:
            continue
        tag = _clean_tag(node.text)
        if tag and tag not in cleaned:
            cleaned.append(tag)
    return cleaned[:12]


def parse_av_nfo(path: str) -> Optional[NfoMeta]:
    """
    解析 AV NFO，支持：
    - 基本信息：title / originaltitle / year / plot / mpaa / website / code
    - 扩展信息：ratings / studio / country / release_date / date_added / tags / cover / fanart
    """
    root = _load_nfo_root(path)
    if root is None:
        return None

    meta = NfoMeta()
    _fill_av_basic_fields(meta, root)
    meta.actresses = _parse_av_actresses(root)
    meta.ratings = _parse_av_ratings(root)
    _fill_av_release_date(meta, root)
    _fill_av_date_added(meta, root)
    _fill_av_assets(meta, root)
    meta.tags = _parse_av_tags(root)

    biz.ok("✅ 解析 AV NFO 成功：已提取 NFO 元数据字段用于封面/标签/评分等补全。无需操作。", 路径=path, 标题=meta.title)
    return meta
