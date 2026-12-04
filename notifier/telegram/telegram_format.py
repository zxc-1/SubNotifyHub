from __future__ import annotations

import bisect
import re
from typing import List, Optional, Tuple

from core.logging import get_biz_logger

from .types import FormattedText, TextChunk

biz = get_biz_logger(__name__)


# Telegram limits (approx.)
TG_TEXT_SOFT_LIMIT = 3900
TG_TEXT_HARD_LIMIT = 4096
TG_CAPTION_LIMIT = 1024

MAX_LINK_LABEL_UNITS = 512


def utf16_unit_count(s: str) -> int:
    """Telegram entity offsets are in UTF-16 code units."""
    n = 0
    for ch in str(s or ""):
        n += 2 if ord(ch) > 0xFFFF else 1
    return n


def _utf16_cum_map(s: str) -> list[int]:
    """cum[i] = UTF-16 units of s[:i]."""
    cum = [0]
    total = 0
    for ch in str(s or ""):
        total += 2 if ord(ch) > 0xFFFF else 1
        cum.append(total)
    return cum


def _truncate_by_utf16_units(s: str, max_units: int, *, suffix: str = "…") -> str:
    """Truncate string to <= max_units UTF-16 code units, appending suffix if truncated."""
    s = str(s or "")
    max_units = int(max_units or 0)
    if max_units <= 0:
        return ""
    if utf16_unit_count(s) <= max_units:
        return s
    suf = str(suffix or "")
    suf_units = utf16_unit_count(suf)
    if suf_units >= max_units:
        cum = _utf16_cum_map(s)
        cut = bisect.bisect_right(cum, max_units) - 1
        return s[: max(0, cut)]
    target = max_units - suf_units
    cum = _utf16_cum_map(s)
    cut = bisect.bisect_right(cum, target) - 1
    cut = max(0, cut)
    return s[:cut] + suf


def _extract_md_text_links(text: str) -> tuple[str, list[dict]]:
    """Convert Markdown links [label](url) into plain text and return char-based entities.

    Robust parser that supports ')' inside url (nested parentheses).
    Returns:
      plain_text: text with markdown link syntax removed
      entities_char: list of {type, offset_char, length_char, url}
    """
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not s:
        return s, []

    out_parts: list[str] = []
    ents: list[dict] = []
    pos = 0
    out_len = 0
    n = len(s)

    i = 0
    while i < n:
        if s[i] != "[":
            i += 1
            continue

        j = s.find("]", i + 1)
        if j == -1 or j + 1 >= n or s[j + 1] != "(":
            i += 1
            continue

        k = j + 2
        depth = 1
        url_chars: list[str] = []
        while k < n:
            ch = s[k]
            if ch == "\n":
                break
            if ch == "(":
                depth += 1
                url_chars.append(ch)
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
                url_chars.append(ch)
            else:
                url_chars.append(ch)
            k += 1

        if depth != 0:
            i += 1
            continue

        label = (s[i + 1 : j] or "").strip()
        url = ("".join(url_chars) or "").strip()
        if not label or not url:
            i = k + 1
            continue

        prefix = s[pos:i]
        out_parts.append(prefix)
        out_len += len(prefix)

        # Avoid pathological single-link labels
        label = _truncate_by_utf16_units(label, MAX_LINK_LABEL_UNITS)

        off = out_len
        out_parts.append(label)
        out_len += len(label)
        ents.append({"type": "text_link", "offset_char": off, "length_char": len(label), "url": url})

        pos = k + 1
        i = k + 1

    out_parts.append(s[pos:])
    return "".join(out_parts), ents


