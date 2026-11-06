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
        # 多集合一文件和单集不是同一份内容
        (EpisodeIdentity(episode=1, last_episode=2, season=1), EpisodeIdentity(episode=1, season=1), True),
        (EpisodeIdentity(episode=1, last_episode=2, season=1), EpisodeIdentity(episode=1, last_episode=3, season=1), True),
        (EpisodeIdentity(episode=1, last_episode=2, season=1), EpisodeIdentity(episode=1, last_episode=2, season=1), False),
        # 上下集、整期和半期都不是同一份内容
        (EpisodeIdentity(episode=3, part="上"), EpisodeIdentity(episode=3, part="下"), True),
        (EpisodeIdentity(episode=3, part="上"), EpisodeIdentity(episode=3), True),
        (EpisodeIdentity(episode=3, part="上"), EpisodeIdentity(episode=3, part="上", scope="综艺"), False),
        # 按日期编号：日期不同就是另一期；一边只有日期、一边只有集号时无法断定
        (EpisodeIdentity(air_date="2024-05-03"), EpisodeIdentity(air_date="2024-05-10"), True),
        (EpisodeIdentity(air_date="2024-05-03"), EpisodeIdentity(air_date="2024-05-03", scope="综艺"), False),
        (EpisodeIdentity(episode=3, air_date="2024-05-03"), EpisodeIdentity(episode=3, air_date="2024-05-04"), True),
        (EpisodeIdentity(air_date="2024-05-03"), EpisodeIdentity(episode=3), False),
        (EpisodeIdentity(air_date="2024-05-03", season=1), EpisodeIdentity(episode=3, season=2), True),
        # 花絮、SP 这类附加内容和正片不是同一份内容
        (EpisodeIdentity(episode=1, variant="sp"), EpisodeIdentity(episode=1), True),
        (EpisodeIdentity(air_date="2024-05-03", variant="花絮"), EpisodeIdentity(air_date="2024-05-03"), True),
        (EpisodeIdentity(episode=1, variant="花絮"), EpisodeIdentity(episode=1, variant="花絮", scope="综艺"), False),
    ],
)
def test_differs_from_only_when_provably_another_episode(left: EpisodeIdentity, right: EpisodeIdentity, differs: bool) -> None:
    assert left.differs_from(right) is differs
    assert right.differs_from(left) is differs


# ---- 裸数字集号：字幕组「- 01」「[01]」，以及季目录里的「01.mp4」「剧名 01.mkv」 ----


@pytest.mark.parametrize(
    ("path", "season", "episode"),
    [
        ("/anime/葬送的芙莉莲/[Nekomoe kissaten] 葬送的芙莉莲 - 01 [1080p][CHS].mp4", None, 1),
        ("/anime/Frieren/[SubsPlease] Sousou no Frieren - 28 (1080p) [A1B2C3D4].mkv", None, 28),
        ("/anime/Frieren/Sousou no Frieren - 01v2.mkv", None, 1),
        ("/anime/Frieren/[Group] Frieren - 12 END [1080p].mkv", None, 12),
        # 分辨率都带 p；方括号里的裸 1080 是集号
        ("/anime/海贼王/[Skytree][海贼王][1080][GB][1080P].mp4", None, 1080),
        ("/anime/芙莉莲/[桜都字幕组][葬送的芙莉莲][01][1080P][简体内嵌].mp4", None, 1),
        ("/anime/芙莉莲/【喵萌奶茶屋】★10月新番★[葬送的芙莉莲][05][1080p].mp4", None, 5),
        ("/anime/Frieren/[Lilith-Raws] Sousou no Frieren [01][Baha][WEB-DL][1080p].mp4", None, 1),
        ("/anime/芙莉莲/[Group] 葬送的芙莉莲 S2 - 03 [1080p].mkv", 2, 3),
        ("/tv/Show/Season 1/01.mp4", 1, 1),
        ("/tv/Show/Season 1/Show 01.mkv", 1, 1),
        ("/tv/Show/Season 1/Show.01.1080p.WEB-DL.H.264.AAC2.0.mkv", 1, 1),
        ("/tv/Show/Season 2/Show 12 1080p 10bit 60fps DDP5.1.mkv", 2, 12),
        ("/tv/Show/Season 1/Show 01v2.mkv", 1, 1),
        ("/tv/Show/S01/Show.2019.03.mkv", 1, 3),
        ("/tv/庆余年/第二季/庆余年 03.mkv", 2, 3),
        ("/tv/庆余年/第二季/庆余年03.mp4", 2, 3),
        ("/tv/庆余年/庆余年 第二季/庆余年 03 4K.mp4", 2, 3),
        ("/tv/Show/Specials/01.mkv", 0, 1),
        # 剧名本身是数字：去掉剧名再数
        ("/tv/24/Season 3/24 05.mkv", 3, 5),
        ("/tv/1883 (2021)/Season 1/1883 03.mkv", 1, 3),
        ("/tv/Show 2 (2020)/Season 1/Show 2 01.mkv", 1, 1),
    ],
)
def test_parse_episode_identity_reads_bare_episode_numbers(path: str, season: int | None, episode: int) -> None:
    identity = parse_episode_identity(path)

    assert identity is not None
    assert (identity.season, identity.episode) == (season, episode)


