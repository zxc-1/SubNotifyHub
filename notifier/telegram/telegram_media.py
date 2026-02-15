from __future__ import annotations

import asyncio
import mimetypes
import re
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from core.logging import get_biz_logger
from ports.app_context import get_ctx_optional
from ports.http_client import AsyncHttpClient, HttpRequestError, HttpTimeoutError
from settings.timeouts import TimeoutCategory, get_timeout

from .types import PhotoBytes

biz = get_biz_logger(__name__)


def safe_url_for_log(u: Optional[str]) -> str:
    """Log-friendly url (drops query) to avoid leaking api_key."""
    if not u:
        return ""
    try:
        s = urlsplit(str(u))
        return f"{s.scheme}://{s.netloc}{s.path}"
    except Exception:
        biz.detail("⚠️ 解析 URL 失败", exc_info=True)
        return "<invalid-url>"


_CD_FILENAME_RE = re.compile(r"filename\*=UTF-8''([^;]+)|filename=\"?([^;\"]+)\"?", re.I)


def _guess_filename(url: str, content_type: str) -> str:
    """Best-effort filename for Telegram multipart upload."""
    try:
        path = urlsplit(url).path
        name = Path(path).name
    except Exception:
        biz.detail("⚠️ 从 URL 提取文件名失败", exc_info=True)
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
        biz.warning("⚠️ 读取本地封面失败", path=path, error=str(exc))
        return None


async def download_remote_image(url: str, *, kind: str = "") -> Optional[PhotoBytes]:
    """Download remote image and return bytes + filename + content-type."""
    if not url:
        return None

    http: AsyncHttpClient | None = None
    ctx = get_ctx_optional()
    if ctx is not None:
        try:
            http = getattr(ctx, "http_client", None)
        except Exception:
            biz.detail("⚠️ 获取 ctx.http_client 失败", exc_info=True)
            http = None
    if http is None:
        biz.detail("ℹ️ ctx.http_client 不可用，跳过远程图片下载")
        return None

    try:
        resp = await http.get(url, timeout=get_timeout(TimeoutCategory.TG_API))
        if int(resp.status_code) != 200:
            if kind == "fanart_url":
                biz.warning("⚠️ fanart_url 下载失败", status=resp.status_code, url=safe_url_for_log(url))
            else:
                biz.detail("ℹ️ 下载图片非 200 响应", status=resp.status_code, url=safe_url_for_log(url))
            return None

        ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        if not ctype.startswith("image/"):
            if kind == "fanart_url":
                biz.warning("⚠️ fanart_url 返回非图片", content_type=ctype, url=safe_url_for_log(url))
            else:
                biz.detail("ℹ️ 下载内容非图片", content_type=ctype, url=safe_url_for_log(url))
            return None

        filename = ""
        cd = resp.headers.get("content-disposition") or ""
        if cd:
            m = _CD_FILENAME_RE.search(cd)
            if m:
                filename = (m.group(1) or m.group(2) or "").strip()
                # best-effort sanitize (drop any query/fragment)
                try:
                    filename = urlsplit(filename).path
                except Exception:
                    biz.detail("⚠️ 清理文件名失败", exc_info=True)
                    pass

        if not filename:
            filename = _guess_filename(url, ctype)
        else:
            if not Path(filename).suffix:
                filename = filename + (mimetypes.guess_extension(ctype) or "")

        return PhotoBytes(data=resp.content, filename=filename, content_type=ctype)

    except (HttpTimeoutError, HttpRequestError):
        if kind == "fanart_url":
            biz.warning("⚠️ fanart_url 下载异常", url=safe_url_for_log(url), exc_info=True)
        else:
            biz.detail("ℹ️ 下载图片失败", url=safe_url_for_log(url), exc_info=True)
        return None
    except Exception:
        if kind == "fanart_url":
            biz.warning("⚠️ fanart_url 下载异常", url=safe_url_for_log(url), exc_info=True)
        else:
            biz.detail("ℹ️ 下载图片失败", url=safe_url_for_log(url), exc_info=True)
        return None
