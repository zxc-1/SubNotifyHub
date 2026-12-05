from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from core.suppress import suppress
from domain.models import NotificationContent
from notifier.errors import mark_unsent_remainder
from settings.runtime import get_settings

from .flow_types import TelegramSendContext
from .telegram_format import (
    build_text_chunks,
    format_notification_text,
    restore_md_text_links,
    to_tg_entities,
    utf16_unit_count,
)
from .telegram_media import download_remote_image, load_local_image, safe_url_for_log
from .telegram_transport import TelegramTransport
from .types import FormattedText, PhotoBytes, TextChunk

biz = get_biz_logger(__name__)

_Exc = TypeVar("_Exc", bound=BaseException)


@dataclass(frozen=True)
class _ImageCandidate:
    kind: str
    source: str
    value: str


def _settings_bool(value: object, *, default: bool = False) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


def _resolve_emby_host() -> str:
    settings = get_settings()
    emby_base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip()
    try:
        return urlsplit(emby_base).netloc.lower() if emby_base else ""
    except Exception:
        return ""


def _is_emby_image_url(url: str, *, emby_host: str) -> bool:
    if not url:
        return False
    try:
        split_result = urlsplit(str(url))
        host = (split_result.netloc or "").lower()
        path = split_result.path or ""
    except Exception:
        return False
    if emby_host and host == emby_host:
        return True
    return ("/Items/" in path and "/Images/" in path) or ("/emby/Items/" in path and "/Images/" in path)


def _build_caption_entities(ft: FormattedText) -> list[dict] | None:
    try:
        if str(ft.caption or "").strip():
            return to_tg_entities(ft.caption, ft.caption_entities_char)
    except Exception as exc:
        biz.warn(
            "⚠️ 生成 Telegram caption_entities 失败：将继续发送，但 caption 可能丢失格式。",
            阶段="发送通知",
            错误=type(exc).__name__,
            建议="检查 caption 格式/实体生成逻辑（to_tg_entities），并确认输入文本未被截断",
            exc_info=True,
        )
    return None


def _build_image_candidates(content: NotificationContent) -> list[_ImageCandidate]:
    candidates: list[_ImageCandidate] = []
    fanart_path = getattr(content, "fanart_path", None)
    fanart_url = getattr(content, "fanart_url", None)
    poster_path = getattr(content, "poster_path", None)
    poster_url = getattr(content, "poster_url", None)
    cover_url = getattr(content, "cover_url", None)
    if fanart_path and Path(str(fanart_path)).is_file():
        candidates.append(_ImageCandidate("fanart_local", "local", str(fanart_path)))
    if fanart_url:
        candidates.append(_ImageCandidate("fanart_url", "remote", str(fanart_url)))
    if poster_path and Path(str(poster_path)).is_file():
        candidates.append(_ImageCandidate("poster_local", "local", str(poster_path)))
    if poster_url:
        candidates.append(_ImageCandidate("poster_url", "remote", str(poster_url)))
    if cover_url:
        candidates.append(_ImageCandidate("cover_url", "remote", str(cover_url)))
    return candidates


def _build_non_empty_chunks(
    text: str,
    *,
    entities_char: list[dict],
    empty_reason: str,
    empty_error: str,
) -> list[TextChunk]:
    chunks = build_text_chunks(text, entities_char=entities_char)
    if chunks and any(str(getattr(chunk, "text", "") or "").strip() for chunk in chunks):
        return chunks
    biz.fail(
        "❌ 纯文本通知内容为空：无法发送（这通常表示上游未生成文本或被模板/过滤器清空）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
        阶段="发送通知",
        原因="纯文本为空",
        reason=empty_reason,
    )
    raise ExternalServiceError(empty_error)