@pytest.mark.parametrize(
    "path",
    [
        # 电影名里的数字、年份、分辨率 / 编码 / 码率 / 帧率 / 声道都不是集号
        "/movies/Toy Story 3 (2010)/Toy Story 3 (2010).mkv",
        "/movies/1917 (2019)/1917.2019.2160p.mkv",
        "/movies/2012 (2009)/2012.mkv",
        "/movies/Blade Runner 2049 (2017)/Blade Runner - 2049.mkv",
        "/movies/Ocean's 11 (2001)/Ocean's 11.mkv",
        "/movies/Avengers - 4.mkv",
        "/movies/生化危机6 (2016)/生化危机6：终章.mkv",
        "/movies/复仇者联盟4/复仇者联盟4 终局之战 1080p.mkv",
        "/movies/Dune (2021)/Dune [2021] [1080p] [x264].mkv",
        "/movies/Dune (2021)/Dune.2021.1080p.10bit.60fps.DDP5.1.mkv",
        "/movies/Dune (2021)/[Group] Dune - 2021 [1080p].mkv",
        "/movies/Dune (2021)/Dune - 1080p.mkv",
        "/movies/Dune (2021)/Dune - x264.mkv",
        "/movies/Movie (2019)/01.mp4",
        "/movies/Movie (2019)/Movie 01.mkv",
        "/movies/Collection/[01] Movie.mkv",
        # 字幕组文件名里的 CRC32 校验码不是集号
        "/movies/Demo [1234E567].mkv",
    ],
)
def test_parse_episode_identity_bare_numbers_skip_movies(path: str) -> None:
    assert parse_episode_identity(path) is None


@pytest.mark.parametrize(
    "path",
    [
        # 不在季目录里（光盘分卷、花絮目录）、有两个以上候选数字、小数集号：宁可认不出
        "/tv/Show/S01/Disc 1/03.mkv",
        "/tv/Show/Extras/01.mp4",
        "/tv/Show/Season 1/Show 01 02.mkv",
        "/tv/Show/Season 1/Show 12.5.mkv",
        "/anime/Frieren/[Group] Frieren - 01 - 02 [1080p].mkv",
        "/anime/Frieren/[Group][Frieren][01][02][1080p].mkv",
    ],
)
def test_parse_episode_identity_leaves_ambiguous_bare_numbers_unrecognized(path: str) -> None:
    assert parse_episode_identity(path) is None


# ---- 花絮、SP、OVA 这类附加内容：和同号正片不同键 ----


@pytest.mark.parametrize(
    ("extra", "regular"),
    [
        ("/anime/Frieren/[Group] Frieren - SP01 [1080p].mkv", "/anime/Frieren/[Group] Frieren - 01 [1080p].mkv"),
        ("/anime/Frieren/[Group] Frieren - OVA 01 [1080p].mkv", "/anime/Frieren/[Group] Frieren - 01 [1080p].mkv"),
        ("/anime/Frieren/[Group][Frieren][OVA][01][1080p].mkv", "/anime/Frieren/[Group][Frieren][01][1080p].mkv"),
        ("/tv/快乐大本营/快乐大本营 20190504 花絮.mp4", "/tv/快乐大本营/快乐大本营 20190504.mp4"),
        ("/tv/综艺/综艺 第3期 加更.mp4", "/tv/综艺/综艺 第3期.mp4"),
        ("/tv/庆余年/庆余年 第03集 花絮.mp4", "/tv/庆余年/庆余年 第03集.mp4"),
        ("/tv/Show/Season 1/Show 01 Preview.mkv", "/tv/Show/Season 1/Show 01.mkv"),
    ],
)
def test_extras_do_not_share_key_with_regular_episode(extra: str, regular: str) -> None:
    extra_key = _key(extra)

    assert extra_key
    assert extra_key != _key(regular) != ""


def test_variant_keywords_in_show_title_or_group_tag_are_not_extras() -> None:
    # 剧名「幕后之王」、字幕组「SP-Raws」里的关键字不算花絮 / SP
    assert _key("/tv/幕后之王/Season 1/幕后之王 第01集.mkv") == _key("/tv/幕后之王/Season 1/幕后之王.S01E01.mkv") == "S01E01"
    assert _key("/anime/Frieren/[SP-Raws] Frieren - 01 [1080p].mkv") == _key("/anime/Frieren/[Group] Frieren - 01 [1080p].mkv")


def test_sxxexx_names_never_get_an_extras_label() -> None:
    # 现有 SxxExx / EP 命名的分组键不受新规则影响
    assert _key("/tv/Show/Season 1/Show.S01E01.Preview.mkv") == "S01E01"
    assert _key("/tv/Show/Season 1/Show.EP01.Interview.mkv") == "S01E01"


# ---- 按日期编号的综艺：YYYYMMDD / YYYY-MM-DD / YYYY.MM.DD / YYYY年MM月DD日 ----


@pytest.mark.parametrize(
    ("path", "air_date"),
    [
        ("/tv/快乐大本营/快乐大本营 20190504.mp4", "2019-05-04"),
        ("/tv/快乐大本营/快乐大本营.2019-05-04.1080p.mp4", "2019-05-04"),
        ("/tv/快乐大本营/快乐大本营 2019.05.04 期.mp4", "2019-05-04"),
        ("/tv/快乐大本营/快乐大本营 2019年5月4日.mp4", "2019-05-04"),
        ("/tv/快乐大本营/快乐大本营 2019.5.4.mp4", "2019-05-04"),
        ("/tv/Daily Show/The.Daily.Show.2024.05.03.1080p.WEB.mkv", "2024-05-03"),
    ],
)
def test_parse_episode_identity_reads_air_date(path: str, air_date: str) -> None:
    identity = parse_episode_identity(path)

    assert identity is not None
    assert identity.air_date == air_date
    assert identity.episode is None


