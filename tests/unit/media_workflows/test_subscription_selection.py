import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import EpisodeKey


def test_explicit_specials_are_kept_and_deduplicated():
    from services.media_workflows.subscriptions.selection import normalize_selection

    assert normalize_selection("tv", {"mode": "explicit", "seasons": [1, 0, 1], "include_specials": False}) == {
        "mode": "explicit",
        "seasons": [0, 1],
        "include_specials": True,
    }


def test_ranges_are_inclusive_and_exclusions_win():
    from services.media_workflows.search.selector import episode_allowed
    from services.media_workflows.subscriptions.selection import normalize_selection

    selection = normalize_selection(
        "tv",
        {
            "mode": "explicit",
            "seasons": [1],
            "episode_ranges": {
                "1": {"min_episode": 3, "max_episode": 6, "exclude_episodes": [5, 5]},
            },
        },
    )
    assert [episode for episode in range(1, 9) if episode_allowed(EpisodeKey("tv", 99, 1, episode), selection)] == [3, 4, 6]


@pytest.mark.parametrize(
    "media_type,selection",
    [
        ("tv", {"mode": "explicit", "seasons": []}),
        ("tv", {"mode": "explicit", "seasons": [1], "episode_ranges": {"2": {}}}),
        ("tv", {"mode": "all", "episode_ranges": {"0": {"max_episode": 2, "min_episode": 3}}}),
        ("tv", {"mode": "explicit", "seasons": [True]}),
        ("movie", {"episode_ranges": {"1": {"min_episode": 2}}}),
    ],
)
def test_selection_rejects_invalid_scope(media_type, selection):
    from services.media_workflows.subscriptions.selection import normalize_selection

    with pytest.raises(MediaWorkflowError) as error:
        normalize_selection(media_type, selection)
    assert error.value.code == "VALIDATION_ERROR"