def extract_md_text_links_external_only(text: str) -> tuple[str, list[dict]]:
    """Convert Markdown links only in the '📎 外链' line(s) into Telegram text_link entities."""
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not s:
        return s, []
    lines = s.splitlines(keepends=True)
    out_parts: list[str] = []
    ents: list[dict] = []
    out_len = 0
    for ln in lines:
        lstrip = ln.lstrip()
        if lstrip.startswith("📎 外链") or lstrip.startswith("📎外链") or lstrip.startswith("外链"):
            plain_ln, ents_ln = _extract_md_text_links(ln)
            for e in ents_ln:
                ents.append(
                    {
                        "type": "text_link",
                        "offset_char": int(e.get("offset_char") or 0) + out_len,
                        "length_char": int(e.get("length_char") or 0),
                        "url": e.get("url"),
                    }
                )
            out_parts.append(plain_ln)
            out_len += len(plain_ln)
        else:
            out_parts.append(ln)
            out_len += len(ln)
    return "".join(out_parts), ents


def restore_md_text_links(text: str, entities_char: list[dict] | None, *, start: int = 0) -> str:
    """text[start:] 按 entities_char 把链接还原成 [文字](链接)，是 extract_md_text_links_external_only 的反向操作。

    部分送达时死信只留剩下的文字：「📎 外链」那行的链接转成实体后文字里只剩 label，补发时按原文写法重新转成链接。
    只还原整段落在 start 之后的链接。
    """
    s = str(text or "")
    out: list[str] = []
    cursor = max(0, int(start or 0))
    ents = sorted((e for e in entities_char or [] if e.get("type") == "text_link"), key=lambda e: int(e.get("offset_char") or 0))
    for e in ents:
        off = int(e.get("offset_char") or 0)
        end = off + int(e.get("length_char") or 0)
        url = str(e.get("url") or "").strip()
        if off < cursor or end <= off or end > len(s) or not url:
            continue
        out.append(s[cursor:off])
        out.append(f"[{s[off:end]}]({url})")
        cursor = end
    out.append(s[cursor:])
    return "".join(out)


def to_tg_entities(text: str, entities_char: list[dict]) -> list[dict]:
    """Convert char-based entities to Telegram UTF-16 unit entities."""
    if not entities_char:
        return []
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    cum = _utf16_cum_map(s)
    out: list[dict] = []
    for e in entities_char:
        off = int(e.get("offset_char") or 0)
        ln = int(e.get("length_char") or 0)
        url = str(e.get("url") or "").strip()
        if not url or ln <= 0 or off < 0 or off + ln > len(s):
            continue
        out.append({"type": "text_link", "offset": cum[off], "length": cum[off + ln] - cum[off], "url": url})
    return out


def _slice_entities_char(entities_char: list[dict], *, start: int, end: int) -> list[dict]:
    if not entities_char:
        return []
    out: list[dict] = []
    for e in entities_char:
        off = int(e.get("offset_char") or 0)
        ln = int(e.get("length_char") or 0)
        if ln <= 0:
            continue
        if off >= start and off + ln <= end:
            out.append({"type": "text_link", "offset_char": off - start, "length_char": ln, "url": e.get("url")})
    return out