@pytest.mark.parametrize(
    "path",
    [
        "/tv/快乐大本营/快乐大本营 20191304.mp4",
        "/tv/快乐大本营/快乐大本营 2019-02-31.mp4",
        "/movies/Movie (2019)/Movie.2019.1080p.mkv",
    ],
)
def test_parse_episode_identity_ignores_invalid_dates(path: str) -> None:
    assert parse_episode_identity(path) is None


def test_sxxexx_wins_over_air_date() -> None:
    identity = parse_episode_identity("/tv/Show/Show.S01E05.2019.05.04.1080p.mkv")

    assert identity is not None
    assert (identity.season, identity.episode, identity.air_date) == (1, 5, None)
    assert identity.group_key == "S01E05"


def test_episode_number_and_air_date_both_go_into_the_key() -> None:
    regular = _key("/tv/综艺/综艺 第3期 20240503.mp4")
    other_day = _key("/tv/综艺/综艺 第3期 20240504.mp4")

    assert regular and other_day
    assert regular != other_day
    assert regular == _key("/cloud/综艺/综艺.第3期.2024-05-03.1080p.mp4")


def test_air_date_episode_keeps_its_part() -> None:
    identity = parse_episode_identity("/tv/快乐大本营/快乐大本营 20190504期上.mp4")

    assert identity is not None
    assert (identity.air_date, identity.part) == ("2019-05-04", "上")
    keys = {identity.group_key, _key("/tv/快乐大本营/快乐大本营 20190504期下.mp4"), _key("/tv/快乐大本营/快乐大本营 20190504.mp4")}
    assert len(keys) == 3


def test_air_date_keys_split_by_date_and_match_across_formats() -> None:
    first = _key("/tv/快乐大本营/快乐大本营 20190504.mp4")

    assert first
    assert first != _key("/tv/快乐大本营/快乐大本营 20190511.mp4")
    assert first == _key("/cloud/快乐大本营/快乐大本营.2019-05-04.1080p.mp4")


# ---- 第N期上 / 中 / 下 ----


@pytest.mark.parametrize(
    ("path", "episode", "part"),
    [
        ("/tv/综艺/综艺 第3期上.mp4", 3, "上"),
        ("/tv/综艺/综艺 第3期下.mp4", 3, "下"),
        ("/tv/综艺/综艺 第3期中 1080p.mp4", 3, "中"),
        ("/tv/综艺/综艺 第3期(上).mp4", 3, "上"),
        ("/tv/综艺/综艺 第3期（下）.mp4", 3, "下"),
        ("/tv/综艺/综艺 第3期【上】.mp4", 3, "上"),
        ("/tv/综艺/综艺 第3期上集.mp4", 3, "上"),
        ("/tv/综艺/综艺 第三期 下半场.mp4", 3, "下"),
        ("/tv/综艺/综艺 第3期（上集）.mp4", 3, "上"),
        # 中间隔着分辨率 / 日期也认得出
        ("/tv/综艺/综艺 第3期 1080p 上.mp4", 3, "上"),
        ("/tv/综艺/综艺 第3期 20240503 下.mp4", 3, "下"),
        ("/tv/综艺/综艺 第3期.2024-05-03.(上).mp4", 3, "上"),
        # 「上海站」「中国」「下午茶」不是上下集
        ("/tv/综艺/综艺 第3期上海站.mp4", 3, ""),
        ("/tv/综艺/综艺 第3期 中国行.mp4", 3, ""),
        ("/tv/综艺/综艺 第3期下午茶.mp4", 3, ""),
        ("/tv/综艺/综艺 第3期 1080p 中字.mp4", 3, ""),
    ],
)
def test_parse_episode_identity_reads_episode_part(path: str, episode: int, part: str) -> None:
    identity = parse_episode_identity(path)

    assert identity is not None
    assert (identity.episode, identity.part) == (episode, part)


def test_episode_parts_are_not_grouped_together() -> None:
    upper = _key("/tv/综艺/综艺 第3期上.mp4")
    lower = _key("/tv/综艺/综艺 第3期下.mp4")
    whole = _key("/tv/综艺/综艺 第3期.mp4")

    assert len({upper, lower, whole}) == 3
    assert upper == _key("/cloud/综艺/综艺 第3期(上).1080p.mp4")


# ---- 多集合一文件 ----


@pytest.mark.parametrize(
    ("path", "season", "first", "last"),
    [
        ("/tv/Show/Show.S01E01-E02.1080p.mkv", 1, 1, 2),
        ("/tv/Show/Show.S01E01E02.mkv", 1, 1, 2),
        ("/tv/Show/Show.S01E01-02.mkv", 1, 1, 2),
        ("/tv/Show/Show.S01E01-E02-E03.mkv", 1, 1, 3),
        ("/tv/Show/Show.S01E09.E10.mkv", 1, 9, 10),
        ("/tv/Show/Show.S01E01.S01E02.mkv", 1, 1, 2),
        ("/tv/Show/Show.S01E01-S01E02.mkv", 1, 1, 2),
        ("/tv/Show/Season 1/Show.EP01-02.mkv", 1, 1, 2),
        ("/tv/庆余年/庆余年 第01-02集.mkv", None, 1, 2),
        # 后面是分辨率 / 年份 / 码率：不是范围
        ("/tv/Show/Show.S01E01-1080p.mkv", 1, 1, None),
        ("/tv/Show/Show.S01E01-2023.mkv", 1, 1, None),
        ("/tv/Show/Show.S01E01.10bit.mkv", 1, 1, None),
        ("/tv/Show/Show.S01E01.5.1.mkv", 1, 1, None),
        ("/tv/Show/Show.S01E01v2.mkv", 1, 1, None),
        ("/tv/Show/Show.S01E05-E03.mkv", 1, 5, None),
    ],
)
def test_parse_episode_identity_reads_multi_episode_range(path: str, season: int | None, first: int, last: int | None) -> None:
    identity = parse_episode_identity(path)

    assert identity is not None
    assert (identity.season, identity.episode, identity.last_episode) == (season, first, last)