def _log_send_start(content: NotificationContent, ft: FormattedText) -> None:
    biz.info(
        "ℹ️ Telegram 推送开始：将按优先级（fanart → poster → cover）尝试发送图片，失败则回退为纯文本。无需手动干预，系统会自动兜底。",
        阶段="发送通知",
        文本长度UTF16=utf16_unit_count(ft.plain_full_text),
        有本地Fanart=bool(getattr(content, "fanart_path", None)),
        有远程Fanart=bool(getattr(content, "fanart_url", None)),
        有本地海报=bool(getattr(content, "poster_path", None)),
        有远程海报=bool(getattr(content, "poster_url", None)),
        有NFO封面URL=bool(getattr(content, "cover_url", None)),
    )


def _log_text_fallback() -> None:
    biz.warn(
        "⚠️ 所有图片来源均不可用或发送失败：已回退到纯文本通知。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：检查是否存在 poster.jpg/fanart.jpg/thumb.jpg，或检查网络/代理/TG 上传超时",
        阶段="发送通知",
        原因="无可用图片",
        reason="no_image_available",
    )


def _log_local_candidate_attempt(candidate: _ImageCandidate) -> None:
    biz.info(
        "ℹ️ 发送图片候选：尝试读取本地图片并上传到 Telegram。失败将自动切换到下一候选。",
        阶段="发送图片",
        类型=candidate.kind,
        路径=str(candidate.value)[:400],
    )


def _log_emby_direct_skip(candidate: _ImageCandidate, url_norm: str) -> None:
    biz.info(
        "ℹ️ 跳过 URL 直发：检测到 Emby 图片地址，Telegram 服务器侧拉取常因鉴权/不可公网访问失败。将直接下载后上传兜底。",
        阶段="发送图片",
        类型=candidate.kind,
        地址=url_norm,
        原因="Emby 图源禁用URL直发",
        reason="skip_url_direct_for_emby",
    )


def _log_remote_direct_attempt(candidate: _ImageCandidate, url_norm: str) -> None:
    biz.info(
        "ℹ️ 发送图片候选：尝试 URL 直发（由 Telegram 服务器拉取图片）。直发失败将自动改为下载后上传。",
        阶段="发送图片",
        类型=candidate.kind,
        地址=url_norm,
    )


def _log_remote_direct_success(candidate: _ImageCandidate, url_norm: str) -> None:
    biz.ok(
        "✅ 发送图片成功：URL 直发已发送，Telegram 将自行拉取图片。无需操作。",
        阶段="发送图片",
        类型=candidate.kind,
        地址=url_norm,
    )


def _log_remote_direct_failure(candidate: _ImageCandidate, url_norm: str, err: str) -> None:
    biz.warn(
        "⚠️ URL 直发失败：将改为下载后上传兜底（可能更慢）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议检查图片地址是否可公网访问、是否需要鉴权，或检查代理是否稳定。",
        阶段="发送图片",
        类型=candidate.kind,
        地址=url_norm,
        错误=str(err or "")[:200],
        原因="URL直发失败",
        reason="tg_photo_url_failed",
    )


def _log_candidate_unavailable(candidate: _ImageCandidate) -> None:
    if candidate.source == "local":
        biz.warn(
            "⚠️ 未能读取到本地图片：将尝试下一个封面来源或回退为纯文本。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查图片是否存在、权限是否可读",
            阶段="发送图片",
            类型=candidate.kind,
            路径=str(candidate.value)[:400],
            原因="本地图片读取失败",
            reason="local_image_unavailable",
        )
        return
    biz.warn(
        "⚠️ 未能下载到远程图片：将尝试下一个封面来源或回退为纯文本。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议检查网络/代理，以及图片地址是否可访问",
        阶段="发送图片",
        类型=candidate.kind,
        地址=safe_url_for_log(candidate.value),
        原因="远程图片不可用",
        reason="remote_image_unavailable",
    )


def _log_remote_download_success(candidate: _ImageCandidate, photo_bytes: PhotoBytes) -> None:
    try:
        biz.ok(
            "✅ 远程图片下载成功：已获得图片字节，将开始上传到 Telegram。无需操作。",
            阶段="发送图片",
            类型=candidate.kind,
            地址=safe_url_for_log(candidate.value),
            大小=len(getattr(photo_bytes, "data", b"")) if getattr(photo_bytes, "data", None) is not None else 0,
            内容类型=getattr(photo_bytes, "content_type", ""),
        )
    except Exception as exc:
        suppress(site="telegram_send_pipeline:log_remote_image_download_ok", exc=exc, fallback=None)


