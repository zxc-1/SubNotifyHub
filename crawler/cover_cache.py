from __future__ import annotations

import asyncio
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
from crawler.forum_image_mirrors import MIRROR_STATE_FILE, mirror_candidates, remember_good_host
from crawler.public_host_guard import guarded_async_client

try:
    from PIL import Image, ImageChops, ImageStat  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    Image = None  # type: ignore
    ImageChops = None  # type: ignore
    ImageStat = None  # type: ignore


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


# DVD 封套（背面 | 书脊 | 正面 的横版拼图，如 DMM 的 pl.jpg，约 800×538）判定。阈值按真实图定：
# 封套比例 1.48–1.50；书脊竖边在 0.47–0.53 宽处，「整列都是强竖边」的行占比多在 0.55–1.0，两侧中位数 0.11–0.32。
# 峰值门槛 0.5（2026-10-29 实测）：DMM 官方封套 88 张判出 84（0.6 时 80）；DMM 样张裁成 1.5 比例后
# 186 张误判 7（0.6 时 5）。误判只是把普通照片的取景挪到右侧，漏判会切在书脊上，所以取低门槛。
# FC2 方图不落在比例带里；16:9 的见下面的摊平封套。
_JACKET_RATIO_MIN = 1.40
_JACKET_RATIO_MAX = 1.56
_JACKET_SPINE_WINDOW = (0.44, 0.56)
_JACKET_EDGE_DELTA = 18
_JACKET_MIN_PEAK = 0.5
_JACKET_MIN_CONTRAST = 0.3

# 摊平成 16:9 的封套（mgstage 的 pb_e_ 及论坛转存，多为 840×472）：书脊在 0.43–0.62 宽处，正面在它右边。
# 2026-10-30 实测（mgstage 横图用同作品的官方正面图定位真值）：可信的 58 张里判出 29，取书脊右侧那段的正中后
# 27 张裁出的窗口九成以上落在正面里（居中裁切 0 张），2 张正面其实在左边、变差；
# DMM 样张原图（真实 16:9 画面）78 张零误判；论坛 16:9 首图 43 张判出 12。
_SPREAD_RATIO_MIN = 1.70
_SPREAD_RATIO_MAX = 1.82
_SPREAD_SPINE_WINDOW = (0.42, 0.62)
_SPREAD_MIN_PEAK = 0.7

# 截图拼版（contact sheet）：顶部信息栏 + 等宽 k 列、等高若干行的缩略图，如 1916×1182 的 4×4、1916×3486 的 4×4。
# 列线落在 j/k 宽处（误差 0.03 内），行线等间距（误差 15% 内，至少 3 条；图片上下边也算，没有信息栏的 2 行拼版
# 中间只有一条线）。2026-10-29 实测：首图里 69 张拼版判出 68，DMM 官方封套 88 张、DMM 样张 255 张都没有误判。
# 帖子大多只有这一张图，没有别的候选可换，所以裁出中间一格当封面。
# 格子里的缩略图常自带纯黑边（实测一格 447×248，左边 149 列全黑），先去掉再裁，否则 2:3 窗口边上会留一条黑边。
_SHEET_LINE_MIN = 0.5
_SHEET_COL_TOLERANCE = 0.03
_SHEET_ROW_TOLERANCE = 0.15
_SHEET_MIN_ROW_GAP = 0.08
_SHEET_CELL_INSET = 0.04
_SHEET_DARK_BORDER = 40
# 扫描黑边：取景窗边缘近乎纯黑（平均亮度 <40 且标准差 <8）的整行 / 整列，每边至多去掉 6%；更宽的纯黑多半是画面本身
_SCAN_BORDER_MAX = 0.06
_SCAN_BORDER_FLAT = 8


def _column_edge_profile(img: Image.Image) -> list[float]:
    """每列「强竖边」的行占比（缩到 400 宽算）：整列都是强竖边的位置接近 1，书脊就是这样的列。"""
    iw, ih = img.size
    gray = img.convert("L").resize((400, max(2, round(ih * 400 / iw))), Image.BILINEAR)
    gw, gh = gray.size
    diff = ImageChops.difference(gray.crop((1, 0, gw, gh)), gray.crop((0, 0, gw - 1, gh)))
    strong = diff.point([255 if v > _JACKET_EDGE_DELTA else 0 for v in range(256)])
    # 压成一行：每列的值 = 该列强竖边行的占比 × 255
    return [v / 255 for v in strong.resize((gw - 1, 1), Image.BOX).tobytes()]


