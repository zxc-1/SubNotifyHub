from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def extract_inline_keyboard_urls(msg: dict[str, Any]) -> list[str]:
    """Extract button.url from inline keyboards."""
    out: list[str] = []
    try:
        reply_markup = (msg or {}).get("reply_markup") or {}
        keyboard = (reply_markup or {}).get("inline_keyboard") or []
        if not isinstance(keyboard, list):
            return []
        for row in keyboard:
            if not isinstance(row, list):
                continue
            for button in row:
                if not isinstance(button, dict):
                    continue
                url = str(button.get("url") or "").strip()
                if url and url not in out:
                    out.append(url)
        return out
    except Exception:
        biz.warn(
            "⚠️ 提取消息按钮链接失败：无法从 inline keyboard 按钮中读取 URL。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：Telegram 消息结构异常或字段类型不符合预期。"
            "影响：按钮里的 115/离线/HDhive 链接可能无法被识别",
            stage="tg_inbound",
            exc_info=True,
        )
        return []


def _append_text_link_urls(*, msg: dict[str, Any], enriched: str) -> str:
    try:
        entities = msg.get("entities") if msg.get("text") else msg.get("caption_entities")
        if isinstance(entities, list):
            for entity in entities:
                if not isinstance(entity, dict):
                    continue
                if str(entity.get("type") or "").strip().lower() != "text_link":
                    continue
                url = str(entity.get("url") or "").strip()
                if url and (url not in enriched):
                    enriched = (enriched + " " + url).strip()
    except (KeyError, TypeError, AttributeError) as exc:
        biz.warn_once("⚠️ 提取 text_link 实体失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
    return enriched


def _append_button_urls(enriched: str, button_urls: list[str], *, cap: int) -> tuple[str, int]:
    used = 0
    for url in button_urls[:cap]:
        if url and (url not in enriched):
            enriched = (enriched + " " + url).strip()
            used += 1
    return enriched, used


def _button_url_domains(button_urls: list[str], *, cap: int) -> str:
    domains: list[str] = []
    for url in button_urls[:cap]:
        try:
            host = str(urlparse(url).netloc or "").lower()
            if host and host not in domains:
                domains.append(host)
        except Exception:
            continue
    return ",".join(domains[:6])


def _log_button_url_extraction(*, button_urls: list[str], used: int, cap: int) -> None:
    try:
        domains_s = _button_url_domains(button_urls, cap=cap)
        if domains_s:
            biz.info(
                "ℹ️ 已从消息按钮中提取链接用于识别",
                stage="tg_inbound",
                url_count=len(button_urls),
                used=used,
                domains=domains_s,
                truncated=(len(button_urls) > cap),
            )
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 记录按钮链接提取日志失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            exc_info=True,
        )


def _append_inline_keyboard_urls(*, msg: dict[str, Any], enriched: str) -> str:
    try:
        button_urls = extract_inline_keyboard_urls(msg)
        if not button_urls:
            return enriched
        cap = 30
        enriched, used = _append_button_urls(enriched, button_urls, cap=cap)
        _log_button_url_extraction(button_urls=button_urls, used=used, cap=cap)
        return enriched
    except Exception:
        biz.warn_once(
            "⚠️ 提取消息按钮链接失败：已忽略（不影响消息处理）。建议：如频繁出现请检查 Telegram 消息结构解析逻辑。",
            key="tg_inbound:extract_inline_kb_urls",
            exc_info=True,
        )
        return enriched


def enrich_message_text(*, msg: dict[str, Any], text: str) -> str:
    enriched = str(text or "").strip()
    enriched = _append_text_link_urls(msg=msg, enriched=enriched)
    enriched = _append_inline_keyboard_urls(msg=msg, enriched=enriched)
    return enriched


__all__ = ["enrich_message_text", "extract_inline_keyboard_urls"]
