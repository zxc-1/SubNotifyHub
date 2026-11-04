"""封面代理裁切：横版拼图要裁到正面或单格上，普通照片保持居中裁切。

背景：有码 / 中文字幕板块的首图大多是 DMM 的 ``pl.jpg`` 封套（约 800×538，书脊在 0.47–0.53 宽处），
居中裁 2:3 正好切在书脊上，左半是背面、右半是正面。mgstage 和论坛转存的封套还有摊平成 16:9 的（840×472），
以及缩略图拼版。真实画面（无码截图、FC2 方图）里没有整列的强竖边，居中裁切本来就对。
"""

from __future__ import annotations

import asyncio
import base64
import json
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


def test_widescreen_jacket_spread_is_cropped_right_of_the_spine() -> None:
    # 摊平成 16:9 的封套（mgstage pb_e_ 及论坛转存，840×472）：书脊在 0.43–0.62 宽处，正面在它右边。
    # 居中裁 2:3 会左右各带一块背面和正面；DMM 样张原图（真实 16:9 画面）78 张里没有一张有这样的整列强竖边。
    # 正面右边还留着约 5% 的白边（实测正面多止于 0.93–0.95 宽），贴右裁会带进白边，所以取书脊右侧那段的正中
    img = _jacket(840, 472, spine_from=0.47, spine_to=0.53)
    img.paste(SPINE, (int(840 * 0.95), 0, 840, 472))
    out = _resize_cover(img, 360, 540)
    assert _share(out, FRONT) > 0.9
    assert _share(out, BACK) < 0.02
    assert _share(out, SPINE, tol=20) < 0.02


def test_widescreen_photo_with_partial_edge_keeps_center_crop() -> None:
    # 16:9 画面里只有半截硬边（门框、桌沿）不算书脊：与原居中裁切逐像素一致
    img = _textured(800, 450, FRONT, 3)
    img.paste(_textured(400, 200, BACK, 4), (0, 250))
    w, h = img.size
    new_w = int(h * 360 / 540)
    left = (w - new_w) // 2
    expected = img.crop((left, 0, left + new_w, h)).resize((360, 540), Image.LANCZOS)
    assert _resize_cover(img, 360, 540).tobytes() == expected.tobytes()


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


def _contact_sheet(w: int, h: int, *, cols: int = 4, rows: int = 4, header: float = 0.075, gutter: int = 6, dark_left: float = 0.0) -> Image.Image:
    """截图拼版：顶部一条信息栏，下面 cols×rows 张缩略图，格子之间是深色缝。每格一个灰度，便于判断裁出来的是不是单格。
    dark_left：每格左侧这一比例涂成纯黑（缩略图自带的黑边）。"""
    rng = random.Random(w * h)
    img = Image.new("RGB", (w, h), (20, 20, 20))
    top = int(h * header)
    cell_w, cell_h = (w - gutter) // cols, (h - top - gutter) // rows
    for r in range(rows):
        for c in range(cols):
            v = rng.randrange(70, 240)
            x0, y0, x1, y1 = gutter + c * cell_w, top + gutter + r * cell_h, (c + 1) * cell_w, top + (r + 1) * cell_h
            img.paste((v, v, v), (x0, y0, x1, y1))
            if dark_left:
                img.paste((8, 8, 8), (x0, y0, x0 + int((x1 - x0) * dark_left), y1))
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


def test_two_row_contact_sheet_without_header_is_cropped_to_one_thumbnail() -> None:
    # 论坛转存的 764×540 竖屏拼版：5 列 × 2 行、没有信息栏，中间只有一条行线，图片上下边要算作行线
    out = _resize_cover(_contact_sheet(764, 540, cols=5, rows=2, header=0), 360, 540)
    assert _single_cell(out)


def test_black_bar_inside_thumbnail_is_trimmed_before_cropping() -> None:
    # 实测一张 1916×1182 拼版：裁出的格子左边三分之一是纯黑（缩略图自带的黑边），居中裁 2:3 会在左缘留一条黑边
    out = _resize_cover(_contact_sheet(1916, 1182, dark_left=1 / 3), 360, 540)
    assert _single_cell(out)


