from __future__ import annotations

import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

import httpx

from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from core.suppress import suppress
from ports.telegram import TelegramCaller
from settings.runtime import get_settings
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import get_telegram_api_url

from domain.models import NotificationContent
from ..notifiers.base import Notifier
from ..notifiers.registry import register
from .flow_types import TelegramSendContext
from .telegram_format import (
    build_text_chunks,
    format_notification_text,
    to_tg_entities,
    utf16_unit_count,
)
from .telegram_media import download_remote_image, load_local_image, safe_url_for_log
from .telegram_transport import TelegramTransport
from .types import FormattedText, PhotoBytes, TextChunk

biz = get_biz_logger(__name__)


@dataclass(frozen=True)
class _ImageCandidate:
    kind: str
    source: str
    value: str


class _LocalTelegramCaller:
    """Minimal Telegram Bot API caller.

    This exists as a safe fallback when dependency injection fails (e.g. optional
    adapter init error). It mirrors the old v1.5.x behavior: TG 通知只依赖 token。
    """

    def __init__(self, token: str, *, timeout: float = 20.0) -> None:
        self._token = str(token or "").strip()
        self._timeout = float(timeout)

    async def call_json(
        self,
        method: str,
        *,
        params: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
    ) -> Any:
        m = str(method or "").lstrip("/")
        url = get_telegram_api_url(self._token, m)

        payload = dict(params or {})
        has_files = bool(files)

        own_client = False
        try:
            # Prefer process-wide client when available.
            from core.http import get_http_client

            client = await get_http_client()
        except Exception:
            biz.warn(
                "⚠️ 获取共享 HTTP 客户端失败：已回退为本地 httpx 客户端发送 Telegram 请求。建议检查 core.http.get_http_client 初始化是否正常。",
                阶段="TG本地调用器",
                原因="共享HTTP客户端不可用",
                reason="shared_http_client_unavailable",
                exc_info=True,
            )
            own_client = True
            client = httpx.AsyncClient(follow_redirects=True, timeout=self._timeout)

        try:
            if has_files:
                # multipart: send fields as form data
                resp = await client.post(
                    url,
                    data=payload,
                    files=dict(files or {}),
                    timeout=self._timeout,
                )
            else:
                resp = await client.post(url, json=payload, timeout=self._timeout)

            # Telegram always returns JSON; keep a robust fallback anyway.
            try:
                data = resp.json()
            except Exception:
                biz.warn(
                    "⚠️ 解析 Telegram 响应失败：返回内容不是有效 JSON。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "将使用响应文本片段作为错误信息，建议检查 Telegram API 是否被代理/网关篡改。",
                    阶段="TG本地调用器",
                    状态码=int(getattr(resp, "status_code", 0) or 0),
                    原因="响应非JSON",
                    reason="tg_response_not_json",
                    exc_info=True,
                )
                data = {"ok": False, "description": (resp.text or "")[:500], "_status": resp.status_code}

            # Best-effort parse_mode fallback (avoid hard-failing on bad markdown).
            try:
                if (
                    isinstance(data, dict)
                    and (not data.get("ok"))
                    and "parse_mode" in payload
                    and "can\u0027t parse" in str(data.get("description") or "").lower()
                ):
                    payload.pop("parse_mode", None)
                    if has_files:
                        resp2 = await client.post(
                            url,
                            data=payload,
                            files=dict(files or {}),
                            timeout=self._timeout,
                        )
                    else:
                        resp2 = await client.post(url, json=payload, timeout=self._timeout)
                    try:
                        return resp2.json()
                    except Exception:
                        biz.warn(
                            "⚠️ 解析 Telegram 重试响应失败：返回内容不是有效 JSON。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                            "建议检查网络/代理是否稳定，以及 Telegram 是否返回了 HTML 页面。",
                            阶段="TG本地调用器",
                            状态码=int(getattr(resp2, "status_code", 0) or 0),
                            原因="重试响应非JSON",
                            reason="tg_retry_response_not_json",
                            exc_info=True,
                        )
                        return {"ok": False, "description": (resp2.text or "")[:500], "_status": resp2.status_code}
            except Exception:
                biz.warn(
                    "⚠️ Telegram parse_mode 回退失败：无法自动去除 parse_mode 重试。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "将继续返回原始错误，建议检查模板格式。",
                    阶段="TG本地调用器",
                    原因="parse_mode 回退异常",
                    reason="parse_mode_fallback_failed",
                    exc_info=True,
                )

            return data
        finally:
            if own_client:
                try:
                    await client.aclose()
                except Exception:
                    biz.warn(
                        "⚠️ 关闭本地 HTTP 客户端失败：已忽略，不影响通知发送。建议检查是否存在资源泄露或事件循环已关闭。",
                        阶段="TG本地调用器",
                        原因="关闭客户端失败",
                        reason="close_local_http_client_failed",
                        exc_info=True,
                    )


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
        suppress(site="telegram_notifier:log_remote_image_download_ok", exc=exc, fallback=None)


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