def build_caption_and_overflow(full_text: str) -> Tuple[str, str, int, int]:
    """Build a caption (<=1024 UTF-16 units) and overflow text, and return slice metadata.

    Returns:
      caption: caption text (may include suffix)
      overflow: remaining text (leading newlines trimmed)
      prefix_len: number of chars taken from the *original* (pre-suffix) text
      overflow_trim: number of leading '\n' chars trimmed from the raw remainder
    """
    s = str(full_text or "")
    if utf16_unit_count(s) <= TG_CAPTION_LIMIT:
        return s, "", len(s), 0

    suffix = "\n…(更多见下条)"
    suf_units = utf16_unit_count(suffix)
    cap_units = max(0, TG_CAPTION_LIMIT - suf_units)

    lines = s.splitlines()
    caption_lines: List[str] = []
    cur_units = 0
    idx = 0

    while idx < len(lines):
        ln = lines[idx]
        add = utf16_unit_count(ln) if not caption_lines else utf16_unit_count("\n" + ln)
        if cur_units + add <= cap_units:
            caption_lines.append(ln)
            cur_units += add
            idx += 1
            continue
        break

    if caption_lines:
        prefix = "\n".join(caption_lines)
        prefix_len = len(prefix)
        caption = prefix + suffix
        overflow_raw = s[prefix_len:]
        overflow = overflow_raw.lstrip("\n")
        trim = len(overflow_raw) - len(overflow)
        return caption, overflow, prefix_len, trim

    # First line too long: split it by UTF-16 units.
    if not lines:
        return "…(更多见下条)", s, 0, 0

    first = lines[0]
    cum = _utf16_cum_map(first)
    cut = bisect.bisect_right(cum, cap_units) - 1
    cut = max(0, min(cut, len(first)))
    prefix = first[:cut] if cut > 0 else ""
    if not prefix:
        prefix = _truncate_by_utf16_units(first, max(1, cap_units))
        cut = len(prefix)

    prefix_len = len(prefix)
    caption = prefix + suffix
    overflow_raw = s[prefix_len:]
    overflow = overflow_raw.lstrip("\n")
    trim = len(overflow_raw) - len(overflow)
    return caption, overflow, prefix_len, trim


def _is_markdownish_safe(text: str) -> bool:
    """Best-effort check to avoid Telegram 'can't parse entities' errors."""
    t = str(text or "")
    if not t:
        return True

    for ch in ("*", "_", "`"):
        if t.count(ch) % 2 == 1:
            return False

    if t.count("[") != t.count("]"):
        return False
    if t.count("(") != t.count(")"):
        return False
    return True


def should_use_parse_mode(parse_mode: Optional[str], text: str) -> bool:
    pm = (parse_mode or "").strip().lower()
    if not pm:
        return False
    if pm in {"markdown", "markdownv2"}:
        return _is_markdownish_safe(text)
    return True


def format_notification_text(full_text: str) -> FormattedText:
    """Prepare full/caption/overflow texts and their entities."""
    plain_full_text, entities_char_full = extract_md_text_links_external_only(str(full_text or ""))
    caption, overflow, prefix_len, ov_trim = build_caption_and_overflow(plain_full_text)

    caption_entities_char = _slice_entities_char(entities_char_full, start=0, end=prefix_len)
    overflow_start = prefix_len + ov_trim
    overflow_entities_char = _slice_entities_char(entities_char_full, start=overflow_start, end=len(plain_full_text))

    return FormattedText(
        plain_full_text=plain_full_text,
        entities_char_full=entities_char_full,
        caption=caption,
        overflow=overflow,
        caption_entities_char=caption_entities_char,
        overflow_entities_char=overflow_entities_char,
    )


def _end_by_units(cum: list[int], *, n: int, total_units: int, start_char: int, limit_units: int) -> int:
    start_char = int(start_char or 0)
    if start_char < 0:
        start_char = 0
    if start_char >= n:
        return n
    start_units = cum[start_char]
    target = min(start_units + int(limit_units or 0), total_units)
    end = bisect.bisect_right(cum, target) - 1
    end = max(end, start_char + 1)
    return min(end, n)


def _prefer_newline_split(full: str, *, start: int, end: int, n: int) -> int:
    if end >= n:
        return end
    nl = full.rfind("\n", start + 1, end + 1)
    if nl != -1 and nl > start:
        return nl
    return end


