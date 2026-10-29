"""封面代理裁切：DVD 封套（背面 | 书脊 | 正面 横版拼图）应取右侧正面，其它横图保持居中裁切。

背景：有码 / 中文字幕板块的首图大多是 DMM 的 ``pl.jpg`` 封套（约 800×538，书脊在 0.47–0.53 宽处），
居中裁 2:3 正好切在书脊上，左半是背面、右半是正面。无码截图（16:9）、FC2（方图）等没有书脊，居中裁切本来就对。
"""

from __future__ import annotations

import asyncio
import base64
import random
from pathlib import Path

from PIL import Image, ImageStat

from crawler import cover_cache
from crawler.cover_cache import _resize_cover, get_or_build_cover
from crawler.db.sqlite import create_sqlite_pool, run_ddl

DDL = Path("crawler/db/ddl_sqlite.sql")
_TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")

BACK = (40, 70, 200)  # 背面：蓝
SPINE = (235, 235, 235)  # 书脊：白
FRONT = (200, 50, 50)  # 正面：红


def _textured(w: int, h: int, base: tuple[int, int, int], seed: int) -> Image.Image:
    """块状纹理（模拟封面图案）：砌砖式错位，块边不会上下对齐成整列强竖边（真实照片也没有）。"""
    rng = random.Random(seed)
    img = Image.new("RGB", (w, h), base)
    block = 24
    for row, y in enumerate(range(0, h, block)):
        offset = (block // 2) if row % 2 else 0
        for x in range(-offset, w, block):
            jitter = rng.randint(-40, 40)
            color = tuple(max(0, min(255, c + jitter)) for c in base)
            img.paste(color, (max(0, x), y, x + block, y + block))
    return img


def _jacket(w: int = 800, h: int = 538, spine_from: float = 0.472, spine_to: float = 0.528) -> Image.Image:
    img = Image.new("RGB", (w, h))
    left, right = int(w * spine_from), int(w * spine_to)
    img.paste(_textured(left, h, BACK, 1), (0, 0))
    img.paste(SPINE, (left, 0, right, h))
    img.paste(_textured(w - right, h, FRONT, 2), (right, 0))
    return img


def _share(img: Image.Image, target: tuple[int, int, int], tol: int = 60) -> float:
    """图里接近某颜色的像素占比。"""
    raw = img.convert("RGB").tobytes()
    px = [raw[i : i + 3] for i in range(0, len(raw), 3)]
    near = sum(1 for p in px if all(abs(a - b) <= tol for a, b in zip(p, target, strict=True)))
    return near / len(px)


def test_dvd_jacket_is_cropped_to_front_panel() -> None:
    out = _resize_cover(_jacket(), 360, 540)
    assert out.size == (360, 540)
    assert _share(out, FRONT) > 0.9
    assert _share(out, BACK) < 0.02
    assert _share(out, SPINE, tol=20) < 0.02


def test_jacket_detection_survives_small_jacket_scans() -> None:
    # 镜像图床常见的 600 宽封套也要识别
    out = _resize_cover(_jacket(600, 404), 360, 540)
    assert _share(out, FRONT) > 0.9
    assert _share(out, BACK) < 0.02


def test_widescreen_screenshot_keeps_center_crop() -> None:
    # 16:9 截图（无码 / 欧美）即使正中有硬边也不是封套：仍居中裁切，左右各占一半
    img = Image.new("RGB", (800, 450))
    img.paste(_textured(400, 450, BACK, 3), (0, 0))
    img.paste(_textured(400, 450, FRONT, 4), (400, 0))
    out = _resize_cover(img, 360, 540)
    assert 0.35 < _share(out, BACK) < 0.65
    assert 0.35 < _share(out, FRONT) < 0.65


def test_jacket_ratio_without_spine_keeps_center_crop() -> None:
    # 比例像封套但没有书脊（普通横版照片）：与原居中裁切逐像素一致
    img = _textured(800, 538, FRONT, 5)
    w, h = img.size
    new_w = int(h * 360 / 540)
    left = (w - new_w) // 2
    expected = img.crop((left, 0, left + new_w, h)).resize((360, 540), Image.LANCZOS)
    assert _resize_cover(img, 360, 540).tobytes() == expected.tobytes()


def test_off_center_seam_is_not_treated_as_spine() -> None:
    # 硬边偏在 0.40 宽处（拼图 / 门框之类），不在书脊位置：仍居中裁切，左侧会带进一点蓝
    img = Image.new("RGB", (800, 538))
    img.paste(_textured(320, 538, BACK, 6), (0, 0))
    img.paste(_textured(480, 538, FRONT, 7), (320, 0))
    out = _resize_cover(img, 360, 540)
    assert _share(out, BACK) > 0.03


def test_portrait_source_still_crops_height() -> None:
    img = _textured(400, 900, FRONT, 8)
    out = _resize_cover(img, 360, 540)
    assert out.size == (360, 540)


def test_jacket_with_spine_on_only_part_of_the_height_is_still_detected() -> None:
    # 论坛转存的封套常被压缩或带水印，书脊只在 55% 的行里是强竖边（实测漏判的峰值在 0.53–0.58）
    img = _jacket()
    lower = int(img.size[1] * 0.55)
    img.paste(_textured(img.size[0], img.size[1] - lower, FRONT, 9), (0, lower))

    out = _resize_cover(img, 360, 540)

    assert _share(out, BACK) < 0.02


def _contact_sheet(w: int, h: int, *, cols: int = 4, rows: int = 4, header: float = 0.075, gutter: int = 6) -> Image.Image:
    """截图拼版：顶部一条信息栏，下面 cols×rows 张缩略图，格子之间是深色缝。每格一个灰度，便于判断裁出来的是不是单格。"""
    rng = random.Random(w * h)
    img = Image.new("RGB", (w, h), (20, 20, 20))
    top = int(h * header)
    cell_w, cell_h = (w - gutter) // cols, (h - top - gutter) // rows
    for r in range(rows):
        for c in range(cols):
            v = rng.randrange(70, 240)
            img.paste((v, v, v), (gutter + c * cell_w, top + gutter + r * cell_h, (c + 1) * cell_w, top + (r + 1) * cell_h))
    return img


def _single_cell(img: Image.Image) -> bool:
    stat = ImageStat.Stat(img.convert("L"))
    return stat.stddev[0] < 6 and stat.mean[0] > 60


def test_landscape_contact_sheet_is_cropped_to_one_thumbnail() -> None:
    # 有码帖子约三分之一的首图是 1916×1182 的 4×4 拼版；居中裁 2:3 会横跨好几格
    out = _resize_cover(_contact_sheet(1916, 1182), 360, 540)
    assert out.size == (360, 540)
    assert _single_cell(out)


def test_portrait_contact_sheet_is_cropped_to_one_thumbnail() -> None:
    out = _resize_cover(_contact_sheet(1916, 3486, header=0.02), 360, 540)
    assert _single_cell(out)


async def _insert_article(pool, *, tid: int, preview_images: str) -> None:
    await pool.execute(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url,
          section, category, number, created_at, updated_at
        )
        VALUES ($1, 'sehuatang', 'Jacket Article', '2026-01-01', 'magnet:x', $2, '', 'https://sht.example/t/1', 'S', 'C', '', now(), now())
        """,
        tid,
        preview_images,
    )


def test_cover_cache_from_old_crop_rule_is_not_served(monkeypatch, tmp_path: Path) -> None:
    # 裁切规则变了：旧规则产出的缓存不能再直接返回，否则已缓存的封套永远停在居中裁切
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await _insert_article(pool, tid=9201, preview_images='["https://img.example/pl.jpg"]')
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))

        old = tmp_path / "cover_cache" / "covers" / "360x540" / "1" / "yy" / f"1.{cover_cache._safe_ext(cover_cache.img_format())}"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_bytes(b"old-center-crop")

        calls: list[str] = []

        async def fake_download(url: str, referer=None):  # type: ignore[no-untyped-def]
            calls.append(url)
            return _TINY_PNG

        monkeypatch.setattr(cover_cache, "download_image", fake_download)

        first = await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))
        assert calls == ["https://img.example/pl.jpg"], "旧规则缓存应被绕过并重新下载裁切"
        assert first.path != old

        second = await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))
        assert calls == ["https://img.example/pl.jpg"], "新规则缓存应被命中，不再重复下载"
        assert second.path == first.path
        await pool.close()

    asyncio.run(scenario())
