from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable
from urllib.parse import urlparse

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


@dataclass(slots=True)
class ClassifiedHttpUrls:
    hdhive_urls: list[str] = field(default_factory=list)
    http_other_urls: list[str] = field(default_factory=list)
    http_other_ctx: dict[str, str] = field(default_factory=dict)


def classify_http_urls(
    http_ctx: Iterable[tuple[str, str]],
    *,
    share_urls: Iterable[str] = (),
    telegra_urls: Iterable[str] = (),
    offline_urls: Iterable[str] = (),
    hdhive_extractor: Callable[[str], str | None],
) -> ClassifiedHttpUrls:
    share_set = set(share_urls)
    telegra_set = set(telegra_urls)
    offline_set = set(offline_urls)

    out = ClassifiedHttpUrls()
    for url, ctx in http_ctx:
        if url in share_set or url in telegra_set or url in offline_set:
            continue

        extracted_hdhive = _extract_hdhive(url, hdhive_extractor)
        if extracted_hdhive:
            if extracted_hdhive not in out.hdhive_urls:
                out.hdhive_urls.append(extracted_hdhive)
            continue

        if _looks_like_share_url(url):
            continue

        if url not in out.http_other_ctx:
            out.http_other_urls.append(url)
            out.http_other_ctx[url] = str(ctx or "").strip()
    return out


def _extract_hdhive(url: str, extractor: Callable[[str], str | None]) -> str | None:
    try:
        extracted = extractor(url)
        if extracted:
            return str(extracted)
    except Exception:
        biz.warn(
            "⚠️ 解析 HDHive 链接失败：无法从消息中的网页链接中识别 HDHive 类型。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：URL 列表结构异常或匹配规则错误。"
            "影响：HDHive 链接可能会被当作普通网页链接处理",
            stage="url_parse",
            exc_info=True,
        )
    return None


def _looks_like_share_url(url: str) -> bool:
    try:
        from integrations.share115 import parse_share_url as _parse_share_url

        share_code, _receive_code = _parse_share_url(url)
        return bool(share_code)
    except (ImportError, TypeError, ValueError) as exc:
        biz.detail(f"解析分享链接失败，使用保守检查 - 地址={url[:50] if url else 'N/A'}, 原因={type(exc).__name__}")
        try:
            parsed = urlparse(url)
            host = str(parsed.netloc or "").lower()
            if host == "telegra.ph" or host.endswith(".telegra.ph"):
                return True
        except (TypeError, ValueError) as inner_exc:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：URL解析失败（已忽略） - 地址={url[:30] if url else 'N/A'}, 原因={type(inner_exc).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
    return False
