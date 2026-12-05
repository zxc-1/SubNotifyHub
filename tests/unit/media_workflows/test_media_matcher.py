from types import SimpleNamespace

import pytest

from domain.media_workflows.errors import MediaWorkflowError


@pytest.mark.asyncio
async def test_alias_year_and_season_evidence_disambiguate_homonyms():
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.parser import parse_media_name

    async def search(media_type, title, year):
        return [
            {"id": 20, "name": "Localized", "first_air_date": "2010-02-09"},
            {"id": 21, "name": "Alternate", "first_air_date": "2024-05-01"},
        ]

    async def details(media_type, identifier):
        return {
            "id": identifier,
            "name": "Localized" if identifier == 20 else "Alternate",
            "first_air_date": "2010-02-09" if identifier == 20 else "2024-05-01",
            "aliases": ["Local Alias"],
            "seasons": [{"season_number": 0, "episode_count": 4}],
        }

    result = await MediaMatcher(SimpleNamespace(search=search, details=details)).resolve(parse_media_name("Local.Alias.2024.S00E01E02.mkv"))
    assert result.decision == "auto"
    assert result.canonical["tmdb_id"] == 21
    assert [(item.season, item.episode) for item in result.evidence.episodes] == [(0, 1), (0, 2)]
    assert "TMDB_ALIAS" in result.evidence.reasons
    assert "SEASON_CAPACITY_COMPATIBLE" in result.evidence.reasons


@pytest.mark.asyncio
async def test_tmdb_failure_remains_visible_pending_manual_review():
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.parser import parse_media_name

    async def search(*args):
        raise MediaWorkflowError("UPSTREAM_ERROR", "fixture timeout")

    result = await MediaMatcher(SimpleNamespace(search=search)).resolve(parse_media_name("Local.Alias.2024.S00E01.mkv"))
    assert result.decision == "review"
    assert result.evidence.episodes == ()
    assert "TMDB_UNAVAILABLE" in result.evidence.reasons


@pytest.mark.asyncio
async def test_bilingual_query_and_year_fallback_still_require_full_identity_evidence():
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.parser import parse_media_name

    calls = []

    async def search(media_type, title, year):
        calls.append((media_type, title, year))
        if media_type == "tv" and title == "Example Show" and year is None:
            return [{"id": 21, "name": "Example Show", "first_air_date": "2020-05-01"}]
        return []

    async def details(media_type, identifier):
        return {
            "id": identifier,
            "name": "Example Show",
            "first_air_date": "2020-05-01",
            "aliases": ["示例剧 Example Show"],
            "seasons": [{"season_number": 2, "air_date": "2024-05-01", "episode_count": 12}],
        }

    result = await MediaMatcher(SimpleNamespace(search=search, details=details)).resolve(parse_media_name("示例剧.Example.Show.2024.S02E01.mkv"))
    assert result.decision == "auto"
    assert result.canonical["tmdb_id"] == 21
    assert ("tv", "Example Show", None) in calls
    assert len(calls) <= 12


@pytest.mark.asyncio
async def test_parent_title_is_additional_evidence_and_homonyms_remain_ambiguous():
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.parser import parse_media_name

    async def search(media_type, title, year):
        return [{"id": 21, "name": "Example Show"}, {"id": 22, "name": "Example Show"}] if title == "Example Show" else []

    async def details(media_type, identifier):
        return {"id": identifier, "name": "Example Show", "seasons": [{"season_number": 1, "episode_count": 12}]}

    result = await MediaMatcher(SimpleNamespace(search=search, details=details)).resolve(parse_media_name("ReleaseGroup.S01E01.mkv"), titles=("Example Show",))
    assert result.decision == "review"
    assert {row["tmdb_id"] for row in result.candidates} == {21, 22}
    assert "TMDB_AMBIGUOUS" in result.evidence.reasons


