# -*- coding: utf-8 -*-
from __future__ import annotations


def test_parser_provides_hint_text_raw_with_newlines() -> None:
    from tg_bot.common.parser import parse_incoming_text

    txt = """🎥 斗牛 (2009)
⭐ 评分：7.1
🏷 类型：剧情 / 战争
🔖 标签: #斗牛 #电影
📢 频道：@Lsp115
https://115cdn.com/s/swfdibe3wrb?password=l9c6
"""

    out = parse_incoming_text(txt)
    assert isinstance(out, dict)
    assert out.get("kind") == "url_sets"
    assert out.get("hint_text") and isinstance(out.get("hint_text"), str)
    assert out.get("hint_text_raw") and isinstance(out.get("hint_text_raw"), str)

    # raw keeps line breaks; legacy hint_text stays single-line
    assert "\n" in out["hint_text_raw"]
    assert "\n" not in out["hint_text"]

    # Ensure title/year tokens survived URL stripping
    assert "斗牛" in out["hint_text_raw"]
    assert "2009" in out["hint_text_raw"]


def test_detect_tv_hint_not_triggered_by_channel_handle() -> None:
    from integrations.tmdb_match import detect_tv_hint

    assert detect_tv_hint("📢 频道：@Lsp115") is False
    assert detect_tv_hint("@Lsp115") is False
    # still detect real TV tokens
    assert bool(detect_tv_hint("S01E02")) is True


def test_build_hint_pack_uses_hint_text_raw_for_clean_extraction() -> None:
    from application.usecases.share_resolver.hints.hints_core import build_hint_pack

    hint_text_raw = """🎥 斗牛 (2009)
⭐ 评分：7.1
🔖 标签: #斗牛 #电影
📢 频道：@Lsp115
"""
    # Simulate upstream one-line compression (contains @handle and tags)
    hint_text = "🎥 斗牛 2009 ⭐ 评分：7.1 🔖 标签: #斗牛 #电影 📢 频道：@Lsp115"

    best = {
        "ok": True,
        "filename": "Cow.2009.2160p.10bit.DV.WEB-DL.H265.AAC.mp4",
        "hint_name": "Cow.2009.2160p.10bit.DV.WEB-DL.H265.AAC.mp4",
        "share_title": "🎥 斗牛 (2009)",
        "fallback": False,
        "video_count_scope": "root",
        "video_count": 1,
        "video_samples": ["Cow.2009.2160p.10bit.DV.WEB-DL.H265.AAC.mp4"],
    }

    hp = build_hint_pack(
        share_url="https://115cdn.com/s/swfdibe3wrb?password=l9c6",
        hint_text=hint_text,
        hint_text_raw=hint_text_raw,
        season_hint=None,
        best=best,
        evidence_temp_unavailable=False,
        evidence_weak=False,
    )

    assert hp.get("clean_title") == "斗牛"
    assert hp.get("clean_year") == 2009
    assert hp.get("q_title") == "斗牛"
    assert hp.get("q_year") == 2009
    assert hp.get("force_mt") == "movie"


def test_parse_incoming_text_magnet_case_keeps_same_url_sets_shape() -> None:
    from tg_bot.common.parser import parse_incoming_text

    legacy = parse_incoming_text("magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678")

    assert set(legacy) == {
        "kind",
        "share_urls",
        "telegra_urls",
        "offline_urls",
        "hdhive_urls",
        "http_other_urls",
        "http_other_ctx",
        "hint_text",
        "hint_text_raw",
        "tmdb_id",
        "wp_path_id",
        "season",
    }
