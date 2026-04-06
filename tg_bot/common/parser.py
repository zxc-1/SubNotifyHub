from __future__ import annotations

import re
from importlib import import_module
from typing import Any, Dict

from core.logging import get_biz_logger
from integrations.tmdb_match import parse_title_year_from_filename
from tg_bot.common.parse_models import ParsedInboundMessage

biz = get_biz_logger(__name__)


def _url_patterns_module():
    return import_module("tg_bot.common.url_patterns")


def _parser_commands_module():
    return import_module("tg_bot.common.parser_commands")


def _parser_cloud115_module():
    return import_module("tg_bot.common.parser_cloud115")


def _parser_urls_module():
    return import_module("tg_bot.common.parser_urls")


def _parser_share_module():
    return import_module("tg_bot.common.parser_share")


def _message_normalizer_module():
    return import_module("tg_bot.common.message_normalizer")


def _url_classifier_module():
    return import_module("tg_bot.common.url_classifier")


def _patterns_module():
    return import_module("tg_bot.common.patterns")


def extract_hdhive_url(*args, **kwargs):
    return _url_patterns_module().extract_hdhive_url(*args, **kwargs)


def parse_command(*args, **kwargs):
    return _parser_commands_module().parse_command(*args, **kwargs)


def extract_cloud115_offline_urls(*args, **kwargs):
    return _parser_cloud115_module().extract_cloud115_offline_urls(*args, **kwargs)


def _extract_http_urls_with_context(*args, **kwargs):
    return _parser_urls_module()._extract_http_urls_with_context(*args, **kwargs)


def _extract_telegra_urls(*args, **kwargs):
    return _parser_urls_module()._extract_telegra_urls(*args, **kwargs)


def _normalize_for_extract(*args, **kwargs):
    return _parser_urls_module()._normalize_for_extract(*args, **kwargs)


def normalize_message_text(*args, **kwargs):
    return _message_normalizer_module().normalize_message_text(*args, **kwargs)


def _clean_hint_text(*args, **kwargs):
    return _parser_share_module()._clean_hint_text(*args, **kwargs)


def _clean_hint_text_raw(*args, **kwargs):
    return _parser_share_module()._clean_hint_text_raw(*args, **kwargs)


def _extract_valid_share_url(*args, **kwargs):
    return _parser_share_module()._extract_valid_share_url(*args, **kwargs)


def _extract_valid_share_urls(*args, **kwargs):
    return _parser_share_module()._extract_valid_share_urls(*args, **kwargs)


def _resolve_share_urls(*args, **kwargs):
    return _parser_share_module()._resolve_share_urls(*args, **kwargs)


def extract_hint_texts(*args, **kwargs):
    return _message_normalizer_module().extract_hint_texts(*args, **kwargs)


def classify_http_urls(*args, **kwargs):
    return _url_classifier_module().classify_http_urls(*args, **kwargs)


def _url_re():
    return _patterns_module().URL_RE


def _tmdb_explicit_re():
    return _patterns_module().TMDB_EXPLICIT_RE


def _tmdb_re():
    return _patterns_module().TMDB_RE


def __getattr__(name: str):
    if name == "URL_RE":
        return _url_re()
    if name == "TMDB_EXPLICIT_RE":
        return _tmdb_explicit_re()
    if name == "TMDB_RE":
        return _tmdb_re()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"URL_RE", "TMDB_EXPLICIT_RE", "TMDB_RE"})


__all__ = [
    "parse_incoming_text",
    "parse_incoming_message",
    # The following are intentionally re-exported for backward-compatibility.
    "_extract_valid_share_urls",
    "_extract_valid_share_url",
]


def parse_incoming_text(text: str) -> Dict[str, Any]:
    """Compatibility wrapper that preserves the legacy dict contract."""
    return parse_incoming_message(text).to_legacy_dict()


