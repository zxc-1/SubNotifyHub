from __future__ import annotations

from typing import Any, Mapping

import httpx

from core.logging import get_biz_logger
from settings.urls import get_telegram_api_url

biz = get_biz_logger(__name__)


def _attach_status_for_error_response(data: Any, status_code: int) -> Any:
    if not isinstance(data, dict):
        return data
    if data.get("ok") is True and int(status_code or 0) < 400:
        return data
    enriched = dict(data)
    enriched.setdefault("_status", int(status_code or 0))
    return enriched


class LocalTelegramFallbackCaller:
    """Minimal Telegram Bot API caller."""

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
                resp = await client.post(
                    url,
                    data=payload,
                    files=dict(files or {}),
                    timeout=self._timeout,
                )
            else:
                resp = await client.post(url, json=payload, timeout=self._timeout)

            try:
                data = resp.json()
                data = _attach_status_for_error_response(data, resp.status_code)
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
                        return _attach_status_for_error_response(resp2.json(), int(getattr(resp2, "status_code", 0) or 0))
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

            return _attach_status_for_error_response(data, int(getattr(resp, "status_code", 0) or 0))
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


__all__ = ["LocalTelegramFallbackCaller"]