def test_multi_episode_file_is_not_grouped_with_single_episode() -> None:
    double = _key("/tv/Show/Season 1/Show.S01E01-E02.mkv")

    assert double
    assert double != _key("/tv/Show/Season 1/Show.S01E01.mkv")
    assert double == _key("/tv/Show/Season 1/Show.S01E01E02.2160p.mkv") == _key("/tv/Show/Season 1/Show.S01E01-02.mkv")


def test_plain_episode_keys_and_markers_are_unchanged() -> None:
    """旧快照的 media_id（tmdb:N|S01E02）和分组键沿用原格式，普通单集不因新规则变键。"""
    assert parse_episode_identity("/tv/Show/Season 1/Show.S01E02.mkv") == EpisodeIdentity(episode=2, season=1)
    assert _key("/tv/Show/Season 1/Show.S01E02.mkv") == "S01E02"
    assert _key("/tv/Show/第一部/Show 第01集.mkv") == "E01@第一部"
    assert EpisodeIdentity(episode=2, season=1).marker == "S01E02"
    # 范围 / 上下集 / 日期不是单个 SxxExx，media_id 不带后缀，靠 group_id 区分
    assert EpisodeIdentity(episode=1, last_episode=2, season=1).marker == ""
    assert EpisodeIdentity(episode=3, season=1, part="上").marker == ""
    assert EpisodeIdentity(air_date="2024-05-03", season=1).marker == ""
    assert EpisodeIdentity(episode=3, season=1, variant="sp").marker == ""


def test_new_key_formats() -> None:
    """新键只在原键后追加片段，季号认不出时仍以「@目录」收尾。"""
    assert EpisodeIdentity(episode=1, last_episode=2, season=1).group_key == "S01E01-E02"
    assert EpisodeIdentity(air_date="2019-05-04", scope="快乐大本营").group_key == "D2019-05-04@快乐大本营"
    assert EpisodeIdentity(episode=3, air_date="2024-05-03", scope="综艺").group_key == "E03.D2024-05-03@综艺"
    assert EpisodeIdentity(episode=3, part="上", scope="综艺").group_key == "E03-上@综艺"
    assert EpisodeIdentity(episode=1, variant="sp", scope="frieren").group_key == "E01#sp@frieren"


def test_episode_identity_needs_episode_or_air_date() -> None:
    with pytest.raises(ValueError):
        EpisodeIdentity()


# ---- 1x02、全角数字、小数集号 ----


@pytest.mark.parametrize(
    ("path", "season", "episode"),
    [
        ("/tv/Show/Show.1x02.1080p.mkv", 1, 2),
        ("/tv/Show/Show 01x02.mkv", 1, 2),
        ("/tv/Show/Show - 2x105 - Title.mkv", 2, 105),
        # 全角数字和字母先转半角再认
        ("/tv/Show/Show.Ｓ０１Ｅ０２.mkv", 1, 2),
        ("/tv/庆余年/庆余年 第０３集.mkv", None, 3),
        ("/tv/Show/Season 1/０１.mp4", 1, 1),
        # 声道写在集号后面不影响
        ("/tv/Show/Season 1/Show.S01E01.DDP5.1.mkv", 1, 1),
        ("/tv/Show/Season 1/Show.S01E01.4K.mkv", 1, 1),
    ],
)
def test_parse_episode_identity_reads_nxnn_and_fullwidth(path: str, season: int | None, episode: int) -> None:
    identity = parse_episode_identity(path)

    assert identity is not None
    assert (identity.season, identity.episode) == (season, episode)


@pytest.mark.parametrize(
    "path",
    [
        # 分辨率、编码不是 NxNN
        "/movies/Movie (2019)/Movie.1920x1080.mkv",
        "/movies/Movie (2019)/Movie.720x480.x264.mkv",
        # 小数集号（总集篇 12.5）不是第 12 集：宁可认不出，也不和第 12 集并成一组
        "/tv/Show/Season 1/Show.S01E12.5.mkv",
        "/tv/Show/Show.EP12.5.mkv",
        "/tv/Show/Show.1x12.5.mkv",
        # 一集一个目录时目录名里的小数集号同样不认
        "/tv/Show/Show.S01E12.5/video.mkv",
    ],
)
def test_parse_episode_identity_skips_resolutions_and_decimal_episodes(path: str) -> None:
    assert parse_episode_identity(path) is None


# ---- 认不出集号时的版本键：同一个 tmdb / 番号下，键不同就不是同一份内容的不同版本 ----


def _version(path: str, *, strm_path: str | None = None, media_id: str | None = None) -> str:
    from services.dedup.core import episode_identity

    provenance = SimpleNamespace(strm_path=strm_path) if strm_path else None
    return episode_identity.version_key(SimpleNamespace(path=path, name=path.rsplit("/", 1)[-1], provenance=provenance, media_id=media_id))


