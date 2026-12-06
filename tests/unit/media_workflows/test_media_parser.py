import pytest


@pytest.mark.parametrize(
    ("name", "parents", "title", "year", "unmapped"),
    [
        ("Apollo.13.1995.1080p.mkv", (), "Apollo 13", 1995, False),
        ("Apollo.13.1995.1080p.WEB-DL.DDP5.1.mkv", (), "Apollo 13", 1995, False),
        ("1917.2019.BluRay.H.264.DTS-HD.MA.5.1.mkv", (), "1917", 2019, False),
        ("1917.2019.1080p.mkv", (), "1917", 2019, False),
        ("2001.A.Space.Odyssey.1968.2160p.mkv", (), "2001 A Space Odyssey", 1968, False),
        ("E01.mkv", ("1917 (2019)", "Season 1"), "1917", 2019, False),
        ("1917.1080p.mkv", (), "1917", None, False),
        ("Sintel.2010.2048.stereo.mp4", (), "Sintel", 2010, False),
        ("E01.mkv", ("Sintel-2048-stereo", "Season 1"), "Sintel", None, False),
        ("Film.1920.stereo.mp4", (), "Film", 1920, False),
        ("Film (2048).mp4", (), "Film", 2048, False),
        ("2048.mp4", (), "2048", None, False),
        ("Example.12.1080p.mkv", (), "Example 12", None, True),
        ("Example.2018.12.1080p.mkv", (), "Example", 2018, True),
        ("Example.2018.DTS-HD.MA.5.1.12.mkv", (), "Example", 2018, True),
        ("Film.2026.1080p.H264.2.0.mkv", (), "Film", 2026, False),
        ("Film.2026.2160p.DV.WEB-DL.H265(1).mkv", (), "Film", 2026, False),
        ("Film.2026.H264.2.0(2).mkv", (), "Film", 2026, False),
        ("Film.2026.DTS-HD.MA.5.1 (1).mkv", (), "Film", 2026, False),
        ("Film.2026.H265（1）.mkv", (), "Film", 2026, False),
        ("Example.2018.H264.2.0.12.mkv", (), "Example", 2018, True),
        ("Example.2018.H264.5.4.mkv", (), "Example", 2018, True),
        ("Example.2018.(12).mkv", (), "Example", 2018, True),
        ("Example.H265(1).mkv", (), "Example", None, True),
        ("Example.2018.E01.H265(1).mkv", (), "Example", 2018, True),
        ("Example.2018.H265(1).12.mkv", (), "Example", 2018, True),
    ],
)
def test_numeric_movie_titles_and_unmapped_absolute_episodes(name, parents, title, year, unmapped):
    from services.media_workflows.library.parser import has_unmapped_episode, parse_media_name

    parsed = parse_media_name(name, parents)
    assert (parsed.title, parsed.year, has_unmapped_episode(name, parsed)) == (title, year, unmapped)


@pytest.mark.parametrize("soundtrack", ["stereo", "surround", "stereo_512kb"])
def test_width_and_soundtrack_suffix_preserves_movie_identity_evidence(soundtrack):
    from domain.media_workflows.search import SearchQuery
    from services.media_workflows.search.normalizer import build_media_evidence

    query = SearchQuery("movie", 45745, "Sintel", None, 2010, (), (), (), (), (), ("magnet",), False)
    name = f"sintel-2048-{soundtrack}.mp4"

    bare = build_media_evidence(name, query, None, None)
    assert (bare.title, bare.year, bare.episodes, bare.quality) == ("sintel", None, (), {})

    dated = build_media_evidence(name, query, None, None, parent_names=("Sintel (2010)",))
    assert dated.year == 2010 and [episode.tmdb_id for episode in dated.episodes] == [query.tmdb_id]
    conflict = build_media_evidence(name, query, None, None, parent_names=("Sintel (2011)",))
    assert conflict.year == 2011 and conflict.episodes == ()