def parse_incoming_message(text: str) -> ParsedInboundMessage:
    """Parse a Telegram inbound text into a structured dict.

    v15: unified URL parsing to support **ShareSet / OfflineSet / HttpOtherSet**.

    Output kinds:
      - cmd / cloud115_qrcode_login / share_need_tmdb (legacy commands)
      - url_sets: {share_urls, telegra_urls, offline_urls, http_other_urls, wp_path_id?, hint_text?, tmdb_id?, season?}
      - text: plain text fallback
    """
    raw = text or ""
    t = normalize_message_text(raw).strip()

    # 0) explicit commands
    cmd = parse_command(t)
    if cmd is not None:
        return ParsedInboundMessage.from_legacy_dict(cmd)

    # 1) Parse url sets
    share_urls = _resolve_share_urls(raw_text=raw, normalized_text=t)
    telegra_urls = _extract_telegra_urls(t)
    offline_urls = extract_cloud115_offline_urls(t)
    if not offline_urls and ("ed2k://" in t.lower() or "magnet:?" in t.lower()):
        biz.warn(
            "⚠️ 离线链接解析失败：检测到 ed2k/magnet 链接但未能提取可提交的 115 离线 URL。建议检查链接是否完整、是否被换行截断。",
            stage="115_parse",
            原因="no_115_url",
            文本片段=t[:200],
        )

    http_ctx = _extract_http_urls_with_context(raw)
    classified_urls = classify_http_urls(
        http_ctx,
        share_urls=share_urls,
        telegra_urls=telegra_urls,
        offline_urls=offline_urls,
        hdhive_extractor=extract_hdhive_url,
    )
    wp_override = _extract_wp_override(t)
    hint_text, hint_text_raw = extract_hint_texts(
        raw=raw,
        normalized=t,
        url_re=_url_re(),
        tmdb_explicit_re=_tmdb_explicit_re(),
        tmdb_re=_tmdb_re(),
    )
    season = _extract_season_hint(hint_text, fallback=t)
    tmdb_id = _extract_tmdb_id(t)

    if share_urls or telegra_urls or offline_urls or classified_urls.hdhive_urls or classified_urls.http_other_urls:
        return ParsedInboundMessage.url_sets(
            share_urls=share_urls,
            telegra_urls=telegra_urls,
            offline_urls=offline_urls,
            hdhive_urls=classified_urls.hdhive_urls,
            http_other_urls=classified_urls.http_other_urls,
            http_other_ctx=classified_urls.http_other_ctx,
            wp_path_id=wp_override,
            hint_text=hint_text,
            hint_text_raw=hint_text_raw,
            tmdb_id=tmdb_id,
            season=season,
        )

    return ParsedInboundMessage.text_message(t)


def _extract_wp_override(text: str) -> int | None:
    try:
        match = re.search(r"(?:^|\s)dir\s*[:=]\s*(\d{1,12})(?:\s|$)", text, re.I)
        if match:
            return int(match.group(1))
    except Exception:
        biz.detail(
            "ℹ️ 解析目录覆盖参数时出错：无法从文本中提取 dir=xxx 参数。可能原因：正则匹配失败或参数格式不正确。影响：将不使用目录覆盖",
        )
    return None


def _extract_season_hint(text: str, *, fallback: str | None = None) -> int | None:
    for candidate in (text, fallback):
        if not candidate:
            continue
        try:
            cleaned = re.sub(
                r"(?i)(?:提取码|提取碼|取码|密码|password|pwd|code)\s*[:：=\-]?\s*[0-9A-Za-z]{3,16}",
                " ",
                candidate,
            )
            cleaned = re.sub(r"[._]+", " ", cleaned)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            _title, _year, season = parse_title_year_from_filename(cleaned or candidate)
            if season is not None:
                return int(season)
        except Exception:
            biz.detail(
                "ℹ️ 解析季数时出错：无法从文本中提取季数信息。可能原因：文件名格式不符合预期。影响：将不预设季数，用户可手动选择",
            )
    return None


def _extract_tmdb_id(text: str) -> int | None:
    explicit = _tmdb_explicit_re().search(text)
    if explicit:
        try:
            return int(explicit.group(1))
        except Exception:
            biz.detail(
                "ℹ️ 解析显式 TMDB ID 时出错：无法将 TMDB 标记转换为整数。可能原因：ID 格式不正确。影响：将忽略该 TMDB 标记",
            )
            return None

    match = _tmdb_re().search(text)
    if not match:
        return None
    try:
        gid = match.group(1) or match.group(2)
        if gid:
            return int(gid)
    except Exception:
        biz.detail(
            "ℹ️ 解析 TMDB ID 时出错：无法将 TMDB 标记转换为整数。可能原因：ID 格式不正确。影响：将忽略该 TMDB 标记",
        )
    return None
