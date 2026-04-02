# -*- coding: utf-8 -*-

from __future__ import annotations


def test_extract_clean_title_year_from_forwarded_card():
    from application.usecases.share_resolver.hints.hints_clean_title import extract_clean_title_year_from_message

    txt = """🎥 斗牛 (2009)
⭐ 评分：7.1
🏷 类型：剧情 / 战争
👥 主演：黄渤 / 闫妮 / 高虎
🔖 标签: #斗牛 #电影
📢 频道：@Lsp115
🤖 投稿：@tpbox_bot
✈️ 机场：红杏云 | 糖果云
"""

    r = extract_clean_title_year_from_message(txt)
    assert r is not None
    assert r.title == "斗牛"
    assert r.year == 2009
    assert r.conf >= 0.65
    assert r.media_hint == "movie"


def test_build_hint_pack_prefers_clean_title_year_and_movie_hint():
    from application.usecases.share_resolver.hints.hints_core import build_hint_pack

    txt = """🎥 斗牛 (2009)
⭐ 评分：7.1
🏷 类型：剧情 / 战争
🔖 标签: #斗牛 #电影
📢 频道：@Lsp115
"""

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
        hint_text=txt,
        season_hint=None,
        best=best,
        evidence_temp_unavailable=False,
        evidence_weak=False,
    )

    assert hp.get("q_title") == "斗牛"
    assert hp.get("q_year") == 2009
    # movie hint should override accidental tv forcing when no explicit season markers
    assert hp.get("force_mt") == "movie"
    assert hp.get("clean_title") == "斗牛"
    assert hp.get("clean_year") == 2009
    assert float(hp.get("clean_conf") or 0.0) >= 0.65
    assert hp.get("clean_media_hint") == "movie"