def test_version_key_of_recognized_episode_is_its_group_key() -> None:
    assert _version("/tv/Show {tmdb-1}/Season 1/Show.S01E02.mkv") == "S01E02"
    assert _version("/tv/庆余年 {tmdb-2}/庆余年 第01集.mkv") == _key("/tv/庆余年 {tmdb-2}/庆余年 第01集.mkv")


@pytest.mark.parametrize(
    ("first", "second"),
    [
        # 没有季目录的裸集号
        ("/anime/Frieren {tmdb-209867}/Frieren 01.mkv", "/anime/Frieren {tmdb-209867}/Frieren 02.mkv"),
        ("/anime/Frieren {tmdb-209867}/01.mp4", "/anime/Frieren {tmdb-209867}/02.mp4"),
        ("/anime/Frieren {tmdb-209867}/Frieren-01.mkv", "/anime/Frieren {tmdb-209867}/Frieren-02.mkv"),
        ("/tv/庆余年 {tmdb-94029}/庆余年 第01回.mkv", "/tv/庆余年 {tmdb-94029}/庆余年 第02回.mkv"),
        # 电影的分段、光盘
        ("/movies/Movie (2019) {tmdb-1}/Movie.Part.1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie.Part.2.mkv"),
        ("/movies/Movie (2019) {tmdb-1}/Movie.CD1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie.CD2.mkv"),
        # 季目录、Extras 目录里认不出集号的文件：剩下的文字不同就是不同内容
        ("/tv/Show {tmdb-1}/Season 1/Show Preview.mkv", "/tv/Show {tmdb-1}/Season 1/Show Recap.mkv"),
        ("/movies/Movie (2019) {tmdb-1}/Extras/Trailer.mkv", "/movies/Movie (2019) {tmdb-1}/Extras/Interview.mkv"),
        ("/movies/Movie (2019) {tmdb-1}/Extras/Trailer.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019).mkv"),
        # 同一目录的季目录换了一层：同名的花絮也不跨季
        ("/tv/Show {tmdb-1}/Season 1/Show Preview.mkv", "/tv/Show {tmdb-1}/Season 2/Show Preview.mkv"),
        # 认得出集号和认不出集号的两份文件，不能断定是同一集
        ("/tv/Show {tmdb-1}/Show.S01E03.mkv", "/tv/Show {tmdb-1}/Show.mkv"),
        # 带编号的副本「(1)」和原名：分不清是副本还是另一集，宁可不当成同一份
        ("/anime/Frieren {tmdb-209867}/Frieren.mkv", "/anime/Frieren {tmdb-209867}/Frieren (1).mkv"),
        # 番号片的光盘 / 分段、FC2 的 -1 / -2：同一个番号的不同部分
        ("/av/SSIS-001/SSIS-001-cd1.mp4", "/av/SSIS-001/SSIS-001-cd2.mp4"),
        ("/av/SSIS-001/SSIS-001-cd1.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/av/SSIS-001/SSIS-001.part1.mp4", "/av/SSIS-001/SSIS-001.part2.mp4"),
        ("/av/FC2-PPV-1234567/FC2-PPV-1234567-1.mp4", "/av/FC2-PPV-1234567/FC2-PPV-1234567-2.mp4"),
        # 番号后面单个字母的分段（-A / -B / 123B）；番号目录里不带番号的文件名照常比剩下的数字
        ("/av/SSIS-001/SSIS-001-A.mp4", "/av/SSIS-001/SSIS-001-B.mp4"),
        ("/av/SSIS-001/SSIS-001-A.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/av/ABP-123/ABP-123A.mp4", "/av/ABP-123/ABP-123B.mp4"),
        ("/av/SSIS-001/1.mp4", "/av/SSIS-001/2.mp4"),
        ("/av/SSIS-001/SSIS-001.mp4", "/av/SSIS-001/1.mp4"),
        # 厂牌不在已知列表、也不在 /av/ 下的番号片走普通分支，字母分段照样算
        ("/downloads/ABF-123/ABF-123A.mp4", "/downloads/ABF-123/ABF-123B.mp4"),
        # 和正片放在同一目录的附加内容（Jellyfin / Plex 的文件名后缀写法）
        ("/movies/Inception (2010) {tmdb-27205}/Inception (2010).mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010)-trailer.mkv"),
        ("/movies/Inception (2010) {tmdb-27205}/Inception (2010).mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010)-behindthescenes.mkv"),
        ("/movies/Inception (2010) {tmdb-27205}/Inception (2010).mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010)-scene.mkv"),
        ("/movies/Inception (2010) {tmdb-27205}/Inception (2010).mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010)-deletedscene.mkv"),
        ("/movies/Inception (2010) {tmdb-27205}/Inception.2010.1080p.mkv", "/movies/Inception (2010) {tmdb-27205}/Inception.2010.Sample.1080p.mkv"),
        ("/movies/Inception (2010) {tmdb-27205}/Inception (2010)-trailer1.mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010)-trailer2.mkv"),
        ("/movies/Inception (2010) {tmdb-27205}/Inception (2010)-interview1.mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010)-interview2.mkv"),
        ("/movies/让子弹飞 (2010)/让子弹飞 (2010).mkv", "/movies/让子弹飞 (2010)/让子弹飞 (2010) 花絮.mkv"),
        # Jellyfin 的 clips / other 目录
        ("/movies/Inception (2010) {tmdb-27205}/Clips/Inception (2010).mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010).mkv"),
        ("/movies/Inception (2010) {tmdb-27205}/Other/Inception (2010).mkv", "/movies/Inception (2010) {tmdb-27205}/Inception (2010).mkv"),
        # 去掉片名后只剩一个数字紧贴字母的词：番号目录里的 video1 / v1 / clip1、字幕组的 Frieren01、Vol1、多张光盘的 DVD1
        ("/av/SSIS-001/video1.mp4", "/av/SSIS-001/video2.mp4"),
        ("/av/SSIS-001/v1.mp4", "/av/SSIS-001/v2.mp4"),
        ("/av/SSIS-001/clip1.mp4", "/av/SSIS-001/clip2.mp4"),
        ("/av/SSIS-001/SSIS-001.mp4", "/av/SSIS-001/video1.mp4"),
        ("/anime/Frieren {tmdb-209867}/Frieren01.mkv", "/anime/Frieren {tmdb-209867}/Frieren02.mkv"),
        ("/anime/Demon Slayer {tmdb-85937}/Kimetsunoyaiba01.mkv", "/anime/Demon Slayer {tmdb-85937}/Kimetsunoyaiba02.mkv"),
        ("/music/Concert (2019) {tmdb-1}/Concert (2019) Vol1.mkv", "/music/Concert (2019) {tmdb-1}/Concert (2019) Vol2.mkv"),
        ("/music/Concert (2019) {tmdb-1}/Concert - Vol1.mkv", "/music/Concert (2019) {tmdb-1}/Concert - Vol2.mkv"),
        ("/movies/Movie (2019) {tmdb-1}/Movie (2019) DVD1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019) DVD2.mkv"),
        # DVD5 / DVD9 分不清是光盘容量还是盒装的第 5 / 9 张：宁可不当成同一份
        ("/movies/Movie (2019) {tmdb-1}/Movie (2019) DVD9.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019) DVD5.mkv"),
        # 紧贴字母的词和 Part 1 / CD1 不比：P1 分不清是第 1 部分还是别的编号，宁可不当成同一份
        ("/movies/Movie (2019) {tmdb-1}/Movie (2019) P1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019) Part 1.mkv"),
        # 紧贴字母的数字和文件名里的年份一起出现：年份不算一个词
        ("/movies/Movie {tmdb-1}/Movie 2019 video1.mkv", "/movies/Movie {tmdb-1}/Movie 2019 video2.mkv"),
        # 紧贴字母的数字旁边还有别的词：分段词（video / clip / Vol…）、紧贴剧名的集号、补了零的编号照样算
        ("/av/SSIS-001/video1 中字.mp4", "/av/SSIS-001/video2 中字.mp4"),
        ("/anime/Show {tmdb-1}/Show01.x264-GRP.mkv", "/anime/Show {tmdb-1}/Show02.x264-GRP.mkv"),
        ("/anime/Show {tmdb-1}/Show1.x264-GRP.mkv", "/anime/Show {tmdb-1}/Show2.x264-GRP.mkv"),
        ("/anime/Demon Slayer {tmdb-85937}/Kimetsunoyaiba01 x264-GRP.mkv", "/anime/Demon Slayer {tmdb-85937}/Kimetsunoyaiba02 x264-GRP.mkv"),
        ("/music/Concert (2019) {tmdb-1}/Concert (2019) Vol1 Remastered.mkv", "/music/Concert (2019) {tmdb-1}/Concert (2019) Vol2 Remastered.mkv"),
        # 文件名带番号、番号后面紧跟分段词：番号片分支和番号片放在 /av/ 之外两条路都算
        ("/av/SSIS-001/SSIS-001-video1.mp4", "/av/SSIS-001/SSIS-001-video2.mp4"),
        ("/av/SSIS-001/SSIS-001.mp4", "/av/SSIS-001/SSIS-001-video1.mp4"),
        ("/downloads/ABF-123/ABF-123-video1.mp4", "/downloads/ABF-123/ABF-123-video2.mp4"),
        # 番号写成 FC2-PPV、分段词后面紧贴中文、番号在文件名里出现两次：照样看番号后面的分段词
        ("/av/FC2-PPV-1234567/FC2-PPV-1234567-video1.mp4", "/av/FC2-PPV-1234567/FC2-PPV-1234567-video2.mp4"),
        ("/av/SSIS-001/SSIS-001-video1中字.mp4", "/av/SSIS-001/SSIS-001-video2中字.mp4"),
        ("/av/SSIS-001/SSIS-001-video1 [SSIS-001].mp4", "/av/SSIS-001/SSIS-001-video2 [SSIS-001].mp4"),
        # 番号后面补了零的编号，字母不是分段词也算
        ("/av/SSIS-001/SSIS-001-foo01.mp4", "/av/SSIS-001/SSIS-001-foo02.mp4"),
        # 分段词用连字符贴着片名，切词后只有一个词：照样算
        ("/movies/Movie (2019) {tmdb-1}/Movie-video1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie-video2.mkv"),
        ("/movies/Movie (2019) {tmdb-1}/Movie.2019-clip1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie.2019-clip2.mkv"),
        # 年份、只有标点的词不算「旁边的词」：去掉后只剩一个紧贴字母的词，什么字母都算
        ("/movies/Movie {tmdb-1}/Movie 2019 Frob1.mkv", "/movies/Movie {tmdb-1}/Movie 2019 Frob2.mkv"),
        ("/music/Concert (2019) {tmdb-1}/Concert - Frob1.mkv", "/music/Concert (2019) {tmdb-1}/Concert - Frob2.mkv"),
    ],
)
def test_version_key_differs_when_files_may_be_different_content(first: str, second: str) -> None:
    assert _version(first) != _version(second)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        # 电影只差分辨率、编码、来源、年份写法：还是同一部片子的不同版本
        (
            "/movies/Toy Story 3 (2010) {tmdb-10193}/Toy Story 3 (2010) 2160p.mkv",
            "/movies/Toy Story 3 (2010) {tmdb-10193}/Toy.Story.3.2010.1080p.x264.DTS-HD.MA.5.1.mkv",
        ),
        ("/movies/Toy Story 3 (2010) {tmdb-10193}/Toy Story 3 (2010) 2160p.mkv", "/movies/Toy Story 3 (2010) {tmdb-10193}/玩具总动员3.1080p.mkv"),
        ("/movies/Dune (2021) {tmdb-438631}/[GroupA] Dune - 2021 [2160p].mkv", "/movies/Dune (2021) {tmdb-438631}/Dune.2021.1080p.10bit.60fps.DDP5.1.mkv"),
        ("/movies/1917 (2019)/1917.2019.2160p.mkv", "/movies/1917 (2019)/1917.2019.1080p.mkv"),
        # 裸集号相同的两个版本
        ("/anime/Frieren {tmdb-209867}/Frieren 01 2160p.mkv", "/anime/Frieren {tmdb-209867}/Frieren 01 1080p.mkv"),
        # 季目录里同名的花絮，只差分辨率
        ("/tv/Show {tmdb-1}/Season 1/Show Preview 2160p.mkv", "/tv/Show {tmdb-1}/Season 1/Show.Preview.1080p.mkv"),
        # 番号片放在像季目录的厂牌目录（S1）里：按番号判重，照旧
        ("/av/S1/SSIS-001.mp4", "/av/S1/SSIS-001.1080p.mp4"),
        # 番号片带中字 / 4K 后缀、光盘号相同、FC2 分段号写法不同：同一部分的不同版本
        ("/av/SSIS-001/SSIS-001-C.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/av/SSIS-001/SSIS-001-cd1.mp4", "/av/SSIS-001/SSIS-001-cd1-4K.mp4"),
        ("/av/FC2-PPV-1234567/FC2-PPV-1234567-1.mp4", "/av/FC2-PPV-1234567/FC2-PPV-1234567_1 1080p.mp4"),
        # 中字 -C、无码 -U 是同一部片子的版本；分段 A 的中字版还是分段 A；番号目录里只写了分辨率的文件
        ("/av/SSIS-001/SSIS-001-U.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/av/SSIS-001/SSIS-001-A.mp4", "/av/SSIS-001/SSIS-001-A-C.mp4"),
        ("/av/SSIS-001/SSIS-001.mp4", "/av/SSIS-001/1080p.mp4"),
        ("/av/ABP-123/ABP-123C.mp4", "/av/ABP-123/ABP-123.mp4"),
        # 文件名里带不带 tmdb / imdb 标签、字幕组标签：同一部片子
        ("/movies/Fight Club (1999) {tmdb-550}/Fight Club (1999) {tmdb-550}.mkv", "/movies/Fight Club (1999) {tmdb-550}/Fight.Club.1999.2160p.mkv"),
        ("/movies/Fight Club (1999) [tmdbid=550]/Fight Club (1999) [tmdbid=550] 1080p.mkv", "/movies/Fight Club (1999) [tmdbid=550]/Fight.Club.1999.2160p.mkv"),
        ("/movies/Fight Club (1999)/Fight Club (1999) {imdb-tt0137523}.mkv", "/movies/Fight Club (1999)/Fight.Club.1999.2160p.mkv"),
        # 片名里带「Interview」这类附加内容关键字：去掉片名后再认，字幕组标签也先去掉
        ("/movies/The Interview (2014)/[Group] The Interview (2014) 2160p.mkv", "/movies/The Interview (2014)/The.Interview.2014.1080p.mkv"),
        # 分类目录叫 Other 不算附加内容目录：只看文件所在的那一层
        ("/media/Other/Movie (2020)/Movie (2020) 2160p.mkv", "/media/Other/Movie (2020)/Movie.2020.1080p.BluRay.mkv"),
        # 紧贴字母的数字是光盘容量（BD50）、就是番号或片名本身（SSIS001 / ToyStory3），或者 01 和 1 的写法不同：照旧是同一份
        ("/movies/Movie (2019) {tmdb-1}/Movie (2019) BD50.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019) BD25.mkv"),
        ("/av/SSIS-001/SSIS001.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/movies/Toy Story 3 (2010) {tmdb-10193}/ToyStory3.mkv", "/movies/Toy Story 3 (2010) {tmdb-10193}/Toy Story 3 (2010).mkv"),
        ("/av/SSIS-001/video01.mp4", "/av/SSIS-001/video1.mp4"),
        # 片名后面贴着年份（Movie2019）不是分段；Disc 1 和 CD1 都是第一张光盘
        ("/movies/Movie (2019) {tmdb-1}/Movie2019.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019).mkv"),
        ("/movies/Movie (2019) {tmdb-1}/Movie.CD1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie Disc1.mkv"),
        # 剩下好几个词时不看紧贴字母的数字（下载站水印 ygdy8）
        ("/movies/Movie (2019) {tmdb-1}/Movie.2019.1080p.阳光电影.www.ygdy8.com.mkv", "/movies/Movie (2019) {tmdb-1}/Movie.2019.2160p.mkv"),
        # 旁边还有别的词时，只看分段词、紧贴剧名的集号和补了零的编号：发布组名 GRP1、紧贴的技术参数 AV01、
        # 番号前面的站点前缀、写成 SSIS001 的番号本身都不算；同一个分段词换个位置还是同一份
        ("/movies/Movie (2019) {tmdb-1}/Movie.2019.1080p.x264-GRP1.mkv", "/movies/Movie (2019) {tmdb-1}/Movie.2019.2160p.x265-GRP2.mkv"),
        ("/movies/Movie (2019) {tmdb-1}/Movie (2019) AV01 Opus.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019) x265 AAC.mkv"),
        ("/av/SSIS-001/hhd800.com@SSIS-001.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/downloads/ABF-123/sis001.com@ABF-123.mp4", "/downloads/ABF-123/ABF-123.mp4"),
        ("/av/SSIS-001/SSIS001 中字.mp4", "/av/SSIS-001/SSIS-001 中字.mp4"),
        ("/av/SSIS-001/video1 中字.mp4", "/av/SSIS-001/中字 video1.mp4"),
        ("/av/SSIS-001/SSIS-001-cd01.mp4", "/av/SSIS-001/SSIS-001-cd1.mp4"),
        # 番号后面的发布组名、又写了一遍的番号，和只写一位 0 的编号：都不是分段
        ("/av/SSIS-001/SSIS-001-GRP1.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/av/SSIS-001/SSIS-001 ssis001.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/movies/Movie (2019) {tmdb-1}/Movie (2019) GRP0 Opus.mkv", "/movies/Movie (2019) {tmdb-1}/Movie (2019) AAC Opus.mkv"),
        # 网址水印里补了零的站名（sis001.com）不是编号：番号前后、普通文件名里都一样
        ("/av/SSIS-001/SSIS-001@sis001.com.mp4", "/av/SSIS-001/SSIS-001.mp4"),
        ("/downloads/ABF-123/ABF-123@sis001.com.mp4", "/downloads/ABF-123/ABF-123.mp4"),
        # 番号片放在 /av/ 之外，番号前面贴着补了零的站点前缀（不是网址）：只看番号后面，不算编号
        ("/downloads/ABF-123/site001@ABF-123 中字.mp4", "/downloads/ABF-123/ABF-123 中字.mp4"),
        ("/movies/Movie (2019) {tmdb-1}/Movie.2019.1080p.www.sis001.com.mkv", "/movies/Movie (2019) {tmdb-1}/Movie.2019.2160p.mkv"),
    ],
)
def test_version_key_is_equal_for_versions_of_the_same_content(first: str, second: str) -> None:
    assert _version(first) == _version(second)


