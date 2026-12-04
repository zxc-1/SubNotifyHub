from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Optional, Tuple

import httpx

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.telegram_errors import TG_NOT_SENT_EXC, tg_delivery_unknown, tg_extract_error, tg_extract_retry_after, tg_not_sent
from notifier.errors import RetryableNotifyError
from ports.telegram import TelegramCaller

from ..metrics import metrics
from .telegram_format import should_use_parse_mode

biz = get_biz_logger(__name__)

_PARTLY_SENT_NOTE = "（这条通知前面的部分已经发出去了）"


class TelegramTransport:
    """Telegram API transport (HTTP calls, retryable error classification).

    One instance serves one notification: once any part of it (photo, chunk) is
    sent, later failures are never marked ``not_delivered`` so the worker does
    not resend the parts already in the chat.
    """

    def __init__(self, tg: TelegramCaller, *, parse_mode: Optional[str] = None) -> None:
        if tg is None:
            raise ConfigurationError("TelegramCaller not injected")
        self._tg = tg
        self._parse_mode = (parse_mode or "").strip() or None
        self._delivered_any = False

    @property
    def delivered_any(self) -> bool:
        """这条通知是不是已经有部分（图片或某一段文字）发出去了。"""
        return self._delivered_any

    def note_partly_sent(self, message: str) -> str:
        """前面已经有部分发出去了就在错误消息后面注明：死信和日志里看得出不是整条没发。"""
        return f"{message}{_PARTLY_SENT_NOTE}" if self._delivered_any else message

    def _retryable(self, message: str, *, not_delivered: bool, retry_after: float | None = None) -> RetryableNotifyError:
        if self._delivered_any:
            # 这条通知前面的图片/分段已经发出去了，整条重发会重复，按送达不明处理。
            not_delivered = False
        return RetryableNotifyError(self.note_partly_sent(message), retry_after=retry_after, not_delivered=not_delivered)

    @staticmethod
    def _retry_after_of(r: Any) -> float | None:
        try:
            return tg_extract_retry_after(r)
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：ℹ️ 提取 Telegram 的 retry_after 失败（已忽略，将按默认退避重试）。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                exc_info=True,
            )
            return None

    def _failure_error(self, r: Any, *, status: int, err: str) -> RetryableNotifyError | None:
        """Classify a failed Telegram result; None means a permanent failure (no retry)."""
        if status == 429:
            # 429 是 Telegram 处理前就拒绝的，肯定没发出去；带上 retry_after 让 worker 按提示等。
            return self._retryable(f"Telegram transient failure status={status}: {err[:160]}", retry_after=self._retry_after_of(r), not_delivered=True)
        if status >= 500:
            # 5xx：Telegram 可能已经处理了这条消息。
            return self._retryable(f"Telegram transient failure status={status}: {err[:160]}", not_delivered=False)
        if tg_delivery_unknown(r) or tg_not_sent(r):
            # tg_call_json 标过的网络失败：_not_sent 是连接都没建起来，其余是读/写阶段失败，可能已经发出去了。
            return self._retryable(f"Telegram 网络异常：{err[:160]}", not_delivered=tg_not_sent(r))
        return None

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
        try:
            r = await self._tg.call_json(str(method or ""), params=payload, files=files or None)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Network/timeout errors should be retried by the worker.
            if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, TimeoutError, ConnectionError)):
                raise self._retryable(
                    f"Telegram 网络异常：{type(exc).__name__}: {str(exc)[:160]}",
                    not_delivered=isinstance(exc, TG_NOT_SENT_EXC),
                ) from exc
            # Unexpected errors: propagate so they are visible and dead-lettered.
            biz.fail(
                "❌ Telegram 调用发生未预期异常：该错误通常表示代码缺陷或第三方库行为变化。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议：查看异常栈并反馈给开发者定位",
                方法=str(method or ""),
                上下文=str(log_ctx or ""),
                错误=type(exc).__name__,
                exc_info=True,
            )
            raise
        status = int((r or {}).get("_status") or 0) if isinstance(r, dict) else 0
        try:
            metrics.observe("external_request_ms", (time.monotonic() - t0) * 1000.0, labels={"service": "telegram"})
        except Exception:
            biz.warn_once("⚠️ 非关键异常已忽略：ℹ️ 记录外部请求指标失败（已忽略，不影响通知发送）。", exc_info=True)
            pass

        if isinstance(r, dict) and r.get("ok") is True and (status == 0 or status < 400):
            self._delivered_any = True
            try:
                metrics.inc("external_success_total", labels={"service": "telegram"})
            except Exception:
                biz.warn_once("⚠️ 非关键异常已忽略：ℹ️ 记录外部成功指标失败（已忽略，不影响通知发送）。", exc_info=True)
                pass
            return True, "", status

        err = tg_extract_error(r if isinstance(r, dict) else None, fallback="") or "Telegram API failed"
        try:
            metrics.inc("external_error_total", labels={"service": "telegram"})
        except Exception:
            biz.warn_once("⚠️ 非关键异常已忽略：ℹ️ 记录外部错误指标失败（已忽略，不影响通知发送）。", exc_info=True)
            pass

        retryable = self._failure_error(r, status=status, err=err)
        if retryable is not None:
            raise retryable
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

    async def send_photo_url(
        self,
        *,
        chat_id: str,
        photo_url: str,
        caption: str,
        caption_entities: Optional[list[dict]] = None,
    ) -> Tuple[bool, str, int]:
        """Send a photo by URL (Telegram server pulls it).

        This avoids uploading image bytes from our side, which greatly reduces
        write-timeout issues on unstable networks.
        """
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "photo": str(photo_url or ""),
            "caption": str(caption or ""),
        }
        if caption_entities:
            payload["caption_entities"] = caption_entities
        payload = self._payload_with_parse_mode(payload, text_for_check=caption)
        return await self.call("sendPhoto", json_payload=payload, log_ctx="notify:sendPhotoUrl")
