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


def parse_av_nfo(path: str) -> Optional[NfoMeta]:
    """
    解析 AV NFO，支持：
    - 基本信息：title / originaltitle / year / plot / mpaa / website / code
    - 扩展信息：ratings / studio / country / release_date / date_added / tags / cover / fanart
    """
    if not path:
        return None

    if not os.path.isfile(path):
        biz.warn_once("⚠️ NFO 解析已跳过：NFO 文件不存在，将无法补全封面/标签等元数据。建议：请确认刮削器是否生成 NFO，或检查媒体目录结构。", 路径=path)
        return None

    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception:
        biz.fail(
            "❌ 解析 AV NFO 失败：无法解析 XML，将跳过 NFO 元数据补全。建议检查 NFO 是否为合法 XML、编码是否正确，或重新刮削生成。", 路径=path, exc_info=True
        )
        return None

    m = NfoMeta()

    # 基础字段
    m.title = _get_text(root, "title")
    m.original_title = _get_text(root, "originaltitle") or _get_text(root, "sorttitle")

    year = _get_text(root, "year")
    if year and year.isdigit():
        m.year = int(year)

    m.plot = _get_text(root, "plot") or _get_text(root, "originalplot")
    m.mpaa = _get_text(root, "mpaa") or _get_text(root, "customrating")
    m.website = _get_text(root, "website")
    m.code = _get_text(root, "num") or _get_text(root, "id")

    # 片商 / 国家
    m.studio = _get_text(root, "studio") or _get_text(root, "maker") or _get_text(root, "publisher") or _get_text(root, "label")
    m.country = _get_text(root, "country") or _get_text(root, "countrycode")

    # 演员
    actresses: List[str] = []
    for actor in root.findall("actor"):
        name_el = actor.find("name")
        if name_el is not None and name_el.text:
            actresses.append(name_el.text.strip())
    m.actresses = actresses

    # 评分：rating / criticrating
    ratings: List[NfoRating] = []
    r = _get_text(root, "rating")
    if r:
        try:
            ratings.append(NfoRating(source="local", value=float(r), max_value=10.0))
        except Exception as e:
            biz.warn_once("av_nfo: 解析评分失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    cr = _get_text(root, "criticrating")
    if cr:
        try:
            ratings.append(NfoRating(source="critic", value=float(cr), max_value=100.0))
        except Exception as e:
            biz.warn_once("av_nfo: 解析评分失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    # 评分：<ratings><rating name="javdb" max="5"><value>4.55</value>...</rating>...</ratings>
    ratings_node = root.find("ratings")
    if ratings_node is not None:
        for rnode in ratings_node.findall("rating"):
            name = (rnode.get("name") or "").strip().lower() or "unknown"
            max_attr = rnode.get("max")
            max_value = None
            if max_attr:
                try:
                    max_value = float(max_attr)
                except (ValueError, TypeError):
                    biz.detail(
                        "ℹ️ [NFO 评分最大值转换]失败：无法将评分最大值转换为浮点数。"
                        "可能原因：max 属性值为空、非数字、或格式异常。"
                        "影响：评分将没有最大值参考，可能影响评分显示的准确性",
                        raw=repr(max_attr),
                    )
            value_node = rnode.find("value")
            if value_node is not None and value_node.text:
                try:
                    val = float(value_node.text)
                    ratings.append(NfoRating(source=name, value=val, max_value=max_value))
                except Exception as e:
                    biz.warn_once("av_nfo: 解析评分失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    m.ratings = ratings

    # 发行日
    for name in ("premiered", "releasedate", "release"):
        v = _get_text(root, name)
        if v:
            try:
                m.release_date = datetime.strptime(v[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
                break
            except Exception as e:
                biz.warn_once("av_nfo: 解析发行日期失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    # 入库时间
    da = _get_text(root, "dateadded")
    if da:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                m.date_added = datetime.strptime(da[:19], fmt).replace(tzinfo=timezone.utc)
                break
            except Exception as e:
                biz.warn_once("av_nfo: 解析入库时间失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    # 封面 / fanart
    cover = _get_text(root, "cover")
    if cover:
        m.cover_url = cover

    fanart = _get_text(root, "fanart") or _get_text(root, "thumb") or _get_text(root, "poster")
    if fanart:
        m.fanart_file = fanart

    # 预告片：支持 <trailer> / <trailerurl> / <trailer_url>
    # 注意：该字段与 fanart 无关，必须独立解析，避免因 fanart 缺失导致预告片丢失。
    trailer = _get_text(root, "trailer") or _get_text(root, "trailerurl") or _get_text(root, "trailer_url")
    if trailer:
        m.trailer_url = trailer

    # 标签：genre + tag，做前缀过滤
    raw_tags: List[str] = []
    for g in root.findall("genre"):
        if g.text:
            raw_tags.append(g.text)
    for tnode in root.findall("tag"):
        if tnode.text:
            raw_tags.append(tnode.text)

    cleaned: List[str] = []
    for s in raw_tags:
        t = _clean_tag(s)
        if not t:
            continue
        if t not in cleaned:
            cleaned.append(t)
    m.tags = cleaned[:12]  # 最多 12 个

    biz.ok("✅ 解析 AV NFO 成功：已提取 NFO 元数据字段用于封面/标签/评分等补全。无需操作。", 路径=path, 标题=m.title)
    return m
