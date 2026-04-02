from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Optional

import httpx

from core.cache.poster_cache_fetch import download_image_bytes
from core.cache.poster_cache_keys import safe_url_for_log
from core.http import get_http_client
from core.logging import get_biz_logger
from core.storage.file_lock import file_lock

biz = get_biz_logger(__name__)

# In-process short negative cache to avoid hammering the same failing cover_url.
# key: normalized url (without query), value: next_allowed_ts
_COVER_FAIL_UNTIL: dict[str, float] = {}


def _now() -> float:
    return time.monotonic()


def _normalize_for_fail_cache(url: str) -> str:
    # Drop query to avoid leaking api_key and to dedup common Emby URLs.
    return safe_url_for_log(str(url or ""))


def _existing_cover_path(path: Path) -> Optional[str]:
    try:
        if path.is_file() and path.stat().st_size > 0:
            return str(path)
    except OSError:
        return None
    return None


def _mark_cover_fetch_failed(url_norm: str, ttl_sec: float) -> None:
    _COVER_FAIL_UNTIL[url_norm] = _now() + float(ttl_sec)


def _cover_fetch_headers(cover_url: str) -> dict[str, str]:
    return {
        "User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Mobile Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": str(cover_url),
    }


def _write_bytes_atomic(data: bytes, dst_path: Path) -> None:
    tmp = dst_path.with_suffix(dst_path.suffix + ".tmp")
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_bytes(data)
    tmp.replace(dst_path)


async def _download_cover_to_path(
    *,
    dst: Path,
    cover_url: str,
    media_dir: Path,
    url_norm: str,
    fail_ttl_sec: float,
) -> Optional[str]:
    client = await get_http_client()
    timeout = httpx.Timeout(connect=6.0, read=18.0, write=12.0, pool=6.0)
    biz.step("从 NFO 的 cover_url 拉取封面并落盘为 poster.jpg", 地址=url_norm, 媒体目录=str(media_dir))
    dl = await download_image_bytes(
        client=client,
        url=str(cover_url),
        headers=_cover_fetch_headers(cover_url),
        allowed_mimes={"image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif", "image/avif"},
        max_bytes=25 * 1024 * 1024,
        chunk_size=65536,
        timeout=timeout,
    )
    if not dl:
        _mark_cover_fetch_failed(url_norm, fail_ttl_sec)
        biz.warn(
            "⚠️ cover_url 下载失败：已进入冷却。建议检查封面地址是否可访问、网络/代理是否通畅。",
            地址=url_norm,
            冷却秒=int(fail_ttl_sec),
        )
        return None

    content_bytes, _ext, content_type, total = dl
    try:
        _write_bytes_atomic(content_bytes, dst)
    except OSError as e:
        _mark_cover_fetch_failed(url_norm, fail_ttl_sec)
        biz.fail(
            "❌ cover_url 落盘失败：写入 poster.jpg 失败（已进入冷却）。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查磁盘空间、目录写权限，或媒体目录是否为只读挂载",
            地址=url_norm,
            媒体目录=str(media_dir),
            错误=type(e).__name__,
            exc_info=True,
        )
        return None

    biz.ok("✅ cover_url 已落盘为 poster.jpg", 路径=str(dst), 大小=total, 内容类型=content_type)
    return str(dst)


async def ensure_local_poster_from_cover_url(
    *,
    media_dir: Path,
    cover_url: str,
    target_name: str = "poster.jpg",
    fail_ttl_sec: float = 600.0,
) -> Optional[str]:
    """Download cover_url into media_dir as poster.jpg (best-effort).

    This is designed for adult libraries where the media folder is writable and
    contains NFO/JPG sidecars.

    Logging policy:
      - Any failure MUST be visible in logs (no silent swallow).
      - We keep a short negative cache so repeated events won't spam the same failing URL.
    """

    if not cover_url:
        return None

    try:
        media_dir = Path(media_dir)
    except Exception:
        biz.fail("❌ cover_url 落盘失败：媒体目录参数非法。建议检查调用方传入的路径是否为空或包含非法字符。", 媒体目录=repr(media_dir), exc_info=True)
        return None

    if not media_dir.exists() or not media_dir.is_dir():
        biz.warn(
            "⚠️ cover_url 落盘已跳过：媒体目录不存在或不是目录。建议检查入库路径映射是否正确、目录是否有读取权限。",
            媒体目录=str(media_dir),
        )
        return None

    url_norm = _normalize_for_fail_cache(cover_url)
    until = _COVER_FAIL_UNTIL.get(url_norm)
    if until and until > _now():
        biz.detail("ℹ️ cover_url 落盘已跳过：近期已失败过（冷却中）", 地址=url_norm, 冷却剩余秒=round(until - _now(), 1))
        return None

    dst = media_dir / str(target_name or "poster.jpg")
    existing = _existing_cover_path(dst)
    if existing:
        return existing
    if dst.exists():
        biz.warn_once(
            "ℹ️ poster.jpg 检测失败（将继续尝试重新下载）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            路径=str(dst),
            exc_info=True,
        )

    lock_path = media_dir / ".cover_fetch.lock"

    try:
        with file_lock(lock_path):
            existing = _existing_cover_path(dst)
            if existing:
                return existing
            return await _download_cover_to_path(
                dst=dst,
                cover_url=cover_url,
                media_dir=media_dir,
                url_norm=url_norm,
                fail_ttl_sec=fail_ttl_sec,
            )

    except asyncio.CancelledError:
        raise
    except (OSError, RuntimeError, httpx.HTTPError) as e:
        _mark_cover_fetch_failed(url_norm, fail_ttl_sec)
        biz.fail(
            "❌ cover_url 落盘异常（已进入冷却）。建议检查网络/代理、封面站点是否可达，以及目录写权限：详情见字段。",
            地址=url_norm,
            媒体目录=str(media_dir),
            错误=type(e).__name__,
            exc_info=True,
        )
        return None
    except Exception as e:
        _mark_cover_fetch_failed(url_norm, fail_ttl_sec)
        biz.fail(
            "❌ cover_url 落盘发生未预期异常（已进入冷却）。建议把异常栈和媒体目录路径发给开发者定位：详情见字段。",
            地址=url_norm,
            媒体目录=str(media_dir),
            错误=type(e).__name__,
            exc_info=True,
        )
        return None
