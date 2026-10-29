from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx

from core.env_utils import env_float, env_int, env_str
from core.preflight_helpers import dir_writable
from core.runtime_env import get_data_fallback_root
from core.suppress import suppress

try:
    from PIL import Image, ImageChops  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    Image = None  # type: ignore
    ImageChops = None  # type: ignore


def _require_pil() -> None:
    """Ensure Pillow is available before image processing."""
    if Image is None:  # pragma: no cover
        raise RuntimeError("Pillow (PIL) is required to process cover images. Install `pillow` or disable cover fetching.")


DEFAULT_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"

# ----------------------------
# Config
# ----------------------------


def cache_dir() -> Path:
    configured = Path(env_str("COVER_CACHE_DIR", "/app/data/cover_cache")).resolve()
    if str(configured).startswith("/app/") and not dir_writable(configured):
        fallback = (get_data_fallback_root() / "cover_cache").resolve()
        return fallback
    return configured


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


# DVD 封套（背面 | 书脊 | 正面 的横版拼图，如 DMM 的 pl.jpg，约 800×538）判定。阈值按真实图定：
# 封套比例 1.48–1.50；书脊竖边在 0.47–0.53 宽处，「整列都是强竖边」的行占比多在 0.55–1.0，两侧中位数 0.11–0.32。
# 峰值门槛 0.5（2026-10-29 实测）：DMM 官方封套 88 张判出 84（0.6 时 80）；DMM 样张裁成 1.5 比例后
# 186 张误判 7（0.6 时 5）。误判只是把普通照片的取景挪到右侧，漏判会切在书脊上，所以取低门槛。
# 16:9 截图（无码 / 欧美）与 FC2 方图不落在比例带里。
_JACKET_RATIO_MIN = 1.40
_JACKET_RATIO_MAX = 1.56
_JACKET_SPINE_WINDOW = (0.44, 0.56)
_JACKET_EDGE_DELTA = 18
_JACKET_MIN_PEAK = 0.5
_JACKET_MIN_CONTRAST = 0.3

# 截图拼版（contact sheet）：顶部信息栏 + 等宽 k 列、等高若干行的缩略图，如 1916×1182 的 4×4、1916×3486 的 4×4。
# 列线落在 j/k 宽处（误差 0.03 内），行线等间距（误差 15% 内，至少 3 条）。2026-10-29 实测：首图里 69 张拼版判出 68，
# DMM 官方封套 88 张、DMM 样张 255 张都没有误判。帖子大多只有这一张图，没有别的候选可换，所以裁出中间一格当封面。
_SHEET_LINE_MIN = 0.5
_SHEET_COL_TOLERANCE = 0.03
_SHEET_ROW_TOLERANCE = 0.15
_SHEET_MIN_ROW_GAP = 0.08
_SHEET_CELL_INSET = 0.04


def _column_edge_profile(img: Image.Image) -> list[float]:
    """每列「强竖边」的行占比（缩到 400 宽算）：整列都是强竖边的位置接近 1，书脊就是这样的列。"""
    iw, ih = img.size
    gray = img.convert("L").resize((400, max(2, round(ih * 400 / iw))), Image.BILINEAR)
    gw, gh = gray.size
    diff = ImageChops.difference(gray.crop((1, 0, gw, gh)), gray.crop((0, 0, gw - 1, gh)))
    strong = diff.point([255 if v > _JACKET_EDGE_DELTA else 0 for v in range(256)])
    # 压成一行：每列的值 = 该列强竖边行的占比 × 255
    return [v / 255 for v in strong.resize((gw - 1, 1), Image.BOX).tobytes()]


