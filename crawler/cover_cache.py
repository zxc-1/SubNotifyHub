from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_float, env_int, env_str
from core.logging import get_biz_logger
from core.suppress import suppress

try:
    from PIL import Image  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    Image = None  # type: ignore


def _require_pil() -> None:
    """Ensure Pillow is available before image processing."""
    if Image is None:  # pragma: no cover
        raise RuntimeError("Pillow (PIL) is required to process cover images. Install `pillow` or disable cover fetching.")


DEFAULT_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"

biz = get_biz_logger(__name__)

# ----------------------------
# Config
# ----------------------------


# 默认放 /data 卷：重建容器不丢。旧默认 /app/data/cover_cache 在镜像里写不了（/app 属 root），
# 一直静默落进 DATA_FALLBACK_ROOT（容器 /tmp）。显式配成 /app/ 下的旧值照旧兜底，但会登记、在 /health 报出来。
DEFAULT_COVER_CACHE_DIR = "/data/cover_cache"
_LEGACY_MANAGED_PREFIX = "/app"


def cache_dir() -> Path:
    configured = (env_str("COVER_CACHE_DIR", DEFAULT_COVER_CACHE_DIR) or "").strip() or DEFAULT_COVER_CACHE_DIR
    prefix = _LEGACY_MANAGED_PREFIX if configured.startswith(_LEGACY_MANAGED_PREFIX + "/") else "/data"
    resolved, _used_fallback = resolve_file_with_data_fallback(configured, fallback_name="cover_cache", managed_prefix=prefix, is_dir=True)
    return resolved


def max_files() -> int:
    try:
        return env_int("COVER_CACHE_MAX_FILES", 20000, min_value=1)
    except Exception:
        return 20000


def max_gb() -> float:
    try:
        return env_float("COVER_CACHE_MAX_GB", 20.0, min_value=0.1)
    except Exception:
        return 20.0


# 缓存和 crawler 库、NSFW 导入共用 /data 这块盘；预览图按原图大小缓存，只看上面两个上限能把盘写满。
# 剩余空间低于这个值（GB，0 关闭）时按最久没用的先删。默认 5 GB 留够一次导入：源文件 + public.db + WAL + 64 MB。
def min_free_gb() -> float:
    try:
        return env_float("COVER_CACHE_MIN_FREE_GB", 5.0, min_value=0.0)
    except Exception:
        return 5.0


def fetch_timeout() -> float:
    try:
        return env_float("COVER_FETCH_TIMEOUT", 6.0, min_value=1.0)
    except Exception:
        return 6.0


def fail_cooldown_sec() -> int:
    try:
        return env_int("COVER_FAIL_COOLDOWN_SEC", 1800, min_value=0)
    except Exception:
        return 1800


def img_format() -> str:
    fmt = (env_str("COVER_FMT", "webp") or "webp").strip().lower()
    return "webp" if fmt not in ("webp", "jpeg", "jpg", "png") else fmt


def img_quality() -> int:
    try:
        q = env_int("COVER_QUALITY", 75, min_value=1, max_value=100)
        return max(30, min(95, q))
    except Exception:
        return 75


def user_agent() -> str:
    return (env_str("COVER_FETCH_UA", DEFAULT_UA) or DEFAULT_UA).strip()


def _failures_path() -> Path:
    return cache_dir() / "failures.json"


def _read_failures() -> dict:
    p = _failures_path()
    try:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8") or "{}") or {}
    except Exception:
        return {}
    return {}


def _write_failures(d: dict) -> None:
    p = _failures_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _now() -> int:
    return int(time.time())


def _in_cooldown(url: str) -> bool:
    if not url:
        return False
    d = _read_failures()
    ts = int(d.get(url, 0) or 0)
    return (_now() - ts) < fail_cooldown_sec()


