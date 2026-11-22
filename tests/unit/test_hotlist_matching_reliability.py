from __future__ import annotations

from typing import Any

import pytest

from domain.tmdb_match.scoring import score_candidate_meta
from domain.tmdb_match.types import Candidate
from douban_hotlist import resolver, resolver_context_ops, resolver_tmdb_ops


class MemoryStore:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.writes: list[tuple[str, Any, int]] = []

    async def get_json(self, key: str) -> Any:
        return self.values.get(key)

    async def set_json(self, key: str, payload: Any, ttl_sec: int) -> None:
        self.values[key] = payload
        self.writes.append((key, payload, ttl_sec))


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> MemoryStore:
    value = MemoryStore()
    monkeypatch.setattr(resolver_tmdb_ops, "get_kv_store_async", lambda: value)
    monkeypatch.setattr(resolver_context_ops, "get_kv_store_async", lambda: value)
    return value


def pick(candidates: list[Candidate], *, title: str = "Unseen Orchid", year: int | None = 2026, prefer: str = "movie"):
    return resolver_tmdb_ops._pick_best_tmdb_title_candidate(
        candidates, query_title=title, year=year, prefer_media_type=prefer, score_fn=score_candidate_meta, detail=False
    )[0]


def test_unrelated_popular_candidate_cannot_win() -> None:
    exact = Candidate(1, "movie", "Unseen Orchid", 2026, vote_count=0)
    wrong = Candidate(2, "movie", "A Completely Different Film", 2026, vote_count=50000)
    assert pick([exact, wrong])["tmdb_id"] == 1


@pytest.mark.parametrize(("title", "year"), [("Amélie", 2001), ("9", 2009)])
def test_exact_international_and_short_titles_keep_identity_checks(title, year):
    exact = Candidate(1, "movie", title, year)
    assert pick([exact], title=title, year=year)["tmdb_id"] == 1
    assert pick([exact, Candidate(2, "movie", title, year)], title=title, year=year) is None
    assert pick([exact], title=title, year=year + 5) is None
    assert pick([exact], title=title, year=year, prefer="tv") is None
    if title == "9":
        assert pick([exact], title="9", year=None) is None
        assert pick([exact], title="9", year=2009, prefer="") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("cache_key", ["hotlist:meta:42", "hotlist:imdb:42"])
async def test_list_hints_preserve_cached_imdb_without_fetching_detail(store, monkeypatch, cache_key):
    from unittest.mock import AsyncMock

    from integrations.tmdb_match import tmdb_match_api

    store.values[cache_key] = {"imdb_id": "tt1234567"} if ":meta:" in cache_key else "tt1234567"
    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", AsyncMock(side_effect=AssertionError("unexpected detail request")))
    monkeypatch.setattr(tmdb_match_api, "find_by_external_id", AsyncMock(return_value=[Candidate(101, "movie", "Unseen Orchid", 2026)]))
    search = AsyncMock(return_value=[Candidate(101, "movie", "Unseen Orchid", 2026), Candidate(202, "movie", "Unseen Orchid", 2026)])
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    create = AsyncMock(return_value=(True, "ok"))
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    assert await resolver.resolve_and_subscribe("42", title_hint="Unseen Orchid", year_hint=2026, media_type_hint="movie") == (True, "ok")
    assert create.await_args.kwargs["tmdb_id"] == 101
    search.assert_not_awaited()


@pytest.mark.parametrize("title", ["A Completely Different Film", "Unseen Orchids"])
def test_unqualified_title_is_not_a_match(title: str) -> None:
    assert pick([Candidate(2, "movie", title, 2026, vote_count=50000)]) is None


def test_qualified_similar_title_is_accepted() -> None:
    assert pick([Candidate(1, "movie", "Unseen Orchid Chronicles", 2026)])["tmdb_id"] == 1


def test_same_title_year_different_ids_are_ambiguous() -> None:
    assert pick([Candidate(1, "movie", "Unseen Orchid", 2026), Candidate(2, "movie", "Unseen Orchid", 2026, vote_count=50000)]) is None


def test_duplicate_same_identity_is_not_ambiguous() -> None:
    assert pick([Candidate(1, "movie", "Unseen Orchid", 2026), Candidate(1, "movie", "Unseen Orchid", 2026)])["tmdb_id"] == 1