@pytest.mark.asyncio
async def test_shared_recognition_consumes_message_hints_and_keeps_identity_conflicts():
    from services.media_workflows.config import MatchConfig
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.recognition import recognize_entries

    async def details(media_type, identifier):
        return {"id": identifier, "name": "Example", "first_air_date": "2024-01-01", "seasons": [{"season_number": 0, "episode_count": 2}]}

    matcher = MediaMatcher(SimpleNamespace(details=details))
    good = {"entry_key": "one", "kind": "video", "name": "E01.mkv", "relative_path": "E01.mkv"}
    await recognize_entries([good], matcher, MatchConfig(), recognition={"tmdb_id": 21, "season": 0, "media_type": "tv", "hint_text": "Example"})
    assert (good["tmdb_id"], good["decision"]) == (21, "auto")
    assert good["episodes"] == [{"media_type": "tv", "tmdb_id": 21, "season": 0, "episode": 1}]
    wrong = {"entry_key": "two", "kind": "video", "name": "Example.{tmdb-22}.S00E01.mkv", "relative_path": "Example.{tmdb-22}.S00E01.mkv"}
    await recognize_entries([wrong], matcher, MatchConfig(), recognition={"tmdb_id": 21, "season": 0, "media_type": "tv"})
    assert wrong["decision"] == "review" and wrong["tmdb_id"] is None
    assert "TMDB_ID_CONFLICT" in wrong["reasons"]


@pytest.mark.asyncio
async def test_directory_title_cannot_override_a_different_named_movie():
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.parser import parse_media_name

    async def search(media_type, title, year):
        return [{"id": 21, "title": "Known Film", "release_date": "2024-01-01"}] if media_type == "movie" and title == "Known Film" else []

    async def details(media_type, identifier):
        return {"id": 21, "title": "Known Film", "release_date": "2024-01-01"}

    result = await MediaMatcher(SimpleNamespace(search=search, details=details)).resolve(parse_media_name("Different.Film.2024.mkv"), titles=("Known Film",))
    assert result.decision == "review"
    assert "TITLE_EVIDENCE_CONFLICT" in result.evidence.reasons


@pytest.mark.asyncio
async def test_explicit_identity_does_not_override_known_season_capacity():
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.parser import parse_media_name

    async def details(media_type, identifier):
        return {"id": identifier, "name": "Show", "seasons": [{"season_number": 1, "episode_count": 6}]}

    result = await MediaMatcher(SimpleNamespace(details=details)).resolve(parse_media_name("Show.{tmdb-21}.S01E12.mkv"))
    assert result.decision == "review" and "SEASON_CAPACITY_CONFLICT" in result.evidence.reasons


@pytest.mark.asyncio
async def test_message_identity_is_not_stamped_on_distinct_works_and_season_conflicts_are_visible():
    from services.media_workflows.config import MatchConfig
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.library.recognition import recognize_entries

    async def search(media_type, title, year):
        return [{"id": 1 if title == "One" else 2, "name": title}]

    async def details(media_type, identifier):
        return {"id": identifier, "name": "One" if identifier == 1 else "Two", "seasons": [{"season_number": 2, "episode_count": 4}]}

    matcher = MediaMatcher(SimpleNamespace(search=search, details=details))
    entries = [{"entry_key": title, "kind": "video", "name": f"{title}.S02E01.mkv", "relative_path": f"{title}.S02E01.mkv"} for title in ("One", "Two")]
    await recognize_entries(entries, matcher, MatchConfig(), recognition={"tmdb_id": 1, "season": 2, "media_type": "tv"})
    assert [entry["tmdb_id"] for entry in entries] == [1, 2]
    await recognize_entries(entries[:1], matcher, MatchConfig(), recognition={"tmdb_id": 1, "season": 1, "media_type": "tv"})
    assert entries[0]["decision"] == "review" and entries[0]["reasons"] == ["SEASON_HINT_CONFLICT"]


def test_recognition_hints_strip_share_credentials_and_reject_conflicting_types():
    from services.media_workflows.library.recognition import recognition_hints

    hints = recognition_hints(hint_text="Example https://115.com/s/fixture?password=private 提取码:private https://www.themoviedb.org/tv/21")
    assert hints == {"hint_text": "Example", "tmdb_id": 21, "media_type": "tv"}
    with pytest.raises(MediaWorkflowError, match="冲突"):
        recognition_hints(media_type="movie", hint_text="https://www.themoviedb.org/tv/21")
