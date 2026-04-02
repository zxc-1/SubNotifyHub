# -*- coding: utf-8 -*-

from __future__ import annotations


def test_single_video_promotes_evidence_to_L2_single_video() -> None:
    """单文件分享：video_samples 为空时也应能提升到 L2:single_video。"""

    from application.usecases.share_resolver.hints.hints_core import build_hint_pack

    txt = """🎥 斗牛 (2009)
⭐ 评分：7.1
🏷 类型：剧情 / 战争
"""

    # video_samples 被去重清空（vsn=0）
    best = {
        "ok": True,
        "filename": "Cow.2009.2160p.10bit.DV.WEB-DL.H265.AAC.mp4",
        "hint_name": "Cow.2009.2160p.10bit.DV.WEB-DL.H265.AAC.mp4",
        "share_title": "🎥 斗牛 (2009)",
        "fallback": False,
        "video_count_scope": "root",
        "video_count": 1,
        "video_samples": [],
    }

    hp = build_hint_pack(
        share_url="https://115cdn.com/s/swfdibe3wrb?password=l9c6",
        hint_text=txt,
        season_hint=None,
        best=best,
        evidence_temp_unavailable=False,
        evidence_weak=False,
    )

    assert int(hp.get("evidence_level") or 0) == 2
    assert str(hp.get("evidence_level_desc") or "") == "L2:single_video"