def test_same_numeric_id_in_different_media_types_is_ambiguous() -> None:
    assert pick([Candidate(1, "movie", "Unseen Orchid", 2026), Candidate(1, "tv", "Unseen Orchid", 2026)], prefer="") is None


@pytest.mark.parametrize("year", [2025, 2026, 2027])
def test_release_year_tolerance(year: int) -> None:
    assert pick([Candidate(1, "movie", "Unseen Orchid", year)])["tmdb_id"] == 1


@pytest.mark.parametrize("year", [2012, 2024, 2028])
def test_known_incompatible_year_is_rejected(year: int) -> None:
    assert pick([Candidate(1, "movie", "Unseen Orchid", year)]) is None


def test_exact_year_disambiguates_unknown_year() -> None:
    assert pick([Candidate(1, "movie", "Unseen Orchid", 2026), Candidate(2, "movie", "Unseen Orchid", None, vote_count=50000)])["tmdb_id"] == 1


def test_exact_title_disambiguates_close_prefix_title() -> None:
    assert (
        pick(
            [Candidate(1, "movie", "The Silent Garden", 2026), Candidate(2, "movie", "The Silent Garden Chronicles", 2026, vote_count=50000)],
            title="The Silent Garden",
        )["tmdb_id"]
        == 1
    )


@pytest.mark.parametrize("candidate_title", ["Orchid", "Orchid 3", "Orchid 2 Season 3"])
def test_title_numbers_and_season_must_not_conflict(candidate_title: str) -> None:
    assert pick([Candidate(1, "tv", candidate_title, 2026)], title="Orchid 2 Season 2", prefer="tv") is None