@pytest.mark.parametrize(
    ("name", "parents", "episodes"),
    [
        ("Example.S00E01-E02.1080p.mkv", (), ((0, 1), (0, 2))),
        ("Example.S02E03E04.S03E01.mkv", (), ((2, 3), (2, 4), (3, 1))),
        ("Example.E01E02.2160p.mkv", ("Example", "Season 2"), ((2, 1), (2, 2))),
        ("Example.2026-11-28.mkv", (), ()),
        ("Example.12.1080p.mkv", (), ()),
    ],
)
def test_episodes_are_mapped_only_with_explicit_season_evidence(name, parents, episodes):
    from services.media_workflows.library.parser import parse_media_name

    assert parse_media_name(name, parents).season_episodes == episodes


@pytest.mark.parametrize(
    ("name", "parents", "episodes", "resolution"),
    [
        ("仙逆(2023)-S01E156-4K.WEB-DL.HEVC.DDP.HHWEB.mkv", (), ((1, 156),), "2160p"),
        ("大主宰(2023)-S01E92-4K.WEB-DL.HEVC.DDP5.1.HDR10.mkv", (), ((1, 92),), "2160p"),
        ("Show.S01E01-4K.mkv", (), ((1, 1),), "2160p"),
        ("Show.S01E01-1080p.mkv", (), ((1, 1),), "1080p"),
        ("Show.S01E03-04-8K.mkv", (), ((1, 3), (1, 4)), "4320p"),
        ("Show.S01E03-E04-8K.mkv", (), ((1, 3), (1, 4)), "4320p"),
        ("Show.S01E01-03E05-4K.mkv", (), ((1, 1), (1, 2), (1, 3), (1, 5)), "2160p"),
        ("Show.E01-4K.mkv", ("Season 2",), ((2, 1),), "2160p"),
        ("Show.S01E04-01.1080p.mkv", (), (), "1080p"),
    ],
)
def test_resolution_suffix_does_not_extend_an_episode_range(name, parents, episodes, resolution):
    from services.media_workflows.library.parser import parse_media_name

    parsed = parse_media_name(name, parents)
    assert parsed.season_episodes == episodes
    assert parsed.quality["resolution"] == resolution


@pytest.mark.parametrize("label", ["HDR Vivid", "HDR.Vivid", "HDRVivid"])
def test_hdr_vivid_remains_distinct_from_generic_hdr(label):
    from services.media_workflows.library.parser import parse_media_name

    parsed = parse_media_name(f"Show.2025.2160p.{label}.H265.mkv")
    assert parsed.title == "Show" and parsed.year == 2025
    assert parsed.quality == {"resolution": "2160p", "hdr": "hdr_vivid", "video_codec": "hevc"}


def test_filename_quality_and_parent_tmdb_marker_stay_separate():
    from services.media_workflows.library.parser import parse_media_name

    parsed = parse_media_name("E01.4K.DV.HEVC.zh-Hans.mkv", ("Example (2024) [tmdb-488]", "Season 0"))
    assert parsed.title == "Example"
    assert parsed.year == 2024
    assert parsed.explicit_tmdb_id == 488
    assert parsed.season_episodes == ((0, 1),)
    assert parsed.quality == {"resolution": "2160p", "hdr": "dolby_vision", "video_codec": "hevc"}


@pytest.mark.parametrize(
    ("tags", "source", "audio"),
    [
        ("Blu-ray.REMUX.TrueHD.7.1.Atmos", "remux", "atmos"),
        ("WEB-DL.DTS-HD.MA.5.1", "web-dl", "dts-hd"),
        ("WEBRip.DDP5.1", "webrip", "eac3"),
        ("HDTV.AAC2.0", "hdtv", "aac"),
    ],
)
def test_release_and_audio_tags_preserve_media_identity(tags, source, audio):
    from services.media_workflows.library.parser import parse_media_name

    parsed = parse_media_name(f"Cam.2018.{tags}.mkv")
    assert (parsed.title, parsed.year) == ("Cam", 2018)
    assert parsed.quality == {"release_source": source, "audio_codec": audio}


def test_title_words_and_channel_count_alone_supply_no_codec_or_release():
    from services.media_workflows.library.parser import parse_media_name

    parsed = parse_media_name("Cam.2018.5.1.mkv")
    assert (parsed.title, parsed.year, parsed.quality) == ("Cam", 2018, {})


