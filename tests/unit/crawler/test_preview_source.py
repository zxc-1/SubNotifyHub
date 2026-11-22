from __future__ import annotations

import asyncio
import json
from pathlib import Path

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.preview_source import PreviewSource, resolve_preview_source

DDL = Path("crawler/db/ddl_sqlite.sql")
DETAIL = "https://sht.example/t/9301"
LOCAL_COVER = "https://tu.ymawv.la/tupian/forum/9301-0.jpg"
LOCAL_SHOT = "https://imgfor80.me/images/9301-1.jpg"
EXTERNAL_SHOT = "https://awsimgsrc.dmm.co.jp/pics_dig/digital/video/ssis00101/ssis00101jp-1.jpg"
PROVIDER_URL = "https://www.javbus.com/SSIS-101"
JAVDB_URL = "https://javdb.com/v/abcde"
JAVDB_SHOT = "https://c0.jdbstatic.com/samples/ab/abcde_l_0.jpg"
# 旧解析存下的「相关影片」链接，指向 javdb 自己的 HTML 页
JAVDB_RELATED = "https://javdb.com/v/zzzzz"


async def _seed(pool, *, number: str, preview_images: list[str]) -> None:
    await run_ddl(pool, DDL)
    await pool.execute(
        """
        INSERT INTO public.article (id, tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url, section, number)
        VALUES (1, 9301, 'sehuatang', 't', '2026-04-24', 'magnet:x', $1, '', $2, '亚洲有码', $3)
        """,
        json.dumps(preview_images),
        DETAIL,
        number,
    )
    await pool.execute(
        """
        INSERT INTO crawler.external_metadata_cache (provider, number, provider_url, preview_urls_json, status, fetched_at, expires_at)
        VALUES ('javbus', 'SSIS-101', $1, $2, 'success', now(), '2999-01-01T00:00:00')
        """,
        PROVIDER_URL,
        json.dumps([EXTERNAL_SHOT]),
    )
    await pool.execute(
        """
        INSERT INTO crawler.external_metadata_cache (provider, number, provider_url, preview_urls_json, status, fetched_at, expires_at)
        VALUES ('javdb', 'SSIS-101', $1, $2, 'success', now(), '2026-08-01T00:00:00')
        """,
        JAVDB_URL,
        json.dumps([JAVDB_SHOT, JAVDB_RELATED]),
    )


def _resolve_all(tmp_path: Path, urls: list[str], *, number: str = "SSIS-101", preview_images: list[str] | None = None, article_id: int = 1) -> list:
    async def scenario() -> list:
        pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
        try:
            await _seed(pool, number=number, preview_images=[LOCAL_COVER, LOCAL_SHOT] if preview_images is None else preview_images)
            return [await resolve_preview_source(pool, article_id=article_id, url=url) for url in urls]
        finally:
            await pool.close()

    return asyncio.run(scenario())


def test_article_images_resolve_with_the_post_as_referer(tmp_path: Path) -> None:
    assert _resolve_all(tmp_path, [LOCAL_COVER, LOCAL_SHOT]) == [
        PreviewSource(url=LOCAL_COVER, referer=DETAIL),
        PreviewSource(url=LOCAL_SHOT, referer=DETAIL),
    ]


def test_external_gallery_images_resolve_with_the_provider_page_as_referer(tmp_path: Path) -> None:
    assert _resolve_all(tmp_path, [EXTERNAL_SHOT]) == [PreviewSource(url=EXTERNAL_SHOT, referer=PROVIDER_URL)]


def test_external_images_match_any_alias_of_a_multi_number_article(tmp_path: Path) -> None:
    # 详情页按番号别名链取第三方资料（"ssis-101,SSIS-00101" -> SSIS-101 / SSIS-00101），白名单与之一致
    assert _resolve_all(tmp_path, [EXTERNAL_SHOT], number="ssis-101,SSIS-00101") == [PreviewSource(url=EXTERNAL_SHOT, referer=PROVIDER_URL)]


def test_urls_not_belonging_to_the_article_are_refused(tmp_path: Path) -> None:
    # 不能把 /preview 当开放代理：只认本帖图片和本帖番号的第三方资料图
    assert _resolve_all(
        tmp_path,
        ["https://evil.example/a.jpg", LOCAL_SHOT + "?x=1", ""],
    ) == [None, None, None]


def test_javdb_page_links_cached_by_the_old_parser_are_refused(tmp_path: Path) -> None:
    # 白名单与详情页展示用同一条规则：详情页不再显示的链接，/preview 也不替它去抓 javdb 的 HTML 页
    assert _resolve_all(tmp_path, [JAVDB_SHOT, JAVDB_RELATED]) == [PreviewSource(url=JAVDB_SHOT, referer=JAVDB_URL), None]


def test_external_images_of_another_number_are_refused(tmp_path: Path) -> None:
    assert _resolve_all(tmp_path, [EXTERNAL_SHOT], number="ABP-123") == [None]


def test_internal_addresses_stored_in_crawled_content_are_refused(tmp_path: Path) -> None:
    internal = "http://127.0.0.1:18001/admin/api/config"
    assert _resolve_all(tmp_path, [internal], preview_images=[LOCAL_COVER, internal]) == [None]


def test_missing_article_resolves_to_nothing(tmp_path: Path) -> None:
    assert _resolve_all(tmp_path, [LOCAL_SHOT], article_id=404) == [None]