def _spine_peak(profile: list[float], window: tuple[float, float]) -> tuple[float, float, float]:
    """window 宽度区间里最强的整列竖边：返回 (峰值, 位置 0–1, 两侧 30% 的中位数)。"""
    n = len(profile)
    lo, hi = int(n * window[0]), int(n * window[1])
    segment = profile[lo:hi]
    peak = max(segment)
    sides = sorted(profile[: int(n * 0.3)] + profile[int(n * 0.7) :])
    return peak, (lo + segment.index(peak)) / n, sides[len(sides) // 2]


def _looks_like_dvd_jacket(img: Image.Image, profile: list[float] | None = None) -> bool:
    """横版拼图的书脊判定：比例落在封套带里，且正中附近有一列几乎整列都是强竖边，明显高于两侧。
    profile 是 img 已算好的 _column_edge_profile；不传时比例对上了才现算。"""
    iw, ih = img.size
    if iw < 200 or ih <= 0 or not _JACKET_RATIO_MIN <= iw / ih <= _JACKET_RATIO_MAX:
        return False
    peak, _pos, side = _spine_peak(_column_edge_profile(img) if profile is None else profile, _JACKET_SPINE_WINDOW)
    return peak >= _JACKET_MIN_PEAK and peak - side >= _JACKET_MIN_CONTRAST


def _spread_spine(img: Image.Image, profile: list[float] | None = None) -> float | None:
    """摊平成 16:9 的封套返回书脊位置（0–1 宽），不是返回 None。profile 同 _looks_like_dvd_jacket。"""
    iw, ih = img.size
    if iw < 200 or ih <= 0 or not _SPREAD_RATIO_MIN <= iw / ih <= _SPREAD_RATIO_MAX:
        return None
    peak, pos, side = _spine_peak(_column_edge_profile(img) if profile is None else profile, _SPREAD_SPINE_WINDOW)
    return pos if peak >= _SPREAD_MIN_PEAK and peak - side >= _JACKET_MIN_CONTRAST else None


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


def _contact_sheet_cell(img: Image.Image, profile: list[float]) -> tuple[int, int, int, int] | None:
    """截图拼版返回中间一格（略往里收，避开格线）的裁切框，不是拼版返回 None。profile 是 img 的 _column_edge_profile。"""
    cols = _equal_column_lines(_profile_peaks(profile))
    if not cols:
        return None
    rows = _regular_row_lines([0.0, *_profile_peaks(_column_edge_profile(img.transpose(Image.Transpose.TRANSPOSE))), 1.0])
    if not rows:
        return None
    iw, ih = img.size
    c, r = len(cols) // 2, len(rows) // 2
    left, right = cols[c - 1], cols[c]
    top, bottom = rows[r - 1], rows[r]
    dx, dy = (right - left) * _SHEET_CELL_INSET, (bottom - top) * _SHEET_CELL_INSET
    return int((left + dx) * iw), int((top + dy) * ih), int((right - dx) * iw), int((bottom - dy) * ih)


def _trim_dark_border(img: Image.Image) -> Image.Image:
    """去掉四边整列 / 整行平均亮度低于 _SHEET_DARK_BORDER 的纯黑边；剩下不到四分之一宽或高时不动。"""
    gray = img.convert("L")
    w, h = gray.size
    cols = [i for i, v in enumerate(gray.resize((w, 1), Image.BOX).tobytes()) if v >= _SHEET_DARK_BORDER]
    rows = [i for i, v in enumerate(gray.resize((1, h), Image.BOX).tobytes()) if v >= _SHEET_DARK_BORDER]
    if not cols or not rows:
        return img
    box = (cols[0], rows[0], cols[-1] + 1, rows[-1] + 1)
    if box[2] - box[0] < w / 4 or box[3] - box[1] < h / 4:
        return img
    return img.crop(box)


def _uniform_dark_run(gray: Image.Image, side: str) -> int:
    """从 side 这条边往里连续几行 / 列近乎纯黑；超过 _SCAN_BORDER_MAX 时当作画面本身，返回 0。"""
    w, h = gray.size
    limit = int((w if side in ("left", "right") else h) * _SCAN_BORDER_MAX)
    for i in range(limit + 1):
        box = {"left": (i, 0, i + 1, h), "right": (w - 1 - i, 0, w - i, h), "top": (0, i, w, i + 1), "bottom": (0, h - 1 - i, w, h - i)}[side]
        stat = ImageStat.Stat(gray.crop(box))
        if not (stat.mean[0] < _SHEET_DARK_BORDER and stat.stddev[0] < _SCAN_BORDER_FLAT):
            return i
    return 0


def _trim_scan_border(img: Image.Image) -> Image.Image:
    """去掉取景窗四边的扫描黑边；没有黑边时返回原对象。"""
    gray = img.convert("L")
    w, h = gray.size
    left, right, top, bottom = (_uniform_dark_run(gray, side) for side in ("left", "right", "top", "bottom"))
    if not (left or right or top or bottom):
        return img
    return img.crop((left, top, w - right, h - bottom))


def _center_crop_to_ratio(img: Image.Image, ratio: float) -> Image.Image:
    iw, ih = img.size
    if iw / ih > ratio:
        new_w = int(ih * ratio)
        left = (iw - new_w) // 2
        return img.crop((left, 0, left + new_w, ih))
    new_h = int(iw / ratio)
    top = (ih - new_h) // 2
    return img.crop((0, top, iw, top + new_h))


def _crop_left(img: Image.Image, new_w: int, profile: list[float] | None) -> int:
    """横图裁成 new_w 宽时的左边界：DVD 封套贴右取正面；16:9 摊平封套取书脊右侧那段的正中；其余居中。"""
    iw = img.size[0]
    if _looks_like_dvd_jacket(img, profile):
        return iw - new_w
    spine = _spread_spine(img, profile)
    if spine is not None:
        return min(iw - new_w, round((spine + 1) / 2 * iw - new_w / 2))
    return (iw - new_w) // 2


def _resize_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    """裁满目标尺寸（cover）。默认居中裁切；DVD 封套取右侧正面（日版封套惯例：正面在右）；
    截图拼版先裁出中间一格并去掉格子里的黑边；取景窗边缘的扫描黑边最后去掉。"""
    img = img.convert("RGB")
    # 拼版、封套、摊平三种判定共用这一份；裁出格子后换了图，留给 _crop_left 按比例需要时再算
    profile: list[float] | None = _column_edge_profile(img)
    cell = _contact_sheet_cell(img, profile)
    if cell is not None:
        img = _trim_dark_border(img.crop(cell))
        profile = None
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return img

    target_ratio = w / h
    src_ratio = iw / ih

    if src_ratio > target_ratio:
        # too wide -> crop width
        new_w = int(ih * target_ratio)
        left = _crop_left(img, new_w, profile)
        img = img.crop((left, 0, left + new_w, ih))
    else:
        # too tall -> crop height
        new_h = int(iw / target_ratio)
        top = (ih - new_h) // 2
        img = img.crop((0, top, iw, top + new_h))

    trimmed = _trim_scan_border(img)
    if trimmed is not img:
        # 正面已经取好，去掉黑边后在剩下的画面里居中取最大的 w:h
        img = _center_crop_to_ratio(trimmed, target_ratio)
    return img.resize((w, h), Image.LANCZOS)


def _safe_ext(fmt: str) -> str:
    if fmt == "jpg":
        return "jpeg"
    return fmt


# 裁切规则版本：改了 _resize_cover 的取景或封面候选就加 1。旧版本的缓存文件不再命中（按需重新下载裁切），
# 由 ensure_cache_limits 的 LRU 按时间淘汰。v2：DVD 封套取右侧正面。v3：截图拼版裁中间一格；封套峰值门槛降到 0.5。
# v4：mgstage 改用官方正面图；16:9 摊平封套取书脊右侧；没有信息栏的 2 行拼版；拼版格子去黑边。
# v5：取景窗边缘的扫描黑边去掉（每边至多 6%）。c2–c4 都没上线过。
_CROP_RULE_VERSION = "c5"

# 规则升级后，covers/ 下其它目录（旧版不带版本号的 {w}x{h}/、c2、c3…）再也不会被读到，
# 原来只能等 LRU 超限才淘汰。进程里第一次取封面时在线程里清一次；都是派生缓存，删了按需重建。
_stale_layout_purge: "asyncio.Task[list[str]] | None" = None


def _purge_stale_cover_layouts() -> list[str]:
    root = cache_dir() / "covers"
    removed: list[str] = []
    try:
        children = list(root.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return removed
    except OSError as e:
        # 这个函数跑在没人 await 的任务里，异常不记日志就只剩退出时的 "Task exception was never retrieved"
        return suppress(site="crawler/cover_cache:purge_stale_layout_list", exc=e, fallback=removed)
    for child in children:
        if not child.is_dir() or child.name == _CROP_RULE_VERSION:
            continue
        try:
            shutil.rmtree(child)
            removed.append(child.name)
        except OSError as e:
            suppress(site="crawler/cover_cache:purge_stale_layout", exc=e, fallback=None)
    return removed


def _schedule_stale_layout_purge() -> None:
    global _stale_layout_purge
    if _stale_layout_purge is None:
        _stale_layout_purge = asyncio.get_running_loop().create_task(asyncio.to_thread(_purge_stale_cover_layouts))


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
        async with guarded_async_client(timeout=timeout, follow_redirects=True) as client:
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
        # 失败记录和镜像偏好是状态文件，不参与淘汰
        if p.name in ("failures.json", MIRROR_STATE_FILE):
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


# 淘汰要扫整个缓存目录（封面 + previews/），2 万个文件时一次约 0.5 秒，还是同步跑在事件循环上；
# 墙页每张卡片都要一次封面，所以封面和预览图共用这一个节流，至多每分钟扫一次
_EVICT_INTERVAL_SEC = 60.0
_last_evict: float | None = None


def _monotonic() -> float:
    return time.monotonic()


def evict_if_due() -> None:
    global _last_evict
    now = _monotonic()
    if _last_evict is not None and now - _last_evict < _EVICT_INTERVAL_SEC:
        return
    _last_evict = now
    ensure_cache_limits()


@dataclass
class CoverResult:
    path: Path
    relpath: str
    mime: str


_PLACEHOLDER_NAME = "poster_placeholder.svg"


def placeholder_path(static_dir: Path) -> Path:
    # Reuse existing placeholder in static assets
    cand = static_dir / "img" / _PLACEHOLDER_NAME
    return cand


def cover_cache_control(path: Path) -> str:
    """封面按内容不变缓存一天；占位图不缓存，否则下载恢复后浏览器还显示占位图。接口要登录，不进共享缓存。"""
    return "no-store" if path.name == _PLACEHOLDER_NAME else "private, max-age=86400, immutable"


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


def _with_official_front(url: str) -> list[str]:
    """mgstage 的 pb_e_ 是摊平的封套，同目录的 pf_e_ 是官方正面：排在它前面，取不到再用 pb_e_。
    2026-10-30 抽样 30 篇全都有 pf_e_（约 422×600），与 mgstage 官方小图 pf_o1_ 是同一张。"""
    parts = urlparse(url)
    head, _sep, name = parts.path.rpartition("/")
    if parts.hostname != "image.mgstage.com" or not name.startswith("pb_e_"):
        return [url]
    return [parts._replace(path=f"{head}/pf_e_{name[len('pb_e_') :]}").geturl(), url]


def _resolve_cover_candidates(*, cover_url: str, preview_images: str) -> list[str]:
    explicit = str(cover_url or "").strip()
    preview_urls = _parse_cover_urls(preview_images)
    urls = [explicit, *[url for url in preview_urls if url != explicit]] if explicit else preview_urls
    return [candidate for url in urls for candidate in _with_official_front(url)]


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
    无竖封时退化为纯本地候选。论坛图床的本地候选就地展开成同路径的镜像（见 forum_image_mirrors），
    主域名连不上时由下载循环依次改试镜像。"""
    local_referer = referer or None
    pairs: list[tuple[str, str | None]] = []
    external = str(external_cover_url or "").strip()
    if external:
        pairs.append((external, (external_referer or "").strip() or None))
    for url in _resolve_cover_candidates(cover_url=cover_url, preview_images=preview_images):
        pairs.extend((candidate, local_referer) for candidate in mirror_candidates(url))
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
    evict_if_due()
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
            remember_good_host(candidate)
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
    evict_if_due()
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
    _schedule_stale_layout_purge()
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
        evict_if_due()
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
