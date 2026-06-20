import pytest

from application.usecases.share_resolver import pre_resolve, pre_resolve_cache
from application.usecases.share_resolver import repo as share_repo


@pytest.mark.asyncio
async def test_disable_bad_series_mapping_calls_repo_with_sk_and_media_type(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []

    def _upsert_series_mapping(**kwargs) -> None:
        calls.append(dict(kwargs))

    async def _to_thread(func, /, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(share_repo, "upsert_series_mapping", _upsert_series_mapping)
    monkeypatch.setattr(pre_resolve_cache.asyncio, "to_thread", _to_thread)

    decision_trace: list[str] = []

    await pre_resolve_cache._disable_bad_series_mapping(best_sk="demo-sk", decision_trace=decision_trace)

    assert decision_trace == ["pre:series_cache_disable_bad"]
    assert calls == [
        {
            "sk": "demo-sk",
            "tmdb_id": 0,
            "media_type": "tv",
            "title": "",
            "year": None,
            "confidence": 0.0,
            "source": "disabled_bad",
        }
    ]


@pytest.mark.asyncio
async def test_pre_resolve_title_cache_must_not_override_force_mt_movie(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Matcher:
        def detect_tv_hint(self, _text: str) -> bool:
            return False

        def extract_tmdb_id_from_text(self, _text: str):
            return None

        def extract_imdb_id_from_text(self, _text: str):
            return None

        def make_title_fingerprint(self, title, year, media_type, season=None):  # type: ignore[no-untyped-def]
            return f"{title}|{year}|{media_type}|{season}"

        async def fetch_tmdb_detail(self, tmdb_id: int, *, prefer_media_type=None, **_kwargs):  # type: ignore[no-untyped-def]
            assert tmdb_id == 5929
            assert prefer_media_type == "tv"
            return {
                "tmdb_id": 5929,
                "media_type": "tv",
                "title": "斗牛，要不要",
                "year": 2009,
                "rating": 8.0,
                "vote_count": 500,
            }

        def score_candidate_meta(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            return 0.95, 0.95, {}

    def _get_title_mapping(fp: str):
        if fp == "斗牛|2009|tv|None":
            return {"tmdb_id": 5929, "media_type": "tv", "title": "斗牛，要不要"}
        return None

    monkeypatch.setattr(pre_resolve, "tmdb", lambda: _Matcher())
    monkeypatch.setattr(share_repo, "get_title_mapping", _get_title_mapping)

    trace: list[str] = []
    result = await pre_resolve.pre_resolve_from_names_and_caches(
        q_title="斗牛",
        q_year=2009,
        season_hint_eff=None,
        tvish=False,
        vc_reliable=False,
        video_count=1,
        hints2=["#电影"],
        filename="斗牛.2009.mkv",
        hint_name="电影 斗牛",
        share_title="电影 斗牛",
        dir_path=[],
        force_mt="movie",
        cached_weak=None,
        decision_trace=trace,
    )

    assert result["picked"] is None
    assert result["from_source"] is None
    assert any("media_type_mismatch:movie!=tv" in item for item in trace)