def test_format_evidence_on_either_side_of_resolution_preserves_the_title():
    from services.media_workflows.library.parser import parse_media_name

    parsed = parse_media_name("Film.DTS-HD.1080p.Blu-Ray.REMUX.mkv")
    assert parsed.title == "Film"
    assert parsed.quality == {"resolution": "1080p", "release_source": "remux", "audio_codec": "dts-hd"}
    title = parse_media_name("Dolby.Atmos.2024.1080p.mkv")
    assert title.title == "Dolby Atmos" and title.quality == {"resolution": "1080p"}


@pytest.mark.parametrize(
    ("name", "parents", "episodes"),
    [
        ("仙逆 第02集 4K.mkv", ("仙逆 (2023)", "Season 1"), ((1, 2),)),
        ("仙逆第十二集.mp4", ("Season 1",), ((1, 12),)),
        ("仙逆 第01-03集.mkv", ("第1季",), ((1, 1), (1, 2), (1, 3))),
        ("葬送的芙莉莲 第05话.mkv", ("Season 1",), ((1, 5),)),
        ("葬送的芙莉蓮 第05話.mkv", ("Season 1",), ((1, 5),)),
        ("Show.EP03.1080p.WEB-DL.mkv", ("Season 2",), ((2, 3),)),
        ("Show Ep.03-05 2160p.mkv", ("Season 1",), ((1, 3), (1, 4), (1, 5))),
        ("Show Episode 7.mkv", ("Season 1",), ((1, 7),)),
        ("[ANi] Show - 05 [1080P][Baha][WEB-DL][AAC AVC][CHT].mp4", ("Season 1",), ((1, 5),)),
        ("[Group] Show - 05v2 [1080p].mkv", ("Season 1",), ((1, 5),)),
        ("[Nekomoe kissaten][Show][05][1080p][JPSC].mp4", ("Season 1",), ((1, 5),)),
        ("Show【05】.mp4", ("Season 1",), ((1, 5),)),
        ("Show S2 - 05.mkv", (), ((2, 5),)),
        ("Show 第二季 第05集.mkv", (), ((2, 5),)),
        ("[Group] Show Season 3 - 12 [1080p].mkv", (), ((3, 12),)),
        ("Show 第二季 E05.mkv", (), ((2, 5),)),
    ],
)
def test_episode_markers_other_than_sxxexx_count_with_a_season_from_the_name_or_folder(name, parents, episodes):
    from services.media_workflows.library.parser import has_unmapped_episode, parse_media_name

    parsed = parse_media_name(name, parents)
    assert parsed.season_episodes == episodes
    assert not has_unmapped_episode(name, parsed)


@pytest.mark.parametrize(
    "name",
    [
        "Show - 2024 [1080p].mkv",
        "Show - 1080p.mkv",
        "Show - 4K.mkv",
        "Show - 720 [x264].mkv",
        "Show - 5.1 Surround.mkv",
        "Show - 10bit.mkv",
        "Show - 05.5.mkv",
        "Show [2024] [1080p].mkv",
        "Show [720].mkv",
        "Show [01-12].mkv",
        "Show EP2024.mkv",
        "Sleep 03.mkv",
    ],
)
def test_years_resolutions_codecs_and_ranges_are_not_episode_markers(name):
    from services.media_workflows.library.parser import parse_media_name

    assert parse_media_name(name, ("Season 1",)).season_episodes == ()


@pytest.mark.parametrize("name", ["Show - 05 [1080p].mkv", "Show 第02集.mkv", "Show.EP03.mkv", "Show [05].mkv"])
def test_an_episode_marker_without_any_season_stays_unresolved(name):
    from services.media_workflows.library.parser import has_unmapped_episode, parse_media_name

    parsed = parse_media_name(name, ("Show (2024)",))
    assert parsed.season_episodes == () and has_unmapped_episode(name, parsed)


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("[ANi] Show - 05 [1080P].mp4", "Show"),
        ("[Nekomoe kissaten][Show][05][1080p].mp4", "Show"),
        ("[字幕组] 葬送的芙莉莲 第05话.mkv", "葬送的芙莉莲"),
        ("【合集】仙逆 第02集 4K.mkv", "仙逆"),
        ("[Show] S01E01.mkv", "Show"),
        ("Show 第二季 第05集.mkv", "Show"),
    ],
)
def test_release_groups_before_the_title_and_episode_markers_stay_out_of_the_title(name, title):
    from services.media_workflows.library.parser import parse_media_name

    assert parse_media_name(name, ("Season 1",)).title == title