def _looks_like_dvd_jacket(img: Image.Image) -> bool:
    """横版拼图的书脊判定：比例落在封套带里，且正中附近有一列几乎整列都是强竖边，明显高于两侧。"""
    iw, ih = img.size
    if iw < 200 or ih <= 0 or not _JACKET_RATIO_MIN <= iw / ih <= _JACKET_RATIO_MAX:
        return False
    profile = _column_edge_profile(img)
    lo, hi = (int(len(profile) * f) for f in _JACKET_SPINE_WINDOW)
    peak = max(profile[lo:hi])
    sides = sorted(profile[: int(len(profile) * 0.3)] + profile[int(len(profile) * 0.7) :])
    return peak >= _JACKET_MIN_PEAK and peak - sides[len(sides) // 2] >= _JACKET_MIN_CONTRAST


def _profile_peaks(profile: list[float]) -> list[float]:
    """profile 里连续高于 _SHEET_LINE_MIN 的每一段取最高点，返回其位置（0–1）；贴边和挨得太近的不要。"""
    n, out, i = len(profile), [], 0
    while i < n:
        if profile[i] < _SHEET_LINE_MIN:
            i += 1
            continue
        j = i
        while j + 1 < n and profile[j + 1] >= _SHEET_LINE_MIN:
            j += 1
        segment = profile[i : j + 1]
        pos = (i + segment.index(max(segment))) / n
        if 0.04 < pos < 0.96 and not (out and pos - out[-1] < 0.02):
            out.append(pos)
        i = j + 1
    return out


def _equal_column_lines(peaks: list[float]) -> list[float]:
    """找出把宽度 k 等分（k=3..6）的整组列线，按位置返回；凑不齐返回空。"""
    for k in range(3, 7):
        lines = [min(peaks, key=lambda p, t=j / k: abs(p - t)) for j in range(1, k)] if peaks else []
        if lines and all(abs(p - j / k) <= _SHEET_COL_TOLERANCE for j, p in enumerate(lines, start=1)):
            return lines
    return []


def _regular_row_lines(peaks: list[float]) -> list[float]:
    """最长的一组等间距行线（中间允许夹杂峰），不足 3 条返回空。"""
    best: list[float] = []
    for i, start in enumerate(peaks):
        for second in peaks[i + 1 :]:
            gap = second - start
            if gap < _SHEET_MIN_ROW_GAP:
                continue
            run = [start, second]
            while follow := [p for p in peaks if abs(p - run[-1] - gap) <= gap * _SHEET_ROW_TOLERANCE]:
                run.append(follow[0])
            if len(run) > len(best):
                best = run
    return best if len(best) >= 3 else []


def _contact_sheet_cell(img: Image.Image) -> tuple[int, int, int, int] | None:
    """截图拼版返回中间一格（略往里收，避开格线）的裁切框，不是拼版返回 None。"""
    cols = _equal_column_lines(_profile_peaks(_column_edge_profile(img)))
    if not cols:
        return None
    rows = _regular_row_lines(_profile_peaks(_column_edge_profile(img.transpose(Image.Transpose.TRANSPOSE))))
    if not rows:
        return None
    iw, ih = img.size
    c, r = len(cols) // 2, len(rows) // 2
    left, right = cols[c - 1], cols[c]
    top, bottom = rows[r - 1], rows[r]
    dx, dy = (right - left) * _SHEET_CELL_INSET, (bottom - top) * _SHEET_CELL_INSET
    return int((left + dx) * iw), int((top + dy) * ih), int((right - dx) * iw), int((bottom - dy) * ih)


def _resize_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    """裁满目标尺寸（cover）。默认居中裁切；DVD 封套取右侧正面（日版封套惯例：正面在右）；截图拼版先裁出中间一格。"""
    img = img.convert("RGB")
    cell = _contact_sheet_cell(img)
    if cell is not None:
        img = img.crop(cell)
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return img

    target_ratio = w / h
    src_ratio = iw / ih

    if src_ratio > target_ratio:
        # too wide -> crop width
        new_w = int(ih * target_ratio)
        left = iw - new_w if _looks_like_dvd_jacket(img) else (iw - new_w) // 2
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


# 裁切规则版本：改了 _resize_cover 的取景就加 1。旧版本的缓存文件不再命中（按需重新下载裁切），
# 由 ensure_cache_limits 的 LRU 按时间淘汰。v2：DVD 封套取右侧正面。v3：截图拼版裁中间一格；封套峰值门槛降到 0.5。
_CROP_RULE_VERSION = "c3"


def _make_cache_relpath(item_id: int | str, w: int, h: int, fmt: str, variant: str = "") -> str:
    # shard by id to avoid huge single directory
    sid = str(item_id or "").replace("-", "")
    shard1 = sid[:2] or "xx"
    shard2 = sid[2:4] or "yy"
    # variant 命名空间：竖封（外部元数据）与本地横图缓存隔离，避免补全竖封后命中旧横图缓存。
    name = f"{item_id}.{variant}" if variant else str(item_id)
    return f"covers/{_CROP_RULE_VERSION}/{w}x{h}/{shard1}/{shard2}/{name}.{_safe_ext(fmt)}"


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