def _dark_edges(img: Image.Image) -> list[str]:
    """四边最外 1.5% 的带里平均亮度低于 40 的边：没去掉的黑边。"""
    gray = img.convert("L")
    w, h = gray.size
    bw, bh = max(1, int(w * 0.015)), max(1, int(h * 0.015))
    bands = {"left": (0, 0, bw, h), "right": (w - bw, 0, w, h), "top": (0, 0, w, bh), "bottom": (0, h - bh, w, h)}
    return [side for side, box in bands.items() if ImageStat.Stat(gray.crop(box)).mean[0] < 40]


def test_scan_border_on_the_front_panel_is_trimmed() -> None:
    # 2026-11-01 逐张量验收环境的 112 张封面：4155xx 一批 800×538 封套右、上、下带 7–10 px 的纯黑扫描边，
    # 取右侧正面后黑边留在封面边缘
    img = _jacket()
    w, h = img.size
    img.paste((6, 6, 6), (w - 10, 0, w, h))
    img.paste((6, 6, 6), (0, 0, w, 8))
    img.paste((6, 6, 6), (0, h - 7, w, h))

    out = _resize_cover(img, 360, 540)

    assert out.size == (360, 540)
    assert _dark_edges(out) == []
    assert _share(out, FRONT) > 0.9
    assert _share(out, SPINE, tol=20) < 0.02


def test_scan_border_on_a_portrait_front_is_trimmed() -> None:
    # 竖版正面图（mgstage pf_e_ 约 422×600、外部竖封）也会带黑边：去掉纯黑的行，再在剩下的画面里居中取最大的 2:3
    img = _textured(422, 600, FRONT, 11)
    img.paste((6, 6, 6), (0, 0, 422, 9))
    img.paste((6, 6, 6), (0, 595, 422, 600))

    out = _resize_cover(img, 360, 540)

    assert out.tobytes() == img.crop((16, 9, 406, 595)).resize((360, 540), Image.LANCZOS).tobytes()


def test_dark_but_textured_edge_is_not_trimmed() -> None:
    # 暗部有纹理（夜景、深色衣服）不是黑边：取景与不去黑边时逐像素一致。条宽 15 px，在 6% 上限以内
    img = _jacket()
    w, h = img.size
    img.paste(_textured(15, h, (22, 22, 22), 10), (w - 15, 0))
    new_w = int(h * 360 / 540)

    assert _resize_cover(img, 360, 540).tobytes() == img.crop((w - new_w, 0, w, h)).resize((360, 540), Image.LANCZOS).tobytes()


def test_wide_solid_black_area_is_part_of_the_picture() -> None:
    # 纯黑超过取景窗 6% 宽多半是画面本身（黑底封面），不当黑边去掉
    img = _jacket()
    w, h = img.size
    img.paste((6, 6, 6), (w - 60, 0, w, h))
    new_w = int(h * 360 / 540)

    assert _resize_cover(img, 360, 540).tobytes() == img.crop((w - new_w, 0, w, h)).resize((360, 540), Image.LANCZOS).tobytes()


def _spread() -> Image.Image:
    img = _jacket(840, 472, spine_from=0.47, spine_to=0.53)
    img.paste(SPINE, (int(840 * 0.95), 0, 840, 472))
    return img


def test_each_picture_is_profiled_once_per_crop(monkeypatch) -> None:
    # 拼版判定、封套判定、摊平判定都看同一份「每列强竖边占比」；同一张图原来要算 2–3 遍（每遍整图转灰度再缩放），
    # 封面是现场裁的，首次打开海报墙一页几十张都要走一遍。同一张图只算一次，裁出格子后换了图才再算
    sizes: list[tuple[int, int]] = []
    real_profile = cover_cache._column_edge_profile

    def _record(img: Image.Image) -> list[float]:
        sizes.append(img.size)
        return real_profile(img)

    monkeypatch.setattr(cover_cache, "_column_edge_profile", _record)
    for picture in (_jacket(), _spread(), _textured(800, 538, FRONT, 5), _contact_sheet(1916, 1182)):
        sizes.clear()
        _resize_cover(picture, 360, 540)
        assert len(sizes) == len(set(sizes)), f"{picture.size}: profiled {sizes}"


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


