from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import httpx

from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from ports.telegram import TelegramCaller
from settings.runtime import get_settings
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import get_telegram_api_url

from ..models import NotificationContent
from ..notifiers.base import Notifier
from ..notifiers.registry import register
from .telegram_format import (
    build_text_chunks,
    format_notification_text,
    to_tg_entities,
    utf16_unit_count,
)
from .telegram_media import download_remote_image, load_local_image, safe_url_for_log
from .telegram_transport import TelegramTransport

biz = get_biz_logger(__name__)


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
            biz.detail("⚠️ 获取共享 HTTP 客户端失败，使用本地客户端", exc_info=True)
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
                biz.detail("⚠️ 解析 Telegram 响应 JSON 失败", exc_info=True)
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
                        biz.detail("⚠️ 解析重试响应 JSON 失败", exc_info=True)
                        return {"ok": False, "description": (resp2.text or "")[:500], "_status": resp2.status_code}
            except Exception:
                biz.detail("⚠️ parse_mode 回退失败", exc_info=True)
                pass

            return data
        finally:
            if own_client:
                try:
                    await client.aclose()
                except Exception:
                    biz.detail("⚠️ 关闭本地 HTTP 客户端失败", exc_info=True)
                    pass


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

    async def send(self, content: NotificationContent) -> None:
        if not self._token or not self._chat_id:
            biz.fail(
                "❌ Telegram token/chat_id 未配置，无法发送消息",
                stage="tg_send",
                token_set=bool(self._token),
                chat_id_set=bool(self._chat_id),
                reason="missing_config",
            )
            return
        if self._tg is None:
            # Root cause (v1.6.17.x): wiring may fail to inject TelegramCaller.
            # To keep ALL notification sources working (hotlist / share / forward),
            # fallback to a local caller based only on TG_BOT_TOKEN (v1.5.8 behavior).
            tok = str(self._token or "").strip()
            if not tok:
                biz.fail(
                    "❌ Telegram token 未配置，无法初始化 tg caller",
                    stage="tg_init",
                    token_set=bool(self._token),
                    reason="missing_token",
                )
                return
            self._tg = _LocalTelegramCaller(tok, timeout=get_timeout(TimeoutCategory.HTTP_LONG))
            biz.warning("⚠️ TG caller 未注入，使用本地 caller 回退", stage="tg_init", fallback="local_caller")

        transport = TelegramTransport(self._tg, parse_mode=self._parse_mode)

        full_text = str(content.text or "")
        ft = format_notification_text(full_text)

        biz.detail(
            "开始发送 TG 通知",
            stage="tg_send",
            text_len=utf16_unit_count(ft.plain_full_text),
            fanart_path=bool(getattr(content, "fanart_path", None)),
            fanart_url=bool(getattr(content, "fanart_url", None)),
            poster_path=bool(getattr(content, "poster_path", None)),
            poster_url=bool(getattr(content, "poster_url", None)),
            cover_url=bool(getattr(content, "cover_url", None)),
        )

        # Prefer fanart; fall back to poster/cover.
        fanart_path = getattr(content, "fanart_path", None)
        fanart_url = getattr(content, "fanart_url", None)
        poster_path = getattr(content, "poster_path", None)
        poster_url = getattr(content, "poster_url", None)
        cover_url = getattr(content, "cover_url", None)

        candidates: list[tuple[str, str, str]] = []  # (kind, src, value)
        if fanart_path and Path(str(fanart_path)).is_file():
            candidates.append(("fanart_local", "local", str(fanart_path)))
        if fanart_url:
            candidates.append(("fanart_url", "remote", str(fanart_url)))
        if poster_path and Path(str(poster_path)).is_file():
            candidates.append(("poster_local", "local", str(poster_path)))
        if poster_url:
            candidates.append(("poster_url", "remote", str(poster_url)))
        if cover_url:
            candidates.append(("cover_url", "remote", str(cover_url)))

        async def _send_overflow() -> None:
            if not ft.overflow.strip():
                return
            for chunk in build_text_chunks(ft.overflow, entities_char=ft.overflow_entities_char):
                ok, err, _ = await transport.send_message(
                    chat_id=str(self._chat_id),
                    text=chunk.text,
                    entities=chunk.entities,
                    disable_web_page_preview=True,
                )
                if not ok:
                    raise ExternalServiceError(f"Telegram sendMessage failed: {err[:120]}")

        # Try sending photo first.
        for kind, src, val in candidates:
            if src == "local":
                biz.detail("ℹ️ 尝试发送本地图片", kind=kind)
                pb = await load_local_image(val)
            else:
                biz.detail("ℹ️ 尝试下载远程图片", kind=kind, url=safe_url_for_log(val))
                pb = await download_remote_image(val, kind=kind)

            if pb is None:
                ok = False
            else:
                cap_ents = to_tg_entities(ft.caption, ft.caption_entities_char)
                ok, _, _ = await transport.send_photo(
                    chat_id=str(self._chat_id),
                    photo=(pb.filename, pb.data, pb.content_type),
                    caption=ft.caption,
                    caption_entities=cap_ents or None,
                )

            if ok:
                biz.ok("✅ 图片发送成功", kind=kind)
                await _send_overflow()
                return

            if src == "local":
                biz.warning("⚠️ Telegram sendPhoto 失败，继续尝试回退", stage="tg_send", kind=kind, reason="sendPhoto_failed")
            else:
                biz.warning(
                    "⚠️ Telegram sendPhoto(remote-download) 失败，继续回退",
                    stage="tg_send",
                    kind=kind,
                    reason="sendPhoto_remote_download_failed",
                )

        # text-only fallback (chunked)
        biz.detail("ℹ️ 回退到纯文本发送")
        for chunk in build_text_chunks(ft.plain_full_text, entities_char=ft.entities_char_full):
            ok, err, _ = await transport.send_message(
                chat_id=str(self._chat_id),
                text=chunk.text,
                entities=chunk.entities,
                disable_web_page_preview=True,
            )
            if not ok:
                raise ExternalServiceError(f"Telegram sendMessage failed: {err[:120]}")
        biz.ok("✅ 纯文本发送完成")
