from __future__ import annotations

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

import random
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Optional


def get_retry_after_seconds(exc: BaseException) -> Optional[float]:
    """Extract Retry-After header from httpx.HTTPStatusError (best-effort)."""
    try:
        # First: integration-provided hint (e.g. Telegram 429 parameters.retry_after)
        ra_attr = getattr(exc, "retry_after", None)
        if ra_attr is not None:
            try:
                ra = float(ra_attr)
                return ra if ra > 0 else 0.0
            except Exception:
                biz.detail(
                    "⚠️ 解析 retry_after 属性失败：无法将 retry_after 值转换为浮点数。"
                    "可能原因：属性值格式不正确或类型不匹配。"
                    "影响：将忽略此属性，使用默认退避策略",
                    exc_info=True,
                )
                pass

        resp = getattr(exc, "response", None)
        if resp is None:
            return None
        headers = getattr(resp, "headers", None)
        if not headers:
            return None
        ra = headers.get("Retry-After") or headers.get("retry-after")
        if not ra:
            return None
        ra_s = str(ra).strip()
        if not ra_s:
            return None
        if ra_s.isdigit():
            return float(int(ra_s))
        dt = parsedate_to_datetime(ra_s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        sec = (dt - now).total_seconds()
        return float(sec) if sec > 0 else 0.0
    except Exception:
        biz.detail(
            "⚠️ 解析 Retry-After 头失败：无法从 HTTP 响应头中提取重试等待时间。"
            "可能原因：响应头格式不标准或日期解析失败。"
            "影响：将使用默认退避策略而非服务器建议的等待时间",
            exc_info=True,
        )
        return None


def compute_backoff_seconds(
    *,
    attempts: int,
    base_backoff: float,
    cap: Optional[float],
    jitter_ratio: float,
    retry_after: Optional[float],
) -> float:
    """Compute exponential backoff with optional cap, retry-after and jitter."""
    attempts = max(1, int(attempts or 1))
    backoff = float(base_backoff) * (2 ** (attempts - 1))

    if cap is not None:
        try:
            backoff = min(backoff, float(cap))
        except Exception:
            biz.detail(
                "⚠️ 应用退避上限失败：无法将退避上限值转换为浮点数。"
                "可能原因：配置值格式不正确。"
                "影响：将使用未限制的退避时间",
                exc_info=True,
            )
            pass

    if retry_after is not None:
        try:
            backoff = max(backoff, float(retry_after))
        except Exception:
            biz.detail(
                "⚠️ 应用 retry_after 失败：无法将服务器建议的等待时间应用到退避策略。"
                "可能原因：retry_after 值格式不正确。"
                "影响：将使用计算的退避时间而非服务器建议值",
                exc_info=True,
            )
            pass

    jr = 0.0
    try:
        jr = float(jitter_ratio)
    except Exception:
        biz.detail(
            "⚠️ 解析抖动比例失败：无法将 jitter_ratio 转换为浮点数。"
            "可能原因：配置值格式不正确。"
            "影响：将不应用抖动，可能导致重试请求集中",
            exc_info=True,
        )
        jr = 0.0
    if jr > 0 and backoff > 0:
        spread = backoff * min(max(jr, 0.0), 1.0)
        backoff = max(0.0, backoff + random.uniform(-spread, spread))
        if cap is not None:
            try:
                backoff = min(backoff, float(cap))
            except Exception:
                biz.detail(
                    "⚠️ 应用抖动后退避上限失败：无法在添加抖动后重新应用退避上限。"
                    "可能原因：cap 值格式不正确。"
                    "影响：退避时间可能超过预期上限",
                    exc_info=True,
                )
                pass

    return float(backoff)