def _log_uploaded_photo_success(candidate: _ImageCandidate) -> None:
    biz.ok(
        "✅ 发送图片成功：已将图片上传并发送到 Telegram。无需操作。",
        阶段="发送图片",
        类型=candidate.kind,
    )


def _log_uploaded_photo_failure(candidate: _ImageCandidate, status_code: int, err: str) -> None:
    if candidate.source == "local":
        biz.warn(
            "⚠️ 发送图片失败：本地图片上传到 Telegram 失败，将继续尝试下一个封面来源或回退为纯文本。"
            "建议检查网络/代理是否稳定，或确认图片是否过大/格式是否受支持。",
            阶段="发送图片",
            类型=candidate.kind,
            状态码=int(status_code or 0),
            错误=str(err or "")[:200],
            原因="本地图片上传失败",
            reason="sendPhoto_failed",
        )
        return
    biz.warn(
        "⚠️ 发送图片失败：远程下载后上传到 Telegram 失败，将继续尝试下一个封面来源或回退为纯文本。"
        "建议检查网络/代理稳定性，或观察 TG 上传是否频繁超时（可考虑调大写超时/启用重试）。",
        阶段="发送图片",
        类型=candidate.kind,
        地址=safe_url_for_log(candidate.value),
        状态码=int(status_code or 0),
        错误=str(err or "")[:200],
        原因="远程下载后上传失败",
        reason="sendPhoto_remote_download_failed",
    )


async def _send_chunks(
    notifier: Any,
    transport: TelegramTransport,
    *,
    text: str,
    entities_char: list[dict],
    empty_reason: str,
    empty_error: str,
) -> None:
    chunks = _build_non_empty_chunks(text, entities_char=entities_char, empty_reason=empty_reason, empty_error=empty_error)
    # 分段是 text 连续切开的：start 是这一段在 text 里的起点
    start = 0
    for chunk in chunks:
        try:
            ok, err, _ = await transport.send_message(
                chat_id=str(getattr(notifier, "_chat_id", "") or ""),
                text=chunk.text,
                entities=chunk.entities,
                disable_web_page_preview=True,
            )
        except (Exception, asyncio.CancelledError) as exc:
            # 发到一半被取消（服务退出、强制停止）也一样：前面的已经出去了，取消照样往外抛
            _mark_unsent_from(exc, transport, text=text, entities_char=entities_char, start=start)
            raise
        if not ok:
            rejected = ExternalServiceError(transport.note_partly_sent(f"Telegram sendMessage failed: {err[:120]}"))
            raise _mark_unsent_from(rejected, transport, text=text, entities_char=entities_char, start=start)
        start += len(chunk.text)


def _mark_unsent_from(exc: _Exc, transport: TelegramTransport, *, text: str, entities_char: list[dict], start: int) -> _Exc:
    """前面的图片/分段已经发出去了：死信只留这一段（送达不明也算没确认）和后面的，补发不会把前面的再发一遍。

    剩下的原文从 start 起；「📎 外链」那行的链接还原成 [文字](链接)，补发时重新转成链接。粗体等标记按原样留着。
    """
    if transport.delivered_any:
        mark_unsent_remainder(exc, text=restore_md_text_links(text, entities_char, start=start))
    return exc


async def _send_overflow(notifier: Any, transport: TelegramTransport, ft: FormattedText) -> None:
    if not ft.overflow.strip():
        return
    await _send_chunks(
        notifier,
        transport,
        text=ft.overflow,
        entities_char=ft.overflow_entities_char,
        empty_reason="empty_overflow_text",
        empty_error="Telegram overflow content is empty",
    )


