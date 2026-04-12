from __future__ import annotations

import re
from re import Pattern

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def normalize_message_text(text: str) -> str:
    text = str(text or "")
    if not text:
        return ""
    for ch in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        text = text.replace(ch, "")
    return text.replace("\r", " ").replace("\n", " ").replace("\t", " ")


def clean_hint_text(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    text = re.sub(r"[\[\]【】()（）<>《》{}]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_hint_text_raw(text: str, *, preserve_structural_blanks: bool = False) -> str:
    text = text or ""
    if not text.strip():
        return ""
    try:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = re.sub(r"[\[\]【】()（）<>《》{}]", " ", text)
        lines: list[str] = []
        blank_pending = False
        for line in text.split("\n"):
            cleaned = re.sub(r"[ \t]+", " ", str(line or "")).strip()
            if cleaned:
                if preserve_structural_blanks and blank_pending:
                    lines.append("")
                    blank_pending = False
                lines.append(cleaned)
            elif preserve_structural_blanks:
                blank_pending = True
        return "\n".join(lines)
    except Exception:
        biz.detail(
            "ℹ️ 提示文本(raw)清洗失败：无法在保留换行的情况下规范化提示文本。可能原因：正则处理异常或文本编码异常。影响：清洗标题/年份提取可能降级",
            exc_info=True,
        )
        return (text or "").strip()


def extract_hint_texts(
    *,
    raw: str,
    normalized: str,
    url_re: Pattern[str],
    tmdb_explicit_re: Pattern[str],
    tmdb_re: Pattern[str],
) -> tuple[str, str]:
    try:
        base_norm = url_re.sub(" ", normalized)
        base_norm = tmdb_explicit_re.sub(" ", base_norm)
        base_norm = tmdb_re.sub(" ", base_norm)

        # raw hint 需要保住 URL 剥离后留下的结构性换行，避免 URL-first/title-next 被压平成一行
        base_raw = url_re.sub("\n", raw)
        base_raw = tmdb_explicit_re.sub(" ", base_raw)
        base_raw = tmdb_re.sub(" ", base_raw)
        hint_text_raw = clean_hint_text_raw(base_raw, preserve_structural_blanks=True)

        hint_text = re.sub(r"\s+", " ", base_norm).strip()
        hint_text = clean_hint_text(hint_text)
        return hint_text, hint_text_raw
    except Exception:
        biz.detail(
            "ℹ️ 提取提示文本时出错：无法从消息中提取用于 TMDB 匹配的提示文本。可能原因：正则替换失败或文本格式异常。影响：TMDB 自动识别可能不准确",
            exc_info=True,
        )
        return "", ""
