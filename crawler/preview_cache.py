"""预览图的服务端缓存：取到过的图存在磁盘上，再看同一张不走网络；取不到的在冷却期内不再重试。

放在封面缓存目录的 previews/ 下，与封面共用 ensure_cache_limits 的 LRU 淘汰；冷却时长沿用
COVER_FAIL_COOLDOWN_SEC。一个 URL 的内容基本不变，缓存不设过期。按调用方请求的 URL 记，
哪个镜像取到的都存在这个 URL 名下，下次直接命中。
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

from core.suppress import suppress
from crawler.cover_cache import cache_dir, ensure_cache_limits, fail_cooldown_sec
from crawler.preview_images import PreviewImage, fetch_preview_image, sniff_image_type

# 淘汰要遍历整个缓存目录，一页预览图有几十张，每存一张都扫一遍太贵
_EVICT_INTERVAL_SEC = 60.0
_last_evict = 0.0


def _entry(url: str) -> Path:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return cache_dir() / "previews" / digest[:2] / digest[2:4] / digest


def _read_cached(image_path: Path) -> PreviewImage | None:
    try:
        data = image_path.read_bytes()
    except OSError:
        return None
    mime = sniff_image_type(data[:12])
    try:
        if mime is None:
            image_path.unlink(missing_ok=True)  # 坏文件删掉，重新下载
        else:
            os.utime(image_path, None)  # LRU 按访问时间淘汰
    except OSError as exc:
        suppress(site="crawler/preview_cache:read", exc=exc, fallback=None)
    return PreviewImage(data=data, mime=mime) if mime else None


def _in_cooldown(fail_path: Path) -> bool:
    try:
        return time.time() - fail_path.stat().st_mtime < fail_cooldown_sec()
    except OSError:
        return False


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _maybe_evict() -> None:
    global _last_evict
    now = time.monotonic()
    if now - _last_evict >= _EVICT_INTERVAL_SEC:
        _last_evict = now
        ensure_cache_limits()


def _store(image_path: Path, fail_path: Path, image: PreviewImage | None) -> None:
    try:
        if image is None:
            _write_atomic(fail_path, b"")  # 失败时间记在 mtime 上
        else:
            _write_atomic(image_path, image.data)
            fail_path.unlink(missing_ok=True)
        _maybe_evict()
    except OSError as exc:
        suppress(site="crawler/preview_cache:store", exc=exc, fallback=None)


async def fetch_cached_preview(url: str, *, referer: str | None = None) -> PreviewImage | None:
    """先读磁盘缓存；没有且不在冷却期才下载，结果写回缓存。"""
    entry = _entry(url)
    image_path, fail_path = entry.with_suffix(".img"), entry.with_suffix(".fail")
    cached = _read_cached(image_path)
    if cached is not None:
        return cached
    if _in_cooldown(fail_path):
        return None
    image = await fetch_preview_image(url, referer=referer)
    _store(image_path, fail_path, image)
    return image


__all__ = ["fetch_cached_preview"]