async def _send_text_only(notifier: Any, transport: TelegramTransport, ft: FormattedText) -> None:
    biz.info(
        "ℹ️ 纯文本通知：已按配置跳过图片发送。后续将仅发送文本内容（必要时自动分段）。无需操作。",
        阶段="发送通知",
        原因="prefer_text_only",
        reason="prefer_text_only",
    )
    await _send_chunks(
        notifier,
        transport,
        text=ft.plain_full_text,
        entities_char=ft.entities_char_full,
        empty_reason="empty_text_only",
        empty_error="Telegram text-only content is empty",
    )
    biz.ok(
        "✅ 纯文本发送完成：已分段发送全部文本内容。无需操作。",
        阶段="发送通知",
    )


async def _prepare_remote_candidate(
    notifier: Any,
    candidate: _ImageCandidate,
    transport: TelegramTransport,
    ft: FormattedText,
    caption_entities: list[dict] | None,
    *,
    emby_host: str,
) -> tuple[bool, PhotoBytes | None]:
    url = str(candidate.value)
    url_norm = safe_url_for_log(url)
    if _is_emby_image_url(url, emby_host=emby_host):
        _log_emby_direct_skip(candidate, url_norm)
        return False, await download_remote_image(url, kind=candidate.kind)

    _log_remote_direct_attempt(candidate, url_norm)
    ok_url, err_url, _ = await transport.send_photo_url(
        chat_id=str(getattr(notifier, "_chat_id", "") or ""),
        photo_url=url,
        caption=ft.caption,
        caption_entities=caption_entities or None,
    )
    if ok_url:
        _log_remote_direct_success(candidate, url_norm)
        return True, None

    _log_remote_direct_failure(candidate, url_norm, str(err_url or ""))
    return False, await download_remote_image(url, kind=candidate.kind)


async def _load_candidate_photo(
    notifier: Any,
    candidate: _ImageCandidate,
    transport: TelegramTransport,
    ft: FormattedText,
    caption_entities: list[dict] | None,
    *,
    emby_host: str,
) -> tuple[bool, PhotoBytes | None]:
    if candidate.source == "local":
        _log_local_candidate_attempt(candidate)
        return False, await load_local_image(candidate.value)
    return await _prepare_remote_candidate(
        notifier,
        candidate,
        transport,
        ft,
        caption_entities,
        emby_host=emby_host,
    )


async def _upload_candidate_photo(
    notifier: Any,
    candidate: _ImageCandidate,
    transport: TelegramTransport,
    ft: FormattedText,
    caption_entities: list[dict] | None,
    photo_bytes: PhotoBytes,
) -> bool:
    if candidate.source != "local":
        _log_remote_download_success(candidate, photo_bytes)
    ok, err, status = await transport.send_photo(
        chat_id=str(getattr(notifier, "_chat_id", "") or ""),
        photo=(photo_bytes.filename, photo_bytes.data, photo_bytes.content_type),
        caption=ft.caption,
        caption_entities=caption_entities or None,
    )
    if ok:
        _log_uploaded_photo_success(candidate)
        await _send_overflow(notifier, transport, ft)
        return True
    _log_uploaded_photo_failure(candidate, status, str(err or ""))
    return False


async def _try_send_candidate(
    notifier: Any,
    candidate: _ImageCandidate,
    transport: TelegramTransport,
    ft: FormattedText,
    caption_entities: list[dict] | None,
    *,
    emby_host: str,
) -> bool:
    sent_directly, photo_bytes = await _load_candidate_photo(
        notifier,
        candidate,
        transport,
        ft,
        caption_entities,
        emby_host=emby_host,
    )
    if sent_directly:
        await _send_overflow(notifier, transport, ft)
        return True
    if photo_bytes is None:
        _log_candidate_unavailable(candidate)
        return False
    return await _upload_candidate_photo(notifier, candidate, transport, ft, caption_entities, photo_bytes)