def _mark_failed(url: str) -> None:
    if not url:
        return
    d = _read_failures()
    d[url] = _now()
    # keep the file from growing forever
    if len(d) > 20000:
        # drop oldest 10%
        items = sorted(d.items(), key=lambda kv: kv[1])
        for k, _ in items[: max(1, len(items) // 10)]:
            d.pop(k, None)
    _write_failures(d)


def _touch(path: Path) -> None:
    try:
        os.utime(path, None)
    except Exception as e:
        suppress(site="crawler/cover_cache:touch", exc=e, fallback=None)


# ----------------------------
# Image helpers
# ----------------------------


def _resize_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    """Center-crop to fill (cover)."""
    img = img.convert("RGB")
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return img

    target_ratio = w / h
    src_ratio = iw / ih

    if src_ratio > target_ratio:
        # too wide -> crop width
        new_w = int(ih * target_ratio)
        left = (iw - new_w) // 2
        img = img.crop((left, 0, left + new_w, ih))
    else:
        # too tall -> crop height
        new_h = int(iw / target_ratio)
        top = (ih - new_h) // 2
        img = img.crop((0, top, iw, top + new_h))

    return img.resize((w, h), Image.LANCZOS)


def _safe_ext(fmt: str) -> str:
    if fmt == "jpg":
        return "jpeg"
    return fmt


def _make_cache_relpath(item_id: int | str, w: int, h: int, fmt: str, variant: str = "") -> str:
    # shard by id to avoid huge single directory
    sid = str(item_id or "").replace("-", "")
    shard1 = sid[:2] or "xx"
    shard2 = sid[2:4] or "yy"
    # variant 命名空间：竖封（外部元数据）与本地横图缓存隔离，避免补全竖封后命中旧横图缓存。
    # variant 为空时路径与竖封引入前逐字节等价，不影响存量缓存。
    name = f"{item_id}.{variant}" if variant else str(item_id)
    return f"covers/{w}x{h}/{shard1}/{shard2}/{name}.{_safe_ext(fmt)}"


def _abs_from_rel(rel: str) -> Path:
    return cache_dir() / rel


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


async def download_image(url: str, referer: Optional[str] = None) -> Optional[bytes]:
    if not url:
        return None
    timeout = httpx.Timeout(fetch_timeout(), connect=fetch_timeout())
    headers = {"User-Agent": user_agent()}
    if referer:
        headers["Referer"] = referer
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            r = await client.get(url, headers=headers)
            if r.status_code >= 400:
                return None
            ct = (r.headers.get("content-type") or "").lower()
            if "image" not in ct and len(r.content) < 32:
                return None
            return bytes(r.content)
    except Exception:
        return None


# 这段时间内写过或读过的文件不为腾空间而删：刚写进缓存、正要返回给浏览器的封面删了，本次请求就拿不到图。
_FREE_SPACE_GRACE_SEC = 120.0


def _evict_for_free_space(base: Path, files: list, total: int) -> tuple[list, int]:
    """剩余空间低于 min_free_gb() 时，从最久没用的删起，删够差额为止。返回剩下的文件和总大小。"""
    reserve = int(min_free_gb() * (1024**3))
    if reserve <= 0:
        return files, total
    try:
        free = int(shutil.disk_usage(base).free)
    except Exception as e:
        return suppress(site="crawler/cover_cache:disk_usage", exc=e, fallback=(files, total))
    deficit = reserve - free
    if deficit <= 0:
        return files, total
    files = sorted(files, key=lambda t: t[0])  # oldest first
    cutoff = time.time() - _FREE_SPACE_GRACE_SEC
    freed = 0
    i = 0
    while i < len(files) and freed < deficit and files[i][0] < cutoff:
        _, sz, p = files[i]
        try:
            p.unlink(missing_ok=True)
        except Exception as e:
            suppress(site="crawler/cover_cache:evict_free_space", exc=e, fallback=None)
        freed += sz
        i += 1
    if i:
        biz.warn(
            "⚠️ 封面缓存清理：磁盘剩余空间低于下限，已删除最久没用的封面和预览图（之后按需重新下载）。"
            "建议：清理或扩容数据盘；COVER_CACHE_MIN_FREE_GB 是给数据库和导入留的空间，不要为了多缓存而调低。",
            删除文件数=i,
            释放空间=f"{freed / 1024**2:.1f} MB",
            清理前剩余空间=f"{free / 1024**3:.2f} GB",
            剩余空间下限=f"{reserve / 1024**3:.2f} GB",
            reason="cover_cache_disk_low",
        )
    return files[i:], total - freed


def ensure_cache_limits() -> None:
    """LRU eviction by atime/mtime. Cheap and effective."""
    base = cache_dir()
    base.mkdir(parents=True, exist_ok=True)
    max_f = max_files()
    max_b = int(max_gb() * (1024**3))

    files = []
    total = 0
    for p in base.rglob("*"):
        if not p.is_file():
            continue
        # ignore failures.json
        if p.name == "failures.json":
            continue
        try:
            st = p.stat()
        except Exception:
            continue
        total += st.st_size
        at = getattr(st, "st_atime", st.st_mtime)
        files.append((at, st.st_size, p))

    files, total = _evict_for_free_space(base, files, total)
    if (max_f and len(files) > max_f) or (max_b and total > max_b):
        files.sort(key=lambda t: t[0])  # oldest first
        # delete until under both limits
        i = 0
        while i < len(files) and ((max_f and len(files) - i > max_f) or (max_b and total > max_b)):
            _, sz, p = files[i]
            try:
                p.unlink(missing_ok=True)
            except Exception as e:
                suppress(site="crawler/cover_cache:evict_unlink", exc=e, fallback=None)
            total -= sz
            i += 1


@dataclass
class CoverResult:
    path: Path
    relpath: str
    mime: str


def placeholder_path(static_dir: Path) -> Path:
    # Reuse existing placeholder in static assets
    cand = static_dir / "img" / "poster_placeholder.svg"
    return cand


def mime_for_path(p: Path) -> str:
    suf = p.suffix.lower()
    if suf == ".webp":
        return "image/webp"
    if suf in (".jpg", ".jpeg"):
        return "image/jpeg"
    if suf == ".png":
        return "image/png"
    if suf == ".gif":
        return "image/gif"
    if suf == ".svg":
        return "image/svg+xml"
    return "application/octet-stream"


def _parse_cover_urls(preview_images: str) -> list[str]:
    raw = str(preview_images or "").strip()
    if not raw:
        return []

    urls: list[str] = []
    if raw.lstrip().startswith("["):
        try:
            arr = json.loads(raw)
            if isinstance(arr, list):
                urls = [str(item).strip() for item in arr if str(item).strip()]
        except Exception:
            urls = []
    if urls:
        normalized: list[str] = []
        for item in urls:
            parts = item.split(",") if "," in item else [item]
            normalized.extend(part.strip() for part in parts if part.strip())
        urls = normalized
    else:
        urls = [part.strip() for part in (raw.split(",") if "," in raw else raw.split()) if part.strip()]

    hxmmdd: list[str] = []
    imgfor80: list[str] = []
    other: list[str] = []
    for url in urls:
        if "hxmmdd.com" in url:
            hxmmdd.append(url)
        elif "imgfor80.me" in url:
            imgfor80.append(url)
        else:
            other.append(url)
    return hxmmdd + imgfor80 + other


def _resolve_cover_candidates(*, cover_url: str, preview_images: str) -> list[str]:
    explicit = str(cover_url or "").strip()
    preview_urls = _parse_cover_urls(preview_images)
    if explicit:
        return [explicit, *[url for url in preview_urls if url != explicit]]
    return preview_urls


def _resolve_cover_candidate_pairs(
    *,
    external_cover_url: str,
    external_referer: str,
    cover_url: str,
    preview_images: str,
    referer: str,
) -> list[tuple[str, str | None]]:
    """按优先级组装 (url, referer) 候选：外部竖封（带 provider_url referer 绕防盗链）在前，
    本地封面/预览图（带 detail_url referer）在后，去重保留首次出现。
    无竖封时退化为纯本地候选，行为与竖封引入前逐项等价。"""
    local_referer = referer or None
    pairs: list[tuple[str, str | None]] = []
    external = str(external_cover_url or "").strip()
    if external:
        pairs.append((external, (external_referer or "").strip() or None))
    for url in _resolve_cover_candidates(cover_url=cover_url, preview_images=preview_images):
        pairs.append((url, local_referer))
    seen: set[str] = set()
    deduped: list[tuple[str, str | None]] = []
    for url, ref in pairs:
        if url in seen:
            continue
        seen.add(url)
        deduped.append((url, ref))
    return deduped


def _raw_image_format(data: bytes, source_url: str) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"

    suffix = Path(urlparse(source_url).path).suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "jpeg"
    if suffix == ".png":
        return "png"
    if suffix == ".webp":
        return "webp"
    if suffix == ".gif":
        return "gif"
    return "jpeg"


def _find_existing_cache(item_id: int | str, w: int, h: int, preferred_fmt: str, variant: str = "") -> tuple[Path, str] | None:
    seen: set[Path] = set()
    for fmt in (preferred_fmt, "webp", "jpeg", "png", "gif"):
        rel = _make_cache_relpath(item_id, w, h, fmt, variant)
        path = _abs_from_rel(rel)
        if path in seen:
            continue
        seen.add(path)
        if path.exists():
            return path, rel
    return None


def _store_raw_cover(*, item_id: int | str, w: int, h: int, source_url: str, data: bytes, variant: str = "") -> CoverResult:
    fmt = _raw_image_format(data, source_url)
    rel = _make_cache_relpath(item_id, w, h, fmt, variant)
    path = _abs_from_rel(rel)
    _ensure_parent(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    _touch(path)
    ensure_cache_limits()
    return CoverResult(path=path, relpath=rel, mime=mime_for_path(path))


def _normalize_cover_request(*, item_id: int | str, w: int, h: int) -> tuple[int | None, int, int]:
    width = max(64, min(2000, int(w or 360)))
    height = max(64, min(2000, int(h or 540)))
    try:
        article_id = int(str(item_id).strip())
    except Exception:
        return None, width, height
    return article_id, width, height


async def _load_cover_row(pool, article_id: int) -> dict[str, str] | None:
    row = await pool.fetchrow(
        """
        SELECT detail_url, preview_images, cover_url, number
        FROM public.article
        WHERE id = $1::bigint
        """,
        article_id,
    )
    if not row:
        return None
    external_cover, external_referer = await _load_external_cover(pool, str(row.get("number") or "").strip())
    return {
        "preview_images": str(row.get("preview_images") or "").strip(),
        "cover_url": str(row.get("cover_url") or "").strip(),
        "referer": str(row.get("detail_url") or "").strip(),
        "external_cover_url": external_cover,
        "external_referer": external_referer,
    }


async def _load_external_cover(pool, number: str) -> tuple[str, str]:
    """按番号取 external_metadata_cache 里成功补全的竖封 cover_url 及其 provider_url（作 referer）。
    无番号 / 无成功记录 / 查询异常时返回空串对，调用方据此完全走本地封面逻辑。"""
    if not number:
        return "", ""
    try:
        row = await pool.fetchrow(
            """
            SELECT cover_url, provider_url
            FROM crawler.external_metadata_cache
            WHERE number = $1 AND status = 'success' AND COALESCE(cover_url, '') <> ''
            ORDER BY COALESCE(fetched_at, updated_at) DESC
            LIMIT 1
            """,
            number,
        )
    except Exception as e:
        suppress(site="crawler/cover_cache:load_external_cover", exc=e, fallback=None)
        return "", ""
    if not row:
        return "", ""
    return str(row.get("cover_url") or "").strip(), str(row.get("provider_url") or "").strip()


def _placeholder_result(static_dir: Path) -> CoverResult:
    path = placeholder_path(static_dir)
    return CoverResult(path=path, relpath="", mime=mime_for_path(path))


async def _download_cover_bytes(*, cover_pairs: list[tuple[str, str | None]]) -> tuple[str, bytes | None]:
    """按候选顺序逐个下载，每个候选带自己的 referer（竖封用 provider_url，本地用 detail_url）。"""
    selected_url = ""
    data: bytes | None = None
    for candidate, candidate_referer in cover_pairs:
        selected_url = candidate
        if _in_cooldown(candidate) and Image is not None:
            continue
        data = await download_image(candidate, referer=candidate_referer)
        if data:
            break
        _mark_failed(candidate)
    return selected_url, data


def _store_processed_cover(*, item_id: int | str, w: int, h: int, data: bytes, source_url: str, variant: str = "") -> CoverResult:
    if Image is None:
        return _store_raw_cover(item_id=item_id, w=w, h=h, source_url=source_url, data=data, variant=variant)

    _require_pil()
    fmt = img_format()
    desired_rel = _make_cache_relpath(item_id, w, h, fmt, variant)
    desired_abs = _abs_from_rel(desired_rel)
    img = Image.open(BytesIO(data))
    img = _resize_cover(img, w, h)
    _ensure_parent(desired_abs)
    tmp = desired_abs.with_suffix(desired_abs.suffix + ".tmp")
    save_kwargs = {}
    if fmt == "webp":
        save_kwargs = {"quality": img_quality(), "method": 6}
    elif fmt in ("jpeg", "jpg"):
        save_kwargs = {"quality": img_quality(), "optimize": True}
    img.save(tmp, format=fmt.upper() if fmt != "jpg" else "JPEG", **save_kwargs)
    tmp.replace(desired_abs)
    _touch(desired_abs)
    ensure_cache_limits()
    return CoverResult(path=desired_abs, relpath=desired_rel, mime=mime_for_path(desired_abs))


async def get_or_build_cover(
    *,
    pool,
    item_id: int | str,
    w: int,
    h: int,
    static_dir: Path,
) -> CoverResult:
    """Return cached cover path.

    方案B + 全对齐：不依赖 crawler.crawler_items。
    - item_id 为 public.article.id，支持传入 str/int
    - cover_url 从 public.article.preview_images 推导（JSON 数组/逗号/空格分隔 best-effort）
    - 缓存文件仍然落到 COVER_CACHE_DIR（不写回数据库）
    """
    article_id, w, h = _normalize_cover_request(item_id=item_id, w=w, h=h)
    if article_id is None:
        return _placeholder_result(static_dir)

    row = await _load_cover_row(pool, article_id)
    if row is None:
        return _placeholder_result(static_dir)

    preview_images = row["preview_images"]
    cover_url = row["cover_url"]
    referer = row["referer"] or ""

    external_cover = str(row.get("external_cover_url", "") or "").strip()
    cover_pairs = _resolve_cover_candidate_pairs(
        external_cover_url=external_cover,
        external_referer=row.get("external_referer", ""),
        cover_url=cover_url,
        preview_images=preview_images,
        referer=referer,
    )

    # variant 命名空间：有竖封时用 "p"，与旧横图缓存（variant="")隔离，
    # 避免补全竖封后仍命中先前缓存的横图；无竖封时逐字节等价现状。
    variant = "p" if external_cover else ""

    fmt = img_format()
    existing = _find_existing_cache(item_id, w, h, fmt, variant)
    if existing is not None:
        desired_abs, desired_rel = existing
        _touch(desired_abs)
        ensure_cache_limits()
        return CoverResult(path=desired_abs, relpath=desired_rel, mime=mime_for_path(desired_abs))

    if cover_pairs and all(_in_cooldown(url) for url, _ in cover_pairs) and Image is not None:
        return _placeholder_result(static_dir)

    selected_url, data = await _download_cover_bytes(cover_pairs=cover_pairs)
    if not data:
        return _placeholder_result(static_dir)

    try:
        return _store_processed_cover(item_id=item_id, w=w, h=h, data=data, source_url=selected_url, variant=variant)
    except Exception as e:
        suppress(site="crawler/cover_cache:download_or_process", exc=e, fallback=None)
        _mark_failed(selected_url)
        return _placeholder_result(static_dir)
