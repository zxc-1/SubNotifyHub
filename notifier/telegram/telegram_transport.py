from __future__ import annotations

from core.exceptions.base import ConfigurationError

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

import json
import time
from typing import Any, Optional, Tuple

from ports.telegram import TelegramCaller

from core.telegram_errors import tg_extract_error, tg_extract_retry_after
from notifier.errors import RetryableNotifyError

from ..metrics import metrics
from .telegram_format import should_use_parse_mode


class TelegramTransport:
    """Telegram API transport (HTTP calls, retryable error classification)."""

    def __init__(self, tg: TelegramCaller, *, parse_mode: Optional[str] = None) -> None:
        if tg is None:
            raise ConfigurationError("TelegramCaller not injected")
        self._tg = tg
        self._parse_mode = (parse_mode or "").strip() or None

    async def call(
        self,
        method: str,
        *,
        json_payload: Optional[dict] = None,
        data: Optional[dict] = None,
        files: Optional[dict] = None,
        log_ctx: str = "",
    ) -> Tuple[bool, str, int]:
        t0 = time.monotonic()
        payload: dict[str, Any] = dict(json_payload or data or {})
        r = await self._tg.call_json(str(method or ""), params=payload, files=files or None)
        status = int((r or {}).get("_status") or 0) if isinstance(r, dict) else 0
        try:
            metrics.observe("external_request_ms", (time.monotonic() - t0) * 1000.0, labels={"service": "telegram"})
        except Exception:
            biz.detail("⚠️ 记录外部请求指标失败", exc_info=True)
            pass

        if isinstance(r, dict) and r.get("ok") is True:
            try:
                metrics.inc("external_success_total", labels={"service": "telegram"})
            except Exception:
                biz.detail("⚠️ 记录外部成功指标失败", exc_info=True)
                pass
            return True, "", status

        err = tg_extract_error(r if isinstance(r, dict) else None, fallback="") or "Telegram API failed"
        try:
            metrics.inc("external_error_total", labels={"service": "telegram"})
        except Exception:
            biz.detail("⚠️ 记录外部错误指标失败", exc_info=True)
            pass

        if status in {429, 500, 502, 503, 504}:
            ra: float | None = None
            if status == 429 and isinstance(r, dict):
                try:
                    ra = tg_extract_retry_after(r)
                except Exception:
                    biz.detail("⚠️ 提取 retry_after 失败", exc_info=True)
                    ra = None
            # Attach retry_after so worker backoff can honor Telegram's hint.
            raise RetryableNotifyError(
                f"Telegram transient failure status={status}: {err[:160]}",
                retry_after=ra,
            )

        return False, err, status

    def _payload_with_parse_mode(self, base: dict, *, text_for_check: str | None = None) -> dict:
        p = dict(base)
        # If we explicitly set entities/caption_entities, do NOT use parse_mode.
        if "entities" in p or "caption_entities" in p:
            return p
        if self._parse_mode and should_use_parse_mode(self._parse_mode, str(text_for_check or "")):
            p["parse_mode"] = self._parse_mode
        return p

    async def send_message(
        self,
        *,
        chat_id: str,
        text: str,
        entities: Optional[list[dict]] = None,
        disable_web_page_preview: bool = True,
    ) -> Tuple[bool, str, int]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": str(text or ""),
            "disable_web_page_preview": bool(disable_web_page_preview),
        }
        if entities:
            payload["entities"] = entities
        payload = self._payload_with_parse_mode(payload, text_for_check=text)
        return await self.call("sendMessage", json_payload=payload, log_ctx="notify:sendMessage")

    async def send_photo(
        self,
        *,
        chat_id: str,
        photo: tuple[str, bytes, str],
        caption: str,
        caption_entities: Optional[list[dict]] = None,
    ) -> Tuple[bool, str, int]:
        payload: dict[str, Any] = {"chat_id": chat_id, "caption": str(caption or "")}
        if caption_entities:
            # Telegram expects caption_entities as JSON string for multipart/form-data.
            payload["caption_entities"] = json.dumps(caption_entities, ensure_ascii=False)
        payload = self._payload_with_parse_mode(payload, text_for_check=caption)
        files = {"photo": photo}
        return await self.call("sendPhoto", data=payload, files=files, log_ctx="notify:sendPhoto")