async def _send_photo_candidates(notifier: Any, ctx: TelegramSendContext) -> bool:
    if ctx.transport is None or ctx.formatted_text is None or ctx.content is None:
        return False
    _log_send_start(ctx.content, ctx.formatted_text)
    for candidate in list(ctx.image_candidates or []):
        if await _try_send_candidate(
            notifier,
            candidate,
            ctx.transport,
            ctx.formatted_text,
            ctx.caption_entities,
            emby_host=ctx.emby_host,
        ):
            return True
    return False


def normalize_send_input(notifier: Any, content: NotificationContent) -> TelegramSendContext:
    formatted_text = format_notification_text(str(content.text or ""))
    return TelegramSendContext(
        content=content,
        formatted_text=formatted_text,
        transport=TelegramTransport(getattr(notifier, "_tg", None), parse_mode=getattr(notifier, "_parse_mode", None)),
        caption_entities=_build_caption_entities(formatted_text),
        emby_host=_resolve_emby_host(),
    )


def build_send_chunks(ctx: TelegramSendContext) -> TelegramSendContext:
    if ctx.formatted_text is not None:
        ctx.chunks = [
            str(chunk.text or "")
            for chunk in build_text_chunks(
                ctx.formatted_text.plain_full_text,
                entities_char=ctx.formatted_text.entities_char_full,
            )
            if str(chunk.text or "").strip()
        ]
    if ctx.content is not None:
        ctx.image_candidates = _build_image_candidates(ctx.content)
    return ctx


async def resolve_send_image(ctx: TelegramSendContext) -> TelegramSendContext:
    if ctx.content is None or ctx.formatted_text is None:
        ctx.send_mode = "noop"
        ctx.fallback_reason = "missing_content"
        return ctx
    if _settings_bool(getattr(ctx.content, "prefer_text_only", False), default=False):
        ctx.send_mode = "text_only"
        ctx.fallback_reason = "prefer_text_only"
        return ctx
    if not ctx.image_candidates:
        ctx.send_mode = "text_fallback"
        ctx.fallback_reason = "no_image_candidates"
        return ctx
    ctx.send_mode = "photo_or_fallback"
    return ctx


async def try_primary_send(notifier: Any, ctx: TelegramSendContext) -> bool:
    if ctx.transport is None or ctx.formatted_text is None or ctx.content is None:
        ctx.fallback_reason = ctx.fallback_reason or "missing_context"
        return False

    if _settings_bool(getattr(ctx.content, "prefer_text_only", False), default=False):
        await _send_text_only(notifier, ctx.transport, ctx.formatted_text)
        ctx.sent_via = "text_only"
        return True

    sent = await _send_photo_candidates(notifier, ctx)
    if sent:
        ctx.sent_via = "photo"
        return True
    ctx.fallback_reason = ctx.fallback_reason or "no_image_available"
    return False


async def try_degraded_send(notifier: Any, ctx: TelegramSendContext) -> None:
    if ctx.transport is None or ctx.formatted_text is None:
        return
    _log_text_fallback()
    await _send_chunks(
        notifier,
        ctx.transport,
        text=ctx.formatted_text.plain_full_text,
        entities_char=ctx.formatted_text.entities_char_full,
        empty_reason="empty_text_fallback",
        empty_error="Telegram text fallback content is empty",
    )
    biz.ok(
        "✅ 纯文本发送完成：已分段发送全部文本内容。无需操作。",
        阶段="发送通知",
    )
    ctx.sent_via = "text_fallback"


def finalize_send_metrics(ctx: TelegramSendContext) -> None:
    biz.detail(
        "Telegram 发送链路结束",
        send_mode=str(ctx.send_mode or ""),
        sent_via=str(ctx.sent_via or ""),
        fallback_reason=str(ctx.fallback_reason or ""),
        chunk_count=len(ctx.chunks or []),
        image_candidates=len(ctx.image_candidates or []),
    )


__all__ = [
    "build_send_chunks",
    "finalize_send_metrics",
    "normalize_send_input",
    "resolve_send_image",
    "try_degraded_send",
    "try_primary_send",
]
