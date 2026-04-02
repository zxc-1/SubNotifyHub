from __future__ import annotations

from tg_bot.features.hdhive.parser import extract_media_info
from tg_bot.features.hdhive.views import build_pan_menu


def test_extract_media_info_movie_prefers_movie_title_and_year() -> None:
    group_data = {
        "baiDu": [
            {
                "title": "过家家 (2026)",
                "movie": {"title": "过家家", "original_title": "过家家", "release_date": "2026-01-01"},
                "unlock_points": 0,
            }
        ],
    }
    info = extract_media_info(group_data)
    assert info["type"] == "movie"
    assert info["name"] == "过家家"
    assert info["year"] == "2026"


def test_extract_media_info_falls_back_to_resource_title_when_movie_missing() -> None:
    group_data = {
        "baiDu": [
            {
                "title": "过家家 (2026)",
                "unlock_points": 0,
            }
        ],
    }
    info = extract_media_info(group_data)
    assert info["name"] == "过家家"
    assert info["year"] == "2026"


def test_pan_menu_resource_label_includes_resolution_lang_type_size_source() -> None:
    media_info = {"name": "过家家", "year": "2026"}
    resources = [
        {
            "unlock_points": 0,
            "video_resolution": ["4K"],
            "subtitle_language": ["简中"],
            "subtitle_type": ["内嵌"],
            "share_size": "20.5GB",
            "source": ["WEB-DL/WEBRip"],
        }
    ]
    _header, kb = build_pan_menu("tok", "baiDu", resources, media_info)
    text = kb["inline_keyboard"][0][0]["text"]
    assert "🆓" in text
    assert "4K" in text
    assert "简中" in text
    assert "内嵌" in text
    assert "20.5GB" in text
    assert "WEB-DL/WEBRip" in text