@pytest.mark.asyncio
async def test_variants_continue_after_wrong_type(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    calls = []

    async def search(query: str, **kwargs: Any):
        calls.append(query)
        media_type = "movie" if query == "Unseen Orchid (2026)" else "tv"
        return [Candidate(1, media_type, "Unseen Orchid", 2026)]

    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    result = await resolver.resolve_tmdb_by_title("Unseen Orchid (2026)", year=2026, prefer_media_type="tv")
    assert result is not None and result["media_type"] == "tv"
    assert "Unseen Orchid" in calls


@pytest.mark.asyncio
async def test_search_error_does_not_become_cached_empty_result(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    async def search(query: str, **kwargs: Any):
        raise RuntimeError("search unavailable")

    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    with pytest.raises(RuntimeError, match="search unavailable"):
        await resolver.resolve_tmdb_by_title("Unseen Orchid", year=2026)
    assert store.writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", [False, True])
async def test_imdb_rejects_wrong_type(monkeypatch: pytest.MonkeyPatch, store: MemoryStore, cached: bool) -> None:
    from integrations.tmdb_match import tmdb_match_api

    wrong = {"tmdb_id": 1, "media_type": "movie", "name": "Unseen Orchid", "year": 2026}
    if cached:

        async def get_json(key: str):
            return wrong

        monkeypatch.setattr(store, "get_json", get_json)

    async def find(imdb: str, **kwargs: Any):
        return [Candidate(1, "movie", "Unseen Orchid", 2026)]

    monkeypatch.setattr(tmdb_match_api, "find_by_external_id", find)
    assert await resolver.resolve_tmdb_by_imdb("tt1234567", prefer_media_type=" TV ") is None
    assert all(not payload.get("tmdb_id") for _, payload, _ in store.writes)


@pytest.mark.asyncio
async def test_imdb_cache_is_partitioned_by_normalized_type(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    calls = []

    async def find(imdb: str, **kwargs: Any):
        calls.append(imdb)
        return [Candidate(1, "movie", "Unseen Orchid", 2026), Candidate(1, "tv", "Unseen Orchid", 2026)]

    monkeypatch.setattr(tmdb_match_api, "find_by_external_id", find)
    movie = await resolver.resolve_tmdb_by_imdb("tt1234567", prefer_media_type="movie")
    tv = await resolver.resolve_tmdb_by_imdb("tt1234567", prefer_media_type=" TV ")
    assert movie["media_type"] == "movie"
    assert tv["media_type"] == "tv"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_legacy_title_match_cache_is_not_reused(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    store.values["hotlist:tmdb:title:unseen orchid:2026:movie"] = {"tmdb_id": 2, "media_type": "movie", "name": "Wrong", "year": 2026}

    async def search(query: str, **kwargs: Any):
        return [Candidate(1, "movie", "Unseen Orchid", 2026)]

    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    assert (await resolver.resolve_tmdb_by_title("Unseen Orchid", year=2026, prefer_media_type="movie"))["tmdb_id"] == 1


@pytest.mark.asyncio
async def test_failed_tv_correction_discards_movie(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    async def search(query: str, **kwargs: Any):
        return [Candidate(1, "movie", "Unseen Orchid", 2026)]

    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    ctx = resolver._build_resolve_context(
        "1", title_hint="Unseen Orchid Season 2", prefer_media_type="tv", source_tag=None, source_label=None, source_value=None
    )
    ctx.tmdb = {"tmdb_id": 1, "media_type": "movie", "name": "Unseen Orchid", "year": 2026}
    await resolver._maybe_retry_tv_title_search(ctx, year_hint=2026)
    assert ctx.tmdb is None


@pytest.mark.asyncio
@pytest.mark.parametrize("prefer,meta_type", [("movie", "movie"), (None, "movie")])
async def test_resolver_rejects_movie_season_conflict_before_subscription(
    monkeypatch: pytest.MonkeyPatch, store: MemoryStore, prefer: str | None, meta_type: str
) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []

    async def html(subject_id: str):
        return f'<meta property="og:type" content="{meta_type}"><span class="year">(2026)</span>'

    async def search(query: str, **kwargs: Any):
        return [Candidate(1, prefer or "tv", "Unseen Orchid", 2026)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    ok, reason = await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid Season 2", prefer_media_type=prefer)
    assert ok is False
    assert "media_type" in reason
    assert created == []


@pytest.mark.asyncio
async def test_actual_resolver_subscribes_only_qualified_identity(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []

    async def html(subject_id: str):
        return '<meta property="og:type" content="movie"><span class="year">(2026)</span>'

    async def search(query: str, **kwargs: Any):
        return [Candidate(1, "movie", "Unseen Orchid", 2026), Candidate(2, "movie", "A Completely Different Film", 2026, vote_count=50000)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    assert await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid") == (True, "ok")
    assert [(row["media_type"], row["tmdb_id"]) for row in created] == [("movie", 1)]


@pytest.mark.asyncio
@pytest.mark.parametrize("candidate_title,candidate_year", [("Unseen Orchid", 2012), ("Unseen Orchid 3", 2026)])
async def test_resolver_rejects_incompatible_imdb_identity(
    monkeypatch: pytest.MonkeyPatch, store: MemoryStore, candidate_title: str, candidate_year: int
) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []

    async def html(subject_id: str):
        return '<meta property="og:type" content="movie"><span class="year">(2026)</span><div id="info">IMDb: tt1234567</div>'

    async def find(imdb: str, **kwargs: Any):
        return [Candidate(1, "movie", candidate_title, candidate_year)]

    async def search(query: str, **kwargs: Any):
        return []

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "find_by_external_id", find)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    ok, _ = await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid")
    assert ok is False
    assert created == []


@pytest.mark.asyncio
async def test_confirmed_suffix_season_cannot_override_known_movie(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []

    async def html(subject_id: str):
        return '<meta property="og:type" content="movie"><span class="year">(2026)</span><span>又名:</span> Unseen Orchid Season 2<br>'

    async def search(query: str, **kwargs: Any):
        return [Candidate(1, "tv", "Unseen Orchid", 2026)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    ok, reason = await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid 2", prefer_media_type="tv")
    assert ok is False
    assert reason == "media_type_season_conflict"
    assert created == []


def test_roman_title_numbers_cannot_match_different_sequel() -> None:
    assert pick([Candidate(1, "movie", "The Silent Orchid Returns Forever III", 2026)], title="The Silent Orchid Returns Forever II") is None


@pytest.mark.parametrize("sequel", ["2", "ii", "Ⅱ"])
def test_equivalent_roman_and_arabic_sequel_numbers_are_consistent(sequel: str) -> None:
    expected = "The Silent Orchid Returns Forever II"
    actual = f"The Silent Orchid Returns Forever {sequel}"
    assert resolver_context_ops.title_consistent(expected, actual)
    result = pick([Candidate(1, "movie", actual, 2026)], title=expected)
    assert result is not None and result["tmdb_id"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["title", "imdb"])
async def test_resolver_matches_later_season_to_earlier_series_year(monkeypatch: pytest.MonkeyPatch, store: MemoryStore, route: str) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []
    search_years = []
    imdb_calls = []

    async def html(subject_id: str):
        imdb = '<div id="info">IMDb: tt1234567</div>' if route == "imdb" else ""
        return '<meta property="og:type" content="tv"><span class="year">(2026)</span>' + imdb

    async def find(imdb: str, **kwargs: Any):
        imdb_calls.append(imdb)
        return [Candidate(1, "tv", "Unseen Orchid", 2022)]

    async def search(query: str, **kwargs: Any):
        search_years.append(kwargs.get("year"))
        return [Candidate(1, "tv", "Unseen Orchid", 2022)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "find_by_external_id", find)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    assert await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid Season 2", prefer_media_type="tv") == (True, "ok")
    assert [(row["media_type"], row["tmdb_id"], row["season"], row["year"]) for row in created] == [("tv", 1, 2, 2026)]
    assert (await resolver.resolve_subject_meta("1"))["year"] == 2026
    assert search_years == ([None] if route == "title" else [])
    assert imdb_calls == (["tt1234567"] if route == "imdb" else [])


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["title", "imdb", "cached"])
@pytest.mark.parametrize("media_type", ["movie", "tv"])
async def test_resolver_keeps_known_year_gate_without_later_season(monkeypatch: pytest.MonkeyPatch, store: MemoryStore, route: str, media_type: str) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []
    search_years = []
    if route == "cached":
        store.values[resolver._build_title_tmdb_cache_key("Unseen Orchid", year=2026, prefer_media_type=media_type)] = {
            "tmdb_id": 1,
            "media_type": media_type,
            "name": "Unseen Orchid",
            "year": 2022,
        }

    async def html(subject_id: str):
        imdb = '<div id="info">IMDb: tt1234567</div>' if route == "imdb" else ""
        return f'<meta property="og:type" content="{media_type}"><span class="year">(2026)</span>' + imdb

    async def find(imdb: str, **kwargs: Any):
        return [Candidate(1, media_type, "Unseen Orchid", 2022)]

    async def search(query: str, **kwargs: Any):
        search_years.append(kwargs.get("year"))
        return [Candidate(1, media_type, "Unseen Orchid", 2022)] if route == "title" else []

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "find_by_external_id", find)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    ok, _ = await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid", prefer_media_type=media_type)
    assert ok is False
    assert created == []
    if route == "cached":
        assert search_years == []
    else:
        assert search_years[0] == 2026


def test_high_score_with_different_text_is_not_qualified() -> None:
    title = "红色 蓝色 黄色 绿色 紫色"
    candidate = Candidate(7, "movie", "红色 蓝色 黄色 绿色 黑色", 2026)
    score, coverage, matched = score_candidate_meta(title, 2026, candidate)
    assert score >= resolver_tmdb_ops.TITLE_MATCH_MIN_SCORE
    assert coverage >= resolver_tmdb_ops.TITLE_MATCH_MIN_COVERAGE
    assert not resolver_context_ops.title_consistent(title, matched)
    assert pick([candidate], title=title) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("cached", [False, True])
async def test_resolver_rejects_different_text_before_creation(monkeypatch: pytest.MonkeyPatch, store: MemoryStore, cached: bool) -> None:
    from integrations.tmdb_match import tmdb_match_api

    title = "红色 蓝色 黄色 绿色 紫色"
    actual = "红色 蓝色 黄色 绿色 黑色"
    created = []
    search_calls = []
    if cached:
        store.values[resolver._build_title_tmdb_cache_key(title, year=2026, prefer_media_type="movie")] = {
            "tmdb_id": 7,
            "media_type": "movie",
            "name": actual,
            "year": 2026,
        }

    async def html(subject_id: str):
        return '<meta property="og:type" content="movie"><span class="year">(2026)</span>'

    async def search(query: str, **kwargs: Any):
        search_calls.append(query)
        return [Candidate(7, "movie", actual, 2026)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    ok, reason = await resolver.resolve_and_subscribe("1", title_hint=title)
    assert ok is False
    assert created == []
    assert reason == ("title_mismatch" if cached else "no_imdb_no_title_match")
    assert bool(search_calls) is not cached


@pytest.mark.asyncio
@pytest.mark.parametrize("with_hints", [False, True])
async def test_trusted_movie_identity_reaches_title_matching_without_implicit_imdb_request(
    monkeypatch: pytest.MonkeyPatch, store: MemoryStore, with_hints: bool
) -> None:
    from douban_hotlist.request_control import DoubanFetchError
    from integrations.tmdb_match import tmdb_match_api

    if not with_hints:
        store.values["hotlist:meta:1"] = {"year": 2026, "media_type_hint": "movie"}
    requests, searched, created = [], [], []

    async def html(subject_id: str):
        requests.append(subject_id)
        raise DoubanFetchError("challenge")

    async def search(query: str, **kwargs: Any):
        searched.append((query, kwargs.get("year")))
        return [Candidate(1, "movie", "Unseen Orchid", 2026)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    hints = {"year_hint": 2026, "media_type_hint": "movie"} if with_hints else {}
    assert await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid", **hints) == (True, "ok")
    assert requests == []
    assert searched == [("Unseen Orchid", 2026)]
    assert [(row["media_type"], row["tmdb_id"], row["year"]) for row in created] == [("movie", 1, 2026)]


@pytest.mark.asyncio
async def test_untrusted_missing_identity_still_propagates_detail_challenge(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from douban_hotlist.request_control import DoubanFetchError

    async def html(subject_id: str):
        raise DoubanFetchError("challenge")

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    with pytest.raises(DoubanFetchError, match="challenge"):
        await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid")


@pytest.mark.asyncio
async def test_trusted_type_hint_cannot_override_explicit_media_preference(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []

    async def search(query: str, **kwargs: Any):
        return [Candidate(1, "tv", "Unseen Orchid", 2026)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    ok, reason = await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid", year_hint=2026, media_type_hint="tv", prefer_media_type="movie")
    assert ok is False
    assert "media_type" in reason
    assert created == []


@pytest.mark.asyncio
async def test_trusted_movie_hint_preserves_season_conflict_reason(store: MemoryStore) -> None:
    assert await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid Season 2", year_hint=2026, media_type_hint="movie") == (
        False,
        "media_type_season_conflict",
    )


@pytest.mark.asyncio
async def test_trusted_later_season_keeps_series_identity_and_subscription_year(monkeypatch: pytest.MonkeyPatch, store: MemoryStore) -> None:
    from integrations.tmdb_match import tmdb_match_api

    searched, created = [], []

    async def html(subject_id: str):
        raise AssertionError("trusted explicit season does not require subject detail")

    async def search(query: str, **kwargs: Any):
        searched.append(kwargs.get("year"))
        return [Candidate(1, "tv", "Unseen Orchid", 2022)]

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    assert await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid Season 2", year_hint=2026, media_type_hint="tv") == (True, "ok")
    assert searched == [None]
    assert [(row["media_type"], row["tmdb_id"], row["season"], row["year"]) for row in created] == [("tv", 1, 2, 2026)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "candidates",
    [
        [Candidate(1, "tv", "Unseen Orchid", 2026)],
        [Candidate(1, "movie", "Unseen Orchid", 2012)],
        [Candidate(1, "movie", "Unseen Orchid", 2026), Candidate(2, "movie", "Unseen Orchid", 2026)],
    ],
)
async def test_trusted_list_hints_keep_strict_tmdb_matching(monkeypatch: pytest.MonkeyPatch, store: MemoryStore, candidates: list[Candidate]) -> None:
    from integrations.tmdb_match import tmdb_match_api

    created = []

    async def html(subject_id: str):
        raise AssertionError("unnecessary subject request")

    async def search(query: str, **kwargs: Any):
        return candidates

    async def create(**kwargs: Any):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(tmdb_match_api, "search_candidates_multi_via_tmdb", search)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    ok, _ = await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid", year_hint=2026, media_type_hint="movie")
    assert ok is False
    assert created == []
