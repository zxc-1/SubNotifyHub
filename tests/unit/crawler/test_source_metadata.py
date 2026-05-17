from __future__ import annotations

from types import SimpleNamespace

from crawler.plugins.source_metadata import build_sources_meta_from_config, clamp_page_limit_for_sources


def test_source_metadata_preserves_config_section_order_and_source_limits() -> None:
    cfg = SimpleNamespace(
        sources=("x1080x", "sehuatang"),
        sehuatang_sections=("Z区", "A区"),
        sehuatang_page_limit=17,
        sehuatang_discover_mode="by_date",
        t66y_sections=("B区", "A区"),
        x1080x_sections=("中文字幕", "有码HD"),
        x1080x_page_limit=13,
    )

    meta = build_sources_meta_from_config(cfg)

    assert [item["id"] for item in meta["sources"]] == ["sehuatang", "t66y", "x1080x"]
    assert meta["sections_by_source"]["sehuatang"] == ["Z区", "A区"]
    assert meta["sections_by_source"]["t66y"] == ["B区", "A区"]
    assert meta["defaults"]["source"] == "x1080x"
    assert meta["defaults"]["page_limit"] == 13

    by_source = {item["id"]: item for item in meta["sources"]}
    assert by_source["sehuatang"]["default_page_limit"] == 17
    assert by_source["sehuatang"]["max_page_limit"] == 200
    assert by_source["sehuatang"]["supports_page_limit"] is True
    assert by_source["sehuatang"]["discover_modes"] == ["stop_tid", "by_date"]
    assert by_source["x1080x"]["default_page_limit"] == 13
    assert by_source["x1080x"]["max_page_limit"] == 200
    assert by_source["x1080x"]["supports_page_limit"] is True
    assert by_source["t66y"]["default_page_limit"] == 1
    assert by_source["t66y"]["max_page_limit"] == 1
    assert by_source["t66y"]["supports_page_limit"] is False


def test_clamp_page_limit_uses_lowest_supported_source_limit_and_ignores_t66y() -> None:
    meta = build_sources_meta_from_config(
        SimpleNamespace(
            sehuatang_sections=("国产原创",),
            sehuatang_page_limit=9,
            sehuatang_discover_mode="stop_tid",
            t66y_sections=("高清中文字幕",),
            x1080x_sections=("中文字幕",),
            x1080x_page_limit=11,
        )
    )

    assert clamp_page_limit_for_sources(999, ["sehuatang"], meta) == 200
    assert clamp_page_limit_for_sources(0, ["x1080x"], meta) == 1
    assert clamp_page_limit_for_sources(99, ["t66y"], meta) == 1
    assert clamp_page_limit_for_sources(250, ["sehuatang", "x1080x"], meta) == 200


def test_clamp_page_limit_defaults_to_first_supported_source_when_mixed_with_t66y() -> None:
    meta = build_sources_meta_from_config(
        SimpleNamespace(
            sehuatang_sections=("国产原创",),
            sehuatang_page_limit=17,
            sehuatang_discover_mode="stop_tid",
            t66y_sections=("高清中文字幕",),
            x1080x_sections=("中文字幕",),
            x1080x_page_limit=11,
        )
    )

    assert clamp_page_limit_for_sources(None, ["t66y", "sehuatang"], meta) == 17
