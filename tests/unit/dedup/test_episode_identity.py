from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.dedup.core.episode_identity import EpisodeIdentity, episode_group_key, parse_episode_identity


@pytest.mark.parametrize(
    ("path", "season", "episode"),
    [
        ("/tv/Show/Season 1/Show.S01E02.1080p.mkv", 1, 2),
        ("/tv/Show/Show.s1e2.mkv", 1, 2),
        ("/tv/Show/Show_S01_E02_1080p.mkv", 1, 2),
        ("/tv/Show/Show S01 E02.mkv", 1, 2),
        ("/tv/Show/Show.S00E05.mkv", 0, 5),
        ("/tv/Show/Season 2/Show.EP03.1080p.mkv", 2, 3),
        ("/tv/Show/Show.S02.EP03.mkv", 2, 3),
        ("/tv/Show/S03/Show.E04.mkv", 3, 4),
        ("/tv/庆余年/Season 1/庆余年 第01集.2160p.mkv", 1, 1),
        ("/tv/庆余年/第二季/庆余年 第01集.mkv", 2, 1),
        ("/tv/庆余年/庆余年 第2季 第03集.mkv", 2, 3),
        ("/tv/庆余年/庆余年 第十二集.mkv", None, 12),
        ("/tv/海贼王/海贼王 第1080话.mkv", None, 1080),
        ("/tv/海贼王/海贼王 第 7 話.mkv", None, 7),
        ("/tv/综艺/综艺 第12期.mp4", None, 12),
        ("/tv/Show/Show.EP 05.mkv", None, 5),
    ],
)
def test_parse_episode_identity_reads_season_and_episode(path: str, season: int | None, episode: int) -> None:
    identity = parse_episode_identity(path)

    assert identity is not None
    assert identity.season == season
    assert identity.episode == episode


@pytest.mark.parametrize(
    "path",
    [
        "/movies/沙丘2 (2024) {tmdb-693134}/Dune.Part.Two.2024.2160p.REMUX.mkv",
        "/movies/WALL-E (2008)/WALL-E.2008.2160p.mkv",
        "/movies/Star Wars Episode IV (1977)/Star.Wars.Episode.IV.1977.1080p.mkv",
        "/movies/Mission.Impossible.2023.2160p.DDP5.1.Atmos.H.265-FLUX.mkv",
        "/movies/Series 7 The Contenders (2001)/Series.7.2001.mkv",
        "/movies/Season of the Witch (2011)/Season.of.the.Witch.2011.1080p.mkv",
        "/movies/第一滴血 (1982)/第一滴血.1982.1080p.mkv",
        "/movies/集结号 (2007)/集结号.2007.1080p.mkv",
        "/movies/Demo [E3A1B2C4].mkv",
        "/av/SSIS-123/SSIS-123.mp4",
        "",
    ],
)
def test_parse_episode_identity_ignores_movies(path: str) -> None:
    assert parse_episode_identity(path) is None


def test_parse_episode_identity_reads_mediahelp_file_name() -> None:
    url = "https://mh.example.de/shareVideoPlayUrl?shareCode=x&fileId=1&fileName=%E5%BA%86%E4%BD%99%E5%B9%B4%20%E7%AC%AC03%E9%9B%86.mkv"

    identity = parse_episode_identity(url)

    assert identity is not None
    assert identity.episode == 3


def test_parse_episode_identity_falls_back_to_name() -> None:
    identity = parse_episode_identity("https://media.example/play?fileId=42", "Show.S01E07.mkv")

    assert identity is not None
    assert (identity.season, identity.episode) == (1, 7)


def test_parse_episode_identity_reads_episode_from_folder_when_file_name_has_none() -> None:
    identity = parse_episode_identity("/tv/Show/Season 1/Show.S01E02 - Pilot/video.mkv")

    assert identity is not None
    assert (identity.season, identity.episode) == (1, 2)


def _key(path: str) -> str:
    identity = parse_episode_identity(path)
    return identity.group_key if identity is not None else ""


def test_group_key_matches_across_naming_styles_when_season_is_known() -> None:
    assert _key("/tv/Show/Season 1/Show.S01E02.mkv") == _key("/tv/Show/Season 1/Show 第02集.mkv") != ""


def test_group_key_scopes_unknown_season_by_directory() -> None:
    first = _key("/tv/Show/第一部/Show 第01集.mkv")
    second = _key("/tv/Show/第二部/Show 第01集.mkv")
    same_folder = _key("/cloud/Show/第一部/Show 第01集.2160p.mkv")

    assert first and second
    assert first != second
    assert first == same_folder


def test_group_key_is_empty_without_episode() -> None:
    file = SimpleNamespace(path="/movies/Dune (2021)/Dune.2021.2160p.mkv", name="Dune.2021.2160p.mkv", provenance=None)

    assert episode_group_key(file) == ""


def test_group_key_prefers_strm_path_from_provenance() -> None:
    file = SimpleNamespace(
        path="https://media.example/play?fileId=1",
        name="https://media.example/play?fileId=1",
        provenance={"strm_path": "/media/Show/Season 2/Show 第01集.mkv.strm"},
    )

    assert episode_group_key(file) == _key("/media/Show/Season 2/Show.S02E01.mkv") != ""


@pytest.mark.parametrize(
    ("left", "right", "differs"),
    [
        (EpisodeIdentity(episode=2, season=1), EpisodeIdentity(episode=3, season=1), True),
        (EpisodeIdentity(episode=1, season=1), EpisodeIdentity(episode=1, season=2), True),
        (EpisodeIdentity(episode=2), EpisodeIdentity(episode=3), True),
        (EpisodeIdentity(episode=2, season=1), EpisodeIdentity(episode=2, season=1), False),
        # 一边季号不明：只按集号比较，不能断定不是同一集
        (EpisodeIdentity(episode=2, season=1), EpisodeIdentity(episode=2, scope="庆余年"), False),
        (EpisodeIdentity(episode=2, scope="第一部"), EpisodeIdentity(episode=2, scope="第二部"), False),
    ],
)
def test_differs_from_only_when_provably_another_episode(left: EpisodeIdentity, right: EpisodeIdentity, differs: bool) -> None:
    assert left.differs_from(right) is differs
    assert right.differs_from(left) is differs