def test_stale_crop_rule_layouts_are_removed_once_after_upgrade(monkeypatch, tmp_path: Path) -> None:
    # 裁切规则升级后旧目录再也不会被读到，只能等 LRU 超限才淘汰；有了上限之前会一直占着磁盘
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await _insert_article(pool, tid=9202, preview_images='["https://img.example/pl.jpg"]')
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
        monkeypatch.setattr(cover_cache, "_stale_layout_purge", None)
        root = tmp_path / "cover_cache"
        stale = [root / "covers" / "360x540" / "1" / "yy" / "1.webp", root / "covers" / "c3" / "360x540" / "2" / "yy" / "2.webp"]
        current = root / "covers" / cover_cache._CROP_RULE_VERSION / "360x540" / "3" / "yy" / "3.webp"
        keep = [current, root / "previews" / "7b" / "0a" / "p.webp", root / "failures.json"]
        for path in [*stale, *keep]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")
        _record_downloads(monkeypatch)

        await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))
        await cover_cache._stale_layout_purge

        assert [p.relative_to(root).as_posix() for p in stale if p.exists()] == []
        assert [p.relative_to(root).as_posix() for p in keep if not p.exists()] == []
        assert sorted(d.name for d in (root / "covers").iterdir()) == [cover_cache._CROP_RULE_VERSION]
        first = cover_cache._stale_layout_purge
        await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))
        assert cover_cache._stale_layout_purge is first, "每个进程只清一次"
        await pool.close()

    asyncio.run(scenario())


def test_stale_layout_purge_logs_unreadable_cache_instead_of_raising(monkeypatch, tmp_path: Path) -> None:
    # 清理任务没人 await：异常留在任务上，只会在进程退出时冒一句 "Task exception was never retrieved"
    monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path))
    (tmp_path / "covers" / "c3").mkdir(parents=True)

    def unreadable(self: Path):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "iterdir", unreadable)
    sites: list[str] = []
    monkeypatch.setattr(cover_cache, "suppress", lambda *, site, exc=None, fallback=None, **_: sites.append(site) or fallback)

    assert cover_cache._purge_stale_cover_layouts() == []
    assert sites == ["crawler/cover_cache:purge_stale_layout_list"]


def test_stale_layout_purge_is_silent_on_fresh_cache(monkeypatch, tmp_path: Path) -> None:
    # 新装环境第一次取封面时 covers/ 还没建，这不是故障，不该每次启动都记一条
    monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
    sites: list[str] = []
    monkeypatch.setattr(cover_cache, "suppress", lambda *, site, exc=None, fallback=None, **_: sites.append(site) or fallback)

    assert cover_cache._purge_stale_cover_layouts() == []
    assert sites == []


MG_SPREAD = "https://image.mgstage.com/images/luxutv/259luxu/1408/pb_e_259luxu-1408.jpg"
MG_FRONT = "https://image.mgstage.com/images/luxutv/259luxu/1408/pf_e_259luxu-1408.jpg"
FORUM_COPY = "https://tu.example/forum/202105/24/093802.jpg"


def _record_downloads(monkeypatch, *, missing: tuple[str, ...] = ()) -> list[str]:
    calls: list[str] = []

    async def fake_download(url: str, referer=None):  # type: ignore[no-untyped-def]
        calls.append(url)
        return None if url in missing else _TINY_PNG

    monkeypatch.setattr(cover_cache, "download_image", fake_download)
    return calls


def test_mgstage_spread_is_replaced_by_official_front_image(monkeypatch, tmp_path: Path) -> None:
    # mgstage 的 pb_e_ 是摊平的封套，同目录的 pf_e_ 是官方正面（2026-10-30 抽样 30 篇全都有，422×600，与官方小图逐像素一致）
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await _insert_article(pool, tid=9301, preview_images=json.dumps([f"{MG_SPREAD},{FORUM_COPY}"]))
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
        calls = _record_downloads(monkeypatch)

        res = await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))

        assert calls == [MG_FRONT]
        assert res.relpath
        await pool.close()

    asyncio.run(scenario())


def test_mgstage_spread_is_used_when_front_image_is_missing(monkeypatch, tmp_path: Path) -> None:
    async def scenario() -> None:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        await run_ddl(pool, DDL)
        await _insert_article(pool, tid=9302, preview_images=json.dumps([f"{MG_SPREAD},{FORUM_COPY}"]))
        monkeypatch.setenv("COVER_CACHE_DIR", str(tmp_path / "cover_cache"))
        calls = _record_downloads(monkeypatch, missing=(MG_FRONT,))

        res = await get_or_build_cover(pool=pool, item_id=1, w=360, h=540, static_dir=Path("static"))

        assert calls == [MG_FRONT, MG_SPREAD]
        assert res.relpath
        await pool.close()

    asyncio.run(scenario())
