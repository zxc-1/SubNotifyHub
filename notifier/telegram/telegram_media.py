from __future__ import annotations

import asyncio
import mimetypes
import re
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from core.env_utils import env_bool, env_int
from core.logging import get_biz_logger
from ports.app_context import get_ctx_optional
from ports.http_client import AsyncHttpClient, HttpRequestError, HttpTimeoutError
from settings.timeouts import TimeoutCategory, get_timeout

from .flow_types import TelegramImageFetchState
from .types import PhotoBytes

biz = get_biz_logger(__name__)


# fanart_url 404 冷却（黑名单）
# 目的：避免 Emby 导入阶段对同一个无效 backdrop URL 反复请求（大量 404 会拖慢导入，也会刷爆日志）
# key：规范化后的地址（去掉 query，避免泄露 api_key）
# value：允许下次尝试的时间戳（monotonic）
_FANART_404_UNTIL: dict[str, float] = {}


def _now() -> float:
    return time.monotonic()


def _fanart_404_cooldown_enabled() -> bool:
    return env_bool("TG_FANART_404_COOLDOWN_ENABLED", True)


def _fanart_404_cooldown_sec() -> int:
    # 默认 10 分钟，最大 24 小时
    return env_int("TG_FANART_404_COOLDOWN_SECONDS", 600, min_value=0, max_value=86400)


def _maybe_purge_fail_cache() -> None:
    # best-effort：避免 dict 无限增长
    try:
        if len(_FANART_404_UNTIL) < 800:
            return
        now = _now()
        expired = [k for k, until in _FANART_404_UNTIL.items() if float(until) <= now]
        for k in expired[:1200]:
            _FANART_404_UNTIL.pop(k, None)
    except Exception:
        return


def safe_url_for_log(u: Optional[str]) -> str:
    """Log-friendly url (drops query) to avoid leaking api_key."""
    if not u:
        return ""
    try:
        s = urlsplit(str(u))
        return f"{s.scheme}://{s.netloc}{s.path}"
    except Exception as e:
        biz.warn_once(
            "⚠️ 解析地址失败：将使用 <invalid-url> 作为占位，便于后续排查。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e
        )
        return "<invalid-url>"


_CD_FILENAME_RE = re.compile(r"filename\*=UTF-8''([^;]+)|filename=\"?([^;\"]+)\"?", re.I)


def _guess_filename(url: str, content_type: str) -> str:
    """Best-effort filename for Telegram multipart upload."""
    try:
        path = urlsplit(url).path
        name = Path(path).name
    except Exception as e:
        biz.warn_once("⚠️ 从 URL 提取文件名失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        name = ""

    ext = Path(name).suffix.lower() if name else ""
    if not ext:
        guess = mimetypes.guess_extension((content_type or "").split(";")[0].strip()) or ""
        if guess == ".jpe":
            guess = ".jpg"
        ext = guess
        name = (name or "image") + (ext or "")

    name = name or "image" + (ext or ".jpg")
    if len(name) > 120:
        stem = Path(name).stem[:80]
        name = stem + (Path(name).suffix or "")
    return name


async def load_local_image(path: str) -> Optional[PhotoBytes]:
    """Load a local image file into bytes (non-blocking)."""
    try:
        p = Path(path)
        data = await asyncio.to_thread(p.read_bytes)
        ext = p.suffix.lower()
        ctype = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".gif": "image/gif",
            ".avif": "image/avif",
        }.get(ext, "application/octet-stream")
        return PhotoBytes(data=data, filename=p.name, content_type=ctype)
    except Exception as exc:
        biz.warn(
            "⚠️ 读取本地封面失败：将回退到远程封面或纯文本通知。建议检查文件是否存在、权限是否可读。",
            路径=str(path)[:400],
            错误=str(exc)[:260],
        )
        return None


def _is_fanart_kind(kind: str) -> bool:
    return kind == "fanart_url"