@pytest.mark.parametrize(
    "tech",
    [
        "HDR10",
        "AV1",
        "VP8",
        "VP9",
        "VC1",
        "MPEG1",
        "MPEG2",
        "MPEG4",
        "AC3",
        "AC4",
        "EAC3",
        "Hi10",
        "Main10",
        "BIG5",
        "BT601",
        "BT709",
        "Rec601",
        "Rec709",
        "BD25",
        "BD50",
        "BD66",
        "BD100",
    ],
)
def test_version_key_ignores_glued_technical_parameters(tech: str) -> None:
    # 文件名只多了一个紧贴数字的技术参数（HDR10 / AV1 / BIG5 / BD50）：还是同一部片子
    root = "/movies/Movie (2019) {tmdb-1}"
    assert _version(f"{root}/Movie (2019) {tech}.mkv") == _version(f"{root}/Movie (2019).mkv")


def test_version_key_treats_a_code_written_without_dash_as_the_code_itself() -> None:
    # 番号片放在下载目录里，一份写 SSIS001、一份写 SSIS-001：都是这一组的番号，不是分段
    assert _version("/downloads/SSIS001.mp4", media_id="code:SSIS-001") == _version("/downloads/SSIS-001.mp4", media_id="code:SSIS-001")


def test_version_key_of_code_media_does_not_depend_on_the_folder() -> None:
    # 同一个番号一份在 /av/ 里、一份在下载目录里（厂牌不在已知列表）：按番号判重，键要一致
    assert _version("/av/ABF-001.mp4", media_id="code:ABF-001") == _version("/downloads/ABF-001.mp4", media_id="code:ABF-001")
    assert _version("/av/ABF-001-cd2.mp4", media_id="code:ABF-001") == _version("/downloads/ABF-001-cd2.mp4", media_id="code:ABF-001")
    # 番号后面带分段词、番号目录名和文件名开头相同时也一致
    assert _version("/av/ABF-123/ABF-123 video1.mp4", media_id="code:ABF-123") == _version("/downloads/ABF-123/ABF-123 video1.mp4", media_id="code:ABF-123")
    # 没有 media_id 时按路径认番号，和扫描分组时用的一样
    assert _version("/av/ABF-001.mp4") == _version("/downloads/ABF-001.mp4")


def test_version_key_only_skips_numbers_of_the_files_own_code() -> None:
    # media_id 是 tmdb 时，文件名里像番号的 ABC-101 / ABC-102 不是这一组共用的番号，里面的数字照样区分版本
    root = "/movies/Agent (2020) {tmdb-1399}"
    assert _version(f"{root}/Agent ABC-101.mkv", media_id="tmdb:1399") != _version(f"{root}/Agent ABC-102.mkv", media_id="tmdb:1399")


def test_version_key_prefers_strm_path_directories() -> None:
    url = "https://media.example/play?fileId=1"
    assert _version(url, strm_path="/media/Show {tmdb-1}/Season 1/Show Preview.strm") != _version(
        url, strm_path="/media/Show {tmdb-1}/Season 1/Show Recap.strm"
    )