@register("telegram")
class TelegramNotifier(Notifier):
    def __init__(self, settings: Any | None = None, *, deps: dict | None = None) -> None:
        s = settings or get_settings()
        self._token = getattr(s, "TG_BOT_TOKEN", None)
        self._chat_id = getattr(s, "TG_CHAT_ID", None)
        self._parse_mode = (getattr(s, "TG_PARSE_MODE", "") or "").strip() or None

        self._tg: TelegramCaller | None = None
        if deps:
            self.set_deps(deps)

    def set_deps(self, deps: dict) -> None:
        for k in ("tg", "telegram", "telegram_caller", "tg_caller"):
            v = deps.get(k) if isinstance(deps, dict) else None
            if v is not None:
                self._tg = v  # type: ignore[assignment]
                break

    def _has_required_config(self) -> bool:
        if not self._token or not self._chat_id:
            biz.fail(
                "❌ Telegram 发送失败：未配置 TG_BOT_TOKEN 或 TG_CHAT_ID，无法发送消息。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "请补齐配置后重启服务或触发配置热重载。",
                阶段="发送通知",
                是否已配置Token=bool(self._token),
                是否已配置ChatID=bool(self._chat_id),
                原因="缺少配置",
                reason="missing_config",
            )
            return False
        return True

    def _ensure_caller(self) -> bool:
        if self._tg is not None:
            return True
        token = str(self._token or "").strip()
        if not token:
            biz.fail(
                "❌ Telegram 发送失败：未配置 TG_BOT_TOKEN，无法初始化 Telegram 调用器。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "请设置 TG_BOT_TOKEN 后重启服务或热重载。",
                阶段="初始化TG调用器",
                是否已配置Token=bool(self._token),
                原因="缺少Token",
                reason="missing_token",
            )
            return False
        self._tg = _LocalTelegramCaller(token, timeout=get_timeout(TimeoutCategory.HTTP_LONG))
        biz.warn(
            "⚠️ 未注入 TG caller：已回退到本地 caller（仅依赖 TG_BOT_TOKEN），功能可用但不保证与主调用器完全一致。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查依赖注入/启动顺序",
            阶段="初始化TG调用器",
            回退="本地caller",
            原因="依赖未注入",
            reason="local_caller_fallback",
        )
        return True

    async def _send_chunks(
        self,
        transport: TelegramTransport,
        *,
        text: str,
        entities_char: list[dict],
        empty_reason: str,
        empty_error: str,
    ) -> None:
        chunks = _build_non_empty_chunks(text, entities_char=entities_char, empty_reason=empty_reason, empty_error=empty_error)
        for chunk in chunks:
            ok, err, _ = await transport.send_message(
                chat_id=str(self._chat_id),
                text=chunk.text,
                entities=chunk.entities,
                disable_web_page_preview=True,
            )
            if not ok:
                raise ExternalServiceError(f"Telegram sendMessage failed: {err[:120]}")

    async def _send_overflow(self, transport: TelegramTransport, ft: FormattedText) -> None:
        if not ft.overflow.strip():
            return
        await self._send_chunks(
            transport,
            text=ft.overflow,
            entities_char=ft.overflow_entities_char,
            empty_reason="empty_overflow_text",
            empty_error="Telegram overflow content is empty",
        )

    async def _send_text_only(self, transport: TelegramTransport, ft: FormattedText) -> None:
        biz.info(
            "ℹ️ 纯文本通知：已按配置跳过图片发送。后续将仅发送文本内容（必要时自动分段）。无需操作。",
            阶段="发送通知",
            原因="prefer_text_only",
            reason="prefer_text_only",
        )
        await self._send_chunks(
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
        self,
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
            chat_id=str(self._chat_id),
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
        self,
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
        return await self._prepare_remote_candidate(
            candidate,
            transport,
            ft,
            caption_entities,
            emby_host=emby_host,
        )

    async def _upload_candidate_photo(
        self,
        candidate: _ImageCandidate,
        transport: TelegramTransport,
        ft: FormattedText,
        caption_entities: list[dict] | None,
        photo_bytes: PhotoBytes,
    ) -> bool:
        if candidate.source != "local":
            _log_remote_download_success(candidate, photo_bytes)
        ok, err, status = await transport.send_photo(
            chat_id=str(self._chat_id),
            photo=(photo_bytes.filename, photo_bytes.data, photo_bytes.content_type),
            caption=ft.caption,
            caption_entities=caption_entities or None,
        )
        if ok:
            _log_uploaded_photo_success(candidate)
            await self._send_overflow(transport, ft)
            return True
        _log_uploaded_photo_failure(candidate, status, str(err or ""))
        return False

    async def _try_send_candidate(
        self,
        candidate: _ImageCandidate,
        transport: TelegramTransport,
        ft: FormattedText,
        caption_entities: list[dict] | None,
        *,
        emby_host: str,
    ) -> bool:
        sent_directly, photo_bytes = await self._load_candidate_photo(
            candidate,
            transport,
            ft,
            caption_entities,
            emby_host=emby_host,
        )
        if sent_directly:
            await self._send_overflow(transport, ft)
            return True
        if photo_bytes is None:
            _log_candidate_unavailable(candidate)
            return False
        return await self._upload_candidate_photo(candidate, transport, ft, caption_entities, photo_bytes)

    async def _send_photo_candidates(
        self,
        transport: TelegramTransport,
        content: NotificationContent,
        ft: FormattedText,
        caption_entities: list[dict] | None,
        *,
        emby_host: str,
    ) -> bool:
        _log_send_start(content, ft)
        for candidate in _build_image_candidates(content):
            if await self._try_send_candidate(candidate, transport, ft, caption_entities, emby_host=emby_host):
                return True
        return False

    def normalize_send_input(self, content: NotificationContent) -> TelegramSendContext | None:
        if not self._has_required_config() or not self._ensure_caller():
            return None

        formatted_text = format_notification_text(str(content.text or ""))
        return TelegramSendContext(
            content=content,
            formatted_text=formatted_text,
            transport=TelegramTransport(self._tg, parse_mode=self._parse_mode),
            caption_entities=_build_caption_entities(formatted_text),
            emby_host=_resolve_emby_host(),
        )

    def build_send_chunks(self, ctx: TelegramSendContext) -> TelegramSendContext:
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

    async def resolve_send_image(self, ctx: TelegramSendContext) -> TelegramSendContext:
        if ctx.content is None or ctx.formatted_text is None:
            ctx.send_mode = "noop"
            ctx.fallback_reason = "missing_content"
            return ctx
        if bool(getattr(ctx.content, "prefer_text_only", False)):
            ctx.send_mode = "text_only"
            ctx.fallback_reason = "prefer_text_only"
            return ctx
        if not ctx.image_candidates:
            ctx.send_mode = "text_fallback"
            ctx.fallback_reason = "no_image_candidates"
            return ctx
        ctx.send_mode = "photo_or_fallback"
        return ctx

    async def try_primary_send(self, ctx: TelegramSendContext) -> bool:
        if ctx.transport is None or ctx.formatted_text is None or ctx.content is None:
            ctx.fallback_reason = ctx.fallback_reason or "missing_context"
            return False

        if bool(getattr(ctx.content, "prefer_text_only", False)):
            await self._send_text_only(ctx.transport, ctx.formatted_text)
            ctx.sent_via = "text_only"
            return True

        sent = await self._send_photo_candidates(
            ctx.transport,
            ctx.content,
            ctx.formatted_text,
            ctx.caption_entities,
            emby_host=ctx.emby_host,
        )
        if sent:
            ctx.sent_via = "photo"
            return True
        ctx.fallback_reason = ctx.fallback_reason or "no_image_available"
        return False

    async def try_degraded_send(self, ctx: TelegramSendContext) -> None:
        if ctx.transport is None or ctx.formatted_text is None:
            return
        _log_text_fallback()
        await self._send_chunks(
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

    def finalize_send_metrics(self, ctx: TelegramSendContext) -> None:
        biz.detail(
            "Telegram 发送链路结束",
            send_mode=str(ctx.send_mode or ""),
            sent_via=str(ctx.sent_via or ""),
            fallback_reason=str(ctx.fallback_reason or ""),
            chunk_count=len(ctx.chunks or []),
            image_candidates=len(ctx.image_candidates or []),
        )

    async def send(self, content: NotificationContent) -> None:
        ctx = self.normalize_send_input(content)
        if ctx is None:
            return
        ctx = self.build_send_chunks(ctx)
        resolved_ctx = self.resolve_send_image(ctx)
        ctx = await resolved_ctx if inspect.isawaitable(resolved_ctx) else resolved_ctx
        sent = await self.try_primary_send(ctx)
        if not sent:
            await self.try_degraded_send(ctx)
        self.finalize_send_metrics(ctx)
