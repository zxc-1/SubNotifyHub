import asyncio

from application.usecases.share_resolver import decide as decide_mod


def test_L2_allows_auto_bind_when_unique_high_conf(monkeypatch):
    """A2 折中版回归：evidence_level>=2 且唯一高置信候选应允许自动绑定。

    断言：decision=auto_bind, auto_strength=medium, decision_code=AUTO_BIND_STRONG_EQ
    且不会被 evidence gate 静默打回。
    """

    class _FakeMatcher:
        def should_auto_pick(self, *args, **kwargs):
            # 强制让默认 autopick 失败，确保本测试命中“强证据等价条件”。
            return False

    monkeypatch.setattr(decide_mod, "tmdb", lambda: _FakeMatcher())

    async def _fake_detail(*args, **kwargs):
        return None

    monkeypatch.setattr(decide_mod, "tmdb_detail_safe", _fake_detail)

    cands_all = [
        {
            "tmdb_id": 100,
            "media_type": "movie",
            "title": "Cow (2009)",
            "year": 2009,
            "score": 0.995,
            "coverage": 0.96,
        }
    ]

    async def run():
        return await decide_mod.decide_best_candidate(
            cands_all=cands_all,
            cands_show_count=1,
            q_title="Cow",
            q_year=2009,
            used_title="Cow",
            used_year=2009,
            used_mt="movie",
            used_season=None,
            force_mt="movie",
            has_main_hint=True,
            selected_hints_count=1,
            evidence_level=2,
            evidence_level_desc="L2:single_video",
        )

    res = asyncio.run(run())

    assert res["ok_pick"] is True
    assert res["decision"] == "auto_bind"
    assert res["auto_strength"] == "medium"
    assert res["decision_code"] == "AUTO_BIND_STRONG_EQ"
    assert res["gated"] is False
    assert isinstance(res.get("picked"), dict)
    assert int(res["picked"].get("tmdb_id") or 0) == 100