def _get_ctx_http_client() -> AsyncHttpClient | None:
    http: AsyncHttpClient | None = None
    ctx = get_ctx_optional()
    if ctx is None:
        return None
    try:
        http = getattr(ctx, "http_client", None)
    except Exception as exc:
        biz.warn_once("⚠️ 获取 ctx.http_client 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
        return None
    return http


def _log_http_client_missing() -> None:
    biz.warn(
        "⚠️ 远程图片下载已跳过：HTTP 客户端不可用，无法下载远程图片。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "将继续尝试其他图片来源或回退为纯文本。建议检查应用上下文/HTTP 适配器初始化。",
        原因="http_client 缺失",
        reason="http_client_missing",
    )


def _should_skip_fanart_download(kind: str, url_norm: str) -> bool:
    if not _is_fanart_kind(kind) or not _fanart_404_cooldown_enabled():
        return False
    try:
        until = _FANART_404_UNTIL.get(url_norm)
        if until and float(until) > _now():
            left = round(float(until) - _now(), 1)
            biz.warn(
                "⚠️ fanart_url 下载已跳过：近期返回 404（冷却中），避免反复请求导致 Emby 压力增大。建议确认该影片是否有背景图/等待 Emby 生成 backdrop",
                地址=url_norm,
                冷却剩余秒=left,
                原因="fanart_url_404_冷却",
                reason="fanart_url_404_cooldown",
            )
            return True
    except Exception:
        biz.warn_once("⚠️ 非关键异常已忽略：ℹ️ fanart_url 冷却检查异常（已忽略，将继续尝试下载）。", 地址=url_norm, exc_info=True)
    _maybe_purge_fail_cache()
    return False


def _log_non_200_response(kind: str, url_norm: str, status_code: int) -> None:
    if _is_fanart_kind(kind):
        if status_code in (404, 410) and _fanart_404_cooldown_enabled() and _fanart_404_cooldown_sec() > 0:
            ttl = int(_fanart_404_cooldown_sec())
            _FANART_404_UNTIL[url_norm] = _now() + float(ttl)
            biz.warn(
                "⚠️ fanart_url 返回 404：未找到背景图（已进入冷却，后续将暂时跳过下载）。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议：确认 Emby 是否已生成背景图（Backdrop），或等待导入完成后再试",
                地址=url_norm,
                状态码=status_code,
                冷却秒=ttl,
                原因="fanart_url_404",
                reason="fanart_url_404",
            )
            return
        biz.warn(
            "⚠️ fanart_url 下载失败：Emby 返回非 200 响应，将回退到海报或纯文本通知。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 Emby 是否可访问、是否需要鉴权/反代",
            地址=url_norm,
            状态码=status_code,
            原因="fanart_url_non_200",
            reason="fanart_url_non_200",
        )
        return
    biz.warn(
        "⚠️ 下载远程图片失败：返回非 200 响应，将尝试下一个图片来源或回退为纯文本。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议检查图片地址是否可访问、是否需要鉴权/反代、以及网络/代理是否稳定。",
        地址=url_norm,
        状态码=status_code,
        原因="remote_image_non_200",
        reason="remote_image_non_200",
    )


def _log_non_image_response(kind: str, url_norm: str, content_type: str) -> None:
    if _is_fanart_kind(kind):
        biz.warn(
            "⚠️ fanart_url 返回非图片内容：将回退到海报或纯文本通知。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 Emby 反代/鉴权是否返回了 HTML 登录页",
            地址=url_norm,
            内容类型=content_type,
            原因="fanart_url_non_image",
            reason="fanart_url_non_image",
        )
        return
    biz.warn(
        "⚠️ 下载远程图片失败：返回内容不是图片，将尝试下一个图片来源或回退为纯文本。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议检查图片源是否返回了 HTML 页面（常见于鉴权/反代/跳转），并确认该 URL 可直接访问。",
        地址=url_norm,
        内容类型=content_type,
        原因="remote_image_non_image",
        reason="remote_image_non_image",
    )


def _extract_response_filename(resp: Any, url: str, content_type: str) -> str:
    filename = ""
    content_disposition = resp.headers.get("content-disposition") or ""
    if content_disposition:
        match = _CD_FILENAME_RE.search(content_disposition)
        if match:
            filename = (match.group(1) or match.group(2) or "").strip()
            try:
                filename = urlsplit(filename).path
            except Exception as exc:
                biz.warn_once("⚠️ 清理文件名失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
    if not filename:
        return _guess_filename(url, content_type)
    if not Path(filename).suffix:
        return filename + (mimetypes.guess_extension(content_type) or "")
    return filename


def _build_photo_bytes(resp: Any, url: str, content_type: str) -> PhotoBytes:
    return PhotoBytes(
        data=resp.content,
        filename=_extract_response_filename(resp, url, content_type),
        content_type=content_type,
    )


def _handle_download_response(resp: Any, *, url: str, url_norm: str, kind: str) -> Optional[PhotoBytes]:
    status_code = int(resp.status_code)
    if status_code != 200:
        _log_non_200_response(kind, url_norm, status_code)
        return None

    content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
    if not content_type.startswith("image/"):
        _log_non_image_response(kind, url_norm, content_type)
        return None

    return _build_photo_bytes(resp, url, content_type)


def _log_network_error(kind: str, url_norm: str, exc: Exception) -> None:
    if _is_fanart_kind(kind):
        biz.warn(
            "⚠️ fanart_url 下载发生网络异常：将回退到海报或纯文本通知。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查网络/代理/Emby 反代是否稳定",
            地址=url_norm,
            错误=type(exc).__name__,
            exc_info=True,
            原因="fanart_url_network",
            reason="fanart_url_network",
        )
        return
    biz.warn(
        "⚠️ 下载远程图片失败：发生网络/超时错误，将尝试下一个图片来源或回退为纯文本。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议检查网络/代理是否稳定，以及图片源服务是否可达。",
        地址=url_norm,
        错误=type(exc).__name__,
        原因="remote_image_network",
        reason="remote_image_network",
        exc_info=True,
    )


def _log_unexpected_error(kind: str, url_norm: str, exc: Exception) -> None:
    if _is_fanart_kind(kind):
        biz.fail(
            "❌ fanart_url 下载发生未预期异常：将回退到海报或纯文本通知。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查日志中的异常栈，并反馈给开发者",
            地址=url_norm,
            错误=type(exc).__name__,
            exc_info=True,
        )
        return
    biz.warn(
        "⚠️ 下载远程图片失败：发生未预期异常，将尝试下一个图片来源或回退为纯文本。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议查看异常栈定位问题，并确认图片源返回是否异常。",
        地址=url_norm,
        错误=type(exc).__name__,
        原因="remote_image_unexpected",
        reason="remote_image_unexpected",
        exc_info=True,
    )


async def download_remote_image(url: str, *, kind: str = "") -> Optional[PhotoBytes]:
    """Download remote image and return bytes + filename + content-type."""
    if not url:
        return None

    state = TelegramImageFetchState(url=str(url or ""), kind=str(kind or ""))
    state.url_norm = safe_url_for_log(url)
    http = _get_ctx_http_client()
    if http is None:
        state.skip_reason = "http_client_missing"
        _log_http_client_missing()
        return None

    if _should_skip_fanart_download(state.kind, state.url_norm):
        state.skipped = True
        state.skip_reason = "fanart_404_cooldown"
        return None

    try:
        resp = await http.get(url, timeout=get_timeout(TimeoutCategory.TG_API))
        state.status_code = int(getattr(resp, "status_code", 0) or 0)
        state.photo_bytes = _handle_download_response(resp, url=url, url_norm=state.url_norm, kind=state.kind)
        if state.photo_bytes is not None:
            state.photo = state.photo_bytes
            state.content_type = state.photo_bytes.content_type
        return state.photo_bytes
    except (HttpTimeoutError, HttpRequestError) as exc:
        state.error = exc
        state.skip_reason = "remote_image_network"
        _log_network_error(state.kind, state.url_norm, exc)
    except Exception as exc:
        state.error = exc
        state.skip_reason = "remote_image_unexpected"
        _log_unexpected_error(state.kind, state.url_norm, exc)
    return None