def _iter_basic_spans(full: str, *, n: int, cum: list[int], total_units: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    index = 0
    while index < n:
        end = _end_by_units(cum, n=n, total_units=total_units, start_char=index, limit_units=TG_TEXT_SOFT_LIMIT)
        end = _prefer_newline_split(full, start=index, end=end, n=n)
        if end <= index:
            end = _end_by_units(cum, n=n, total_units=total_units, start_char=index, limit_units=TG_TEXT_HARD_LIMIT)
        spans.append((index, end))
        index = end
    return spans


def _normalize_entity_ranges(ents: list[dict], *, cum: list[int], n: int) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for entity in ents:
        try:
            start = int(entity.get("offset_char"))
            end = start + int(entity.get("length_char"))
            if start < 0 or end <= start or end > n:
                continue
            if (cum[end] - cum[start]) > TG_TEXT_HARD_LIMIT:
                return []
            ranges.append((start, end))
        except Exception as exc:
            biz.warn_once("⚠️ 解析实体范围失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
    ranges.sort()
    return ranges


def _adjust_span_for_ranges(
    *,
    start: int,
    end: int,
    ranges: list[tuple[int, int]],
    cum: list[int],
) -> int:
    for range_start, range_end in ranges:
        if not (range_start < end < range_end):
            continue
        hard_end_units = cum[start] + TG_TEXT_HARD_LIMIT
        if cum[range_end] <= hard_end_units:
            return range_end
        if range_start > start:
            return range_start
        break
    return end


def _iter_entity_safe_spans(
    full: str,
    *,
    n: int,
    cum: list[int],
    total_units: int,
    ents: list[dict],
) -> list[tuple[int, int]]:
    ranges = _normalize_entity_ranges(ents, cum=cum, n=n)
    if not ranges:
        return []

    spans: list[tuple[int, int]] = []
    index = 0
    while index < n:
        end = _end_by_units(cum, n=n, total_units=total_units, start_char=index, limit_units=TG_TEXT_SOFT_LIMIT)
        end = _prefer_newline_split(full, start=index, end=end, n=n)
        end = _adjust_span_for_ranges(start=index, end=end, ranges=ranges, cum=cum)
        if end <= index:
            end = _end_by_units(cum, n=n, total_units=total_units, start_char=index, limit_units=TG_TEXT_HARD_LIMIT)
        spans.append((index, end))
        index = end
    return spans


def _build_chunks_from_spans(full: str, spans: list[tuple[int, int]], *, ents: list[dict] | None = None) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    use_entities = list(ents or [])
    for start, end in spans:
        chunk_text = full[start:end]
        if not chunk_text:
            continue
        chunk_entities = None
        if use_entities:
            local_entities = _slice_entities_char(use_entities, start=start, end=end)
            chunk_entities = to_tg_entities(chunk_text, local_entities) or None
        chunks.append(TextChunk(text=chunk_text, entities=chunk_entities))
    return chunks


def build_text_chunks(text: str, *, entities_char: list[dict] | None = None) -> list[TextChunk]:
    """Split a long message into Telegram-safe chunks.

    - Enforces UTF-16 unit limits.
    - When entities are provided, avoids splitting entities; may grow to TG_TEXT_HARD_LIMIT.
    """
    full = str(text or "")
    ents = list(entities_char or [])
    n = len(full)
    if n <= 0:
        return []

    cum = _utf16_cum_map(full)
    total_units = cum[-1]
    if ents:
        spans = _iter_entity_safe_spans(full, n=n, cum=cum, total_units=total_units, ents=ents)
        if spans:
            return _build_chunks_from_spans(full, spans, ents=ents)

    spans = _iter_basic_spans(full, n=n, cum=cum, total_units=total_units)
    return _build_chunks_from_spans(full, spans)


# -----------------------------------------------------------------------------
# Backward-compatible aliases (tests/imports)
# -----------------------------------------------------------------------------

_MD_LINK_RE = re.compile(r"\[.+?\]\(.+?\)")  # kept for backward-compat surface


def _extract_md_text_links_external_only(text: str) -> tuple[str, list[dict]]:  # pragma: no cover
    return extract_md_text_links_external_only(text)


def _to_tg_entities(text: str, entities_char: list[dict]) -> list[dict]:  # pragma: no cover
    return to_tg_entities(text, entities_char)
