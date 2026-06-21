from __future__ import annotations

from crawler.pipeline.article_identity import build_article_identity, canonical_detail_url, parse_source_tid


def test_x1080x_archiver_and_normal_detail_share_identity() -> None:
    archiver = "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288&archiver=1"
    normal = "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288&extra=page%3D2"

    assert parse_source_tid("x1080x", external_id="", detail_url=archiver, raw={}) == 1030288
    assert canonical_detail_url("x1080x", normal, external_id="1030288") == "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288"
    assert canonical_detail_url("x1080x", archiver, external_id="1030288") == "https://agaghhh.cc/forum.php?mod=viewthread&tid=1030288"


def test_sehuatang_mobile_and_forum_urls_share_tid() -> None:
    mobile = "https://sehuatang.org/forum.php?mod=viewthread&tid=3366044&mobile=2"
    thread = "https://sehuatang.org/thread-3366044-1-1.html"

    assert parse_source_tid("sehuatang", external_id="", detail_url=mobile, raw={}) == 3366044
    assert parse_source_tid("sehuatang", external_id="", detail_url=thread, raw={}) == 3366044


def test_t66y_detail_url_extracts_numeric_tid() -> None:
    detail_url = "https://t66y.com/htm_data/2603/2/7178150.html"
    identity = build_article_identity(
        source="t66y",
        external_id=detail_url,
        detail_url=detail_url,
        magnet="magnet:?xt=urn:btih:259214e38a3391fb4a56881648780d01bafd369b&dn=demo",
        raw={},
    )

    assert identity.source_tid == 7178150
    assert identity.magnet_hash == "259214e38a3391fb4a56881648780d01bafd369b"
    assert identity.canonical_detail_url == detail_url


def test_extract_magnet_hash_accepts_base32_btih() -> None:
    detail_url = "https://example/detail"
    identity = build_article_identity(
        source="demo",
        external_id="",
        detail_url=detail_url,
        magnet="magnet:?xt=urn:btih:ABCDEFGHIJKLMNOPQRSTUVWXYZ234567&dn=demo",
        raw={},
    )

    assert identity.magnet_hash == "abcdefghijklmnopqrstuvwxyz234567"
