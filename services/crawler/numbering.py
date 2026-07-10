from __future__ import annotations

import re
from typing import Any

_FC2_RE = re.compile(r"\bFC2[\s_-]*(?:PPV[\s_-]*)?(\d{5,9})\b", re.IGNORECASE)
_STANDARD_RE = re.compile(r"\b([A-Z]{2,8})[\s_-]*(\d{2,6})\b", re.IGNORECASE)
_TITLE_NOISE_RE = re.compile(
    r"\b(?:4k|8k|2160p|1080p|720p|480p|uhd|fhd|hd|uncensored)\b|中文字幕|中字|字幕|无码",
    re.IGNORECASE,
)


def extract_number(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""

    fc2_match = _FC2_RE.search(text)
    if fc2_match:
        return f"FC2-PPV-{fc2_match.group(1)}"

    standard_match = _STANDARD_RE.search(text)
    if not standard_match:
        return ""
    prefix = standard_match.group(1).upper()
    digits = standard_match.group(2)
    if prefix == "FC":
        return ""
    return f"{prefix}-{_normalize_digits(digits)}"


def _normalize_digits(digits: str) -> str:
    # 去掉过量前导零后保底三位：DASS-00914 → 914、DASS-00001 → 001（片商真实三位补零不被误缩成个位）。
    # x1080x 等站惯用五位补零，与官方三位/无零写法归一到同一番号，达成去重。
    return str(int(digits)).zfill(3)


_NUMBER_SEP_RE = re.compile(r"[,，、/|;；]+")
# 存量归一专用：仅整串精确匹配才处理，避免误吞多段/带后缀番号。
_FC2_FULL_RE = re.compile(r"^FC2[\s_-]*(?:PPV[\s_-]*)?(\d{5,9})(.*)$", re.IGNORECASE)
_STANDARD_FULL_RE = re.compile(r"^([A-Za-z]{2,8})[\s_-]*(\d{2,6})$")


def canonicalize_number(value: object) -> str:
    """存量 number 归一：取首个 alias 后做保守规范化，用于回填历史数据。

    与 extract_number（从任意文本“提取”番号、会跳过前缀取中间段）不同，这里只对
    “整串即单段标准番号”或“FC2 前缀番号”做归一，多段（ROSELIP-FETISH-…）、带站点
    前缀/后缀（C0930-KI…、MDSR-0005-3）整串不匹配即原样返回，绝不丢段或换前缀。
    """
    raw = str(value or "").strip()
    if not raw:
        return ""
    first = _NUMBER_SEP_RE.split(raw)[0].strip()
    if not first:
        return ""
    fc2 = _FC2_FULL_RE.match(first)
    if fc2:
        # 统一前缀为 FC2-PPV-，保留尾部分片标记（-GW 等），不丢信息。
        return f"FC2-PPV-{fc2.group(1)}{fc2.group(2)}"
    std = _STANDARD_FULL_RE.match(first)
    if std and std.group(1).upper() != "FC":
        return f"{std.group(1).upper()}-{_normalize_digits(std.group(2))}"
    return first


def _clean_title_key(value: Any) -> str:
    text = str(value or "").strip()
    text = _TITLE_NOISE_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def group_key_for_article(*, number: object = "", title: object = "") -> str:
    normalized_number = extract_number(number)
    if normalized_number:
        return f"n:{normalized_number.lower()}"

    title_number = extract_number(title)
    if title_number:
        return f"n:{title_number.lower()}"

    return f"t:{_clean_title_key(title)}"
