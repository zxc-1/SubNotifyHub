import asyncio

from application.usecases.share_resolver import tmdb_lookup as lookup_mod


def test_full_high_conf_unique_skips_light_stage(monkeypatch):
    """A3 回归：Stage-A(full) 已高置信唯一候选时，应跳过 Stage-B(light)。

    同时验证：即使存在双语主提示（should_force_stage_b=True），也会被
    skip_stage_b_reason=full_high_conf_unique 压住，不再调用 light。
    """

    class FakeMatcher:
        def __init__(self):
            self.calls: list[tuple[str, str]] = []

        async def guess_tmdb_from_filename(self, hint: str, *, force_media_type=None, mode="full"):
            self.calls.append((mode, str(hint)))
            # full: 唯一候选，高置信
            return {
                "ok": True,
                "candidates": [
                    {
                        "tmdb_id": 101,
                        "media_type": "movie",
                        "title": "Cow (2009)",
                        "year": 2009,
                        "score": 0.994,
                        "coverage": 0.955,
                    }
                ],
            }

        def parse_title_year_from_filename(self, s: str):
            # 返回 (title, year, media_hint)
            return ("Cow", 2009, "movie")

        async def fetch_tmdb_detail(self, *args, **kwargs):
            return None

    fake = FakeMatcher()
    monkeypatch.setattr(lookup_mod, "tmdb", lambda: fake)

    async def run():
        return await lookup_mod.build_candidate_sets(
            hints_main=["斗牛 (2009)", "Cow.2009.2160p.WEB-DL.mkv"],
            hints_msg=[],
            hints_extra=[],
            hints2=["斗牛 (2009)", "Cow (2009)"],
            q_title="斗牛",
            q_year=2009,
            force_mt="movie",
            season_hint_eff=None,
            episode_set=None,
            cached_fp_tid=None,
            seed_candidates=None,
        )

    out = asyncio.run(run())

    # 只应调用 full，不应调用 light
    modes = [m for m, _h in fake.calls]
    assert "full" in modes
    assert "light" not in modes
    assert str(out.get("skip_stage_b_reason") or "") == "full_high_conf_unique"
