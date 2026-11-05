"""剧集按集分组：一整部剧共用一个 tmdb id，分组键必须带上集号，否则不同集会被当成重复版本，清理时被误删。

走真实的 scanner_grouping.group_duplicates + result_materializer.materialize_result_groups，
评分用真实 QualityScorer；只替换扫描任务的进度存储（外部副作用）。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.dedup.core.quality_scorer import QualityScorer
from services.dedup.models.media import DuplicateGroup, MediaFile
from services.dedup.models.provenance import MediaProvenance
from services.dedup.services import scanner_grouping
from services.dedup.services.result_materializer import materialize_result_groups


class _TaskStore:
    async def update_task(self, task_id: str, **kwargs: Any) -> None:
        del task_id, kwargs

    async def get_task(self, task_id: str) -> None:
        del task_id
        return None


def _file(file_id: str, path: str, *, size: int = 100) -> MediaFile:
    return MediaFile(file_id=file_id, path=path, name=path.rsplit("/", 1)[-1], size=size, data_source="115")


async def _scan_and_materialize(files: list[MediaFile]) -> list[Any]:
    scanner = SimpleNamespace(_quality_scorer=QualityScorer(), _task_store=_TaskStore())
    groups = await scanner_grouping.group_duplicates(scanner, "task-episode", files, SimpleNamespace())
    return materialize_result_groups(groups, [])


def _members(groups: list[Any]) -> list[list[str]]:
    return sorted(sorted(file.file_id for file in group.files) for group in groups)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "paths",
    [
        # {tmdb-N} 目录 + 季目录 + SxxExx：各集 media_id 都是 tmdb:N
        [f"/tv/Show (2020) {{tmdb-1399}}/Season 1/Show.S01E0{n}.1080p.mkv" for n in (1, 2, 3)],
        # {tmdb-N} 目录直接放文件：media_id 是 code:TMDB-N，同样是整部剧共用
        [f"/tv/Show (2020) {{tmdb-1399}}/Show.S01E0{n}.1080p.mkv" for n in (1, 2, 3)],
        [f"/tv/庆余年 (2019) {{tmdb-94029}}/Season 1/庆余年 第0{n}集.2160p.mkv" for n in (1, 2, 3)],
        [f"/tv/庆余年 (2019) {{tmdb-94029}}/庆余年 第0{n}集.2160p.mkv" for n in (1, 2, 3)],
        [f"/tv/庆余年 (2019) {{tmdb-94029}}/庆余年 第0{n}话.2160p.mkv" for n in (1, 2, 3)],
        [f"/tv/Show (2020) {{tmdb-1399}}/Show.EP0{n}.1080p.mkv" for n in (1, 2, 3)],
        [f"/tv/Show (2020) {{tmdb-1399}}/Show.E0{n}.1080p.mkv" for n in (1, 2, 3)],
        # 字幕组裸集号、季目录里的裸数字、按日期编号的综艺
        [f"/anime/葬送的芙莉莲 {{tmdb-209867}}/[Nekomoe kissaten] 葬送的芙莉莲 - 0{n} [1080p][CHS].mp4" for n in (1, 2, 3)],
        [f"/anime/葬送的芙莉莲 {{tmdb-209867}}/[桜都字幕组][葬送的芙莉莲][0{n}][1080P].mp4" for n in (1, 2, 3)],
        [f"/tv/Show (2020) {{tmdb-1399}}/Season 1/0{n}.mp4" for n in (1, 2, 3)],
        [f"/tv/Show (2020) {{tmdb-1399}}/Season 1/Show 0{n}.1080p.mkv" for n in (1, 2, 3)],
        [f"/tv/快乐大本营 {{tmdb-1000}}/快乐大本营 2019050{n}.mp4" for n in (4, 5, 6)],
        # 上下期和整期、多集合一和单集、SP / OVA 和同号正片
        [f"/tv/综艺 {{tmdb-1000}}/综艺 第3期{part}.mp4" for part in ("上", "下", "")],
        [f"/tv/Show (2020) {{tmdb-1399}}/Season 1/Show.{ep}.1080p.mkv" for ep in ("S01E01-E02", "S01E01", "S01E02")],
        [f"/anime/葬送的芙莉莲 {{tmdb-209867}}/[Group] 葬送的芙莉莲 - {ep} [1080p].mkv" for ep in ("01", "SP01", "OVA 01")],
    ],
)
async def test_different_episodes_in_tmdb_directory_are_not_grouped(paths: list[str]) -> None:
    files = [_file(f"ep{index}", path) for index, path in enumerate(paths, start=1)]

    groups = await _scan_and_materialize(files)

    assert groups == []


@pytest.mark.asyncio
async def test_tmdbid_directory_episode_groups_are_not_merged_by_materializer() -> None:
    root = "/tv/庆余年 (2019) [tmdbid=94029]"
    files = [
        _file("e1-2160", f"{root}/庆余年 第01集.2160p.mkv", size=200),
        _file("e1-1080", f"{root}/庆余年 第01集.1080p.mkv", size=100),
        _file("e2-2160", f"{root}/庆余年 第02集.2160p.mkv", size=200),
        _file("e2-1080", f"{root}/庆余年 第02集.1080p.mkv", size=100),
    ]

    groups = await _scan_and_materialize(files)

    assert _members(groups) == [["e1-1080", "e1-2160"], ["e2-1080", "e2-2160"]]
    # 季号不明：media_id 保持裸 tmdb id（反查与展示照旧），靠 group_id 区分两个组。
    assert {group.media_id for group in groups} == {"tmdb:94029"}
    assert len({group.group_id for group in groups}) == 2
    assert {group.recommended_file_id for group in groups} == {"e1-2160", "e2-2160"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "template",
    [
        "/tv/Show (2020) [tmdbid=1399]/Season 1/Show {ep:02d} {res}.mkv",
        "/anime/葬送的芙莉莲 [tmdbid=209867]/[Group] 葬送的芙莉莲 - {ep:02d} [{res}].mkv",
        "/tv/快乐大本营 [tmdbid=1000]/快乐大本营.201905{ep:02d}.{res}.mp4",
    ],
)
async def test_tmdbid_directory_bare_number_groups_are_not_merged_by_materializer(template: str) -> None:
    # [tmdbid=N] 目录的组按 tmdb id 合并；认不出集号时两集落进同一个桶，会被并成一组
    files = [_file(f"e{ep}-{res}", template.format(ep=ep, res=res), size=200 if res == "2160p" else 100) for ep in (4, 11) for res in ("2160p", "1080p")]

    groups = await _scan_and_materialize(files)

    assert _members(groups) == [["e11-1080p", "e11-2160p"], ["e4-1080p", "e4-2160p"]]
    assert len({group.group_id for group in groups}) == 2
    assert {group.recommended_file_id for group in groups} == {"e4-2160p", "e11-2160p"}


@pytest.mark.asyncio
async def test_episode_groups_in_season_directory_keep_episode_marker() -> None:
    root = "/tv/庆余年 (2019) [tmdbid=94029]/Season 1"
    files = [
        _file("e1-2160", f"{root}/庆余年 第01集.2160p.mkv", size=200),
        _file("e1-1080", f"{root}/庆余年 第01集.1080p.mkv", size=100),
        _file("e2-2160", f"{root}/庆余年 第02集.2160p.mkv", size=200),
        _file("e2-1080", f"{root}/庆余年 第02集.1080p.mkv", size=100),
    ]

    groups = await _scan_and_materialize(files)

    assert _members(groups) == [["e1-1080", "e1-2160"], ["e2-1080", "e2-2160"]]
    assert sorted(group.media_id for group in groups) == ["tmdb:94029|S01E01", "tmdb:94029|S01E02"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "paths",
    [
        [
            "/tv/Show (2020) {tmdb-1399}/Season 1/Show.S01E02.2160p.mkv",
            "/tv/Show (2020) {tmdb-1399}/Season 1/Show.S01E02.1080p.mkv",
        ],
        [
            "/tv/Show (2020) {tmdb-1399}/Show.S01E02.2160p.mkv",
            "/tv/Show (2020) {tmdb-1399}/Show.S01E02.1080p.mkv",
        ],
        [
            "/tv/庆余年 (2019) {tmdb-94029}/庆余年 第02集.2160p.mkv",
            "/tv/庆余年 (2019) {tmdb-94029}/庆余年 第02集.1080p.mkv",
        ],
        [
            "/tv/庆余年 (2019) {tmdb-94029}/Season 1/庆余年 第02集.2160p.mkv",
            "/tv/庆余年 (2019) {tmdb-94029}/Season 1/庆余年 第02集.1080p.mkv",
        ],
        # 同一集的不同命名：季目录裸数字 vs SxxExx、字幕组 v2 / 方括号 vs 横杠、日期写法、范围写法、上下期写法
        [
            "/tv/Show (2020) {tmdb-1399}/Season 1/Show.S01E01.2160p.mkv",
            "/tv/Show (2020) {tmdb-1399}/Season 1/01.mp4",
        ],
        [
            "/anime/葬送的芙莉莲 {tmdb-209867}/[Nekomoe kissaten] 葬送的芙莉莲 - 05v2 [2160p].mkv",
            "/anime/葬送的芙莉莲 {tmdb-209867}/[Nekomoe kissaten] 葬送的芙莉莲 - 05 [1080p].mkv",
        ],
        [
            "/anime/葬送的芙莉莲 {tmdb-209867}/[Group] 葬送的芙莉莲 - 05 [2160p].mkv",
            "/anime/葬送的芙莉莲 {tmdb-209867}/[桜都字幕组][葬送的芙莉莲][05][1080P].mp4",
        ],
        [
            "/tv/快乐大本营 {tmdb-1000}/快乐大本营 20190504.2160p.mp4",
            "/tv/快乐大本营 {tmdb-1000}/快乐大本营.2019-05-04.1080p.mp4",
        ],
        [
            "/tv/Show (2020) {tmdb-1399}/Season 1/Show.S01E01-E02.2160p.mkv",
            "/tv/Show (2020) {tmdb-1399}/Season 1/Show.S01E01E02.1080p.mkv",
        ],
        [
            "/tv/综艺 {tmdb-1000}/综艺 第3期上.2160p.mp4",
            "/tv/综艺 {tmdb-1000}/综艺 第3期(上).1080p.mp4",
        ],
    ],
)
async def test_versions_of_the_same_episode_are_still_grouped(paths: list[str]) -> None:
    files = [_file("hi", paths[0], size=200), _file("lo", paths[1], size=100)]

    groups = await _scan_and_materialize(files)

    assert _members(groups) == [["hi", "lo"]]
    assert groups[0].recommended_file_id == "hi"


@pytest.mark.asyncio
async def test_same_episode_kept_while_other_episodes_split_out_of_season() -> None:
    root = "/tv/Show (2020) {tmdb-1399}/Season 1"
    files = [
        _file("e1", f"{root}/Show.S01E01.1080p.mkv"),
        _file("e2-2160", f"{root}/Show.S01E02.2160p.mkv", size=200),
        _file("e2-1080", f"{root}/Show.S01E02.1080p.mkv", size=100),
        _file("e3", f"{root}/Show.S01E03.1080p.mkv"),
    ]

    groups = await _scan_and_materialize(files)

    assert _members(groups) == [["e2-1080", "e2-2160"]]
    assert groups[0].media_id == "tmdb:1399|S01E02"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "paths",
    [
        [
            "/tv/庆余年 (2019) {tmdb-94029}/Season 1/庆余年 第01集.2160p.mkv",
            "/tv/庆余年 (2019) {tmdb-94029}/Season 2/庆余年 第01集.2160p.mkv",
        ],
        [
            "/tv/庆余年 (2019) {tmdb-94029}/第一季/庆余年 第01集.2160p.mkv",
            "/tv/庆余年 (2019) {tmdb-94029}/第二季/庆余年 第01集.2160p.mkv",
        ],
        # 认不出季号的分季目录：集号相同也不能跨目录合并
        [
            "/tv/庆余年 (2019) {tmdb-94029}/第一部/庆余年 第01集.2160p.mkv",
            "/tv/庆余年 (2019) {tmdb-94029}/第二部/庆余年 第01集.2160p.mkv",
        ],
    ],
)
async def test_same_episode_number_in_different_seasons_is_not_grouped(paths: list[str]) -> None:
    files = [_file("s1", paths[0]), _file("s2", paths[1])]

    groups = await _scan_and_materialize(files)

    assert groups == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("paths", "media_id", "match_type"),
    [
        (
            [
                "/movies/沙丘2 (2024) {tmdb-693134}/Dune.Part.Two.2024.2160p.REMUX.mkv",
                "/movies/沙丘2 (2024) {tmdb-693134}/Dune.Part.Two.2024.1080p.WEB-DL.mkv",
            ],
            "code:TMDB-693134",
            "media_id",
        ),
        (
            ["/movies/WALL-E (2008) {tmdb-10681}/WALL-E.2008.2160p.mkv", "/movies/WALL-E (2008) {tmdb-10681}/WALL-E.2008.1080p.mkv"],
            "code:TMDB-10681",
            "media_id",
        ),
        (
            [
                "/movies/Star Wars Episode IV (1977)/Star.Wars.Episode.IV.1977.2160p.mkv",
                "/movies/Star Wars Episode IV (1977)/Star.Wars.Episode.IV.1977.1080p.mkv",
            ],
            "",
            "similarity",
        ),
        (
            ["/movies/沙丘2 (2024) [tmdbid=693134]/沙丘2 (2024) 2160p.mkv", "/movies/沙丘2 (2024) [tmdbid=693134]/沙丘2 (2024) 1080p.mkv"],
            "tmdb:693134",
            "similarity",
        ),
        # 片名里的数字、年份、字幕组式「- 年份」不能被当成集号拆开
        (
            ["/movies/Toy Story 3 (2010) {tmdb-10193}/Toy Story 3 (2010) 2160p.mkv", "/movies/Toy Story 3 (2010) {tmdb-10193}/Toy Story 3 (2010) 1080p.mkv"],
            "code:TMDB-10193",
            "media_id",
        ),
        (
            ["/movies/1917 (2019)/1917.2019.2160p.mkv", "/movies/1917 (2019)/1917.2019.1080p.mkv"],
            "",
            "similarity",
        ),
        (
            ["/movies/Dune (2021) [tmdbid=438631]/[GroupA] Dune - 2021 [2160p].mkv", "/movies/Dune (2021) [tmdbid=438631]/[GroupB] Dune - 2021 [1080p].mkv"],
            "code:DUNE-2021",
            "media_id",
        ),
    ],
)
async def test_movie_grouping_is_unchanged(paths: list[str], media_id: str, match_type: str) -> None:
    files = [_file("hi", paths[0], size=200), _file("lo", paths[1], size=100)]

    groups = await _scan_and_materialize(files)

    assert _members(groups) == [["hi", "lo"]]
    assert groups[0].media_id == media_id
    assert groups[0].match_type == match_type
    assert groups[0].media_type == "movie"
    assert groups[0].recommended_file_id == "hi"


def _strm_file(file_id: str, strm_path: str, *, size: int = 100, quality_score: float = 50.0) -> MediaFile:
    play_url = f"https://media.example/play?fileId={file_id}"
    return MediaFile(
        file_id=file_id,
        path=play_url,
        name=play_url,
        size=size,
        data_source="emby",
        quality_score=quality_score,
        provenance=MediaProvenance(
            data_source="emby",
            strm_path=strm_path,
            playback_identity=f":{file_id}",
            cloud115_file_id=None,
            cloud115_parent_cid=None,
            emby_item_id=file_id,
            ownership="unresolved",
        ),
    )


def _raw_group(group_id: str, files: list[MediaFile]) -> DuplicateGroup:
    return DuplicateGroup(
        group_id=group_id,
        media_title="庆余年",
        media_id="",
        media_type="movie",
        match_type="similarity",
        file_count=len(files),
        total_size=sum(file.size for file in files),
        files=files,
        recommended_file_id=files[0].file_id,
    )


def test_materializer_splits_group_whose_strm_paths_are_different_seasons() -> None:
    """Emby 扫描只拿到播放 URL，扫描阶段看不到季目录；物化时按 .strm 路径能认出季号，必须拆开。"""
    root = "/media/庆余年 (2019) [tmdbid=94029]"
    group = _raw_group(
        "raw-mixed",
        [
            _strm_file("s1-2160", f"{root}/Season 1/庆余年 第01集.2160p.mkv.strm", size=200, quality_score=90),
            _strm_file("s1-1080", f"{root}/Season 1/庆余年 第01集.1080p.mkv.strm", size=100, quality_score=60),
            _strm_file("s2-2160", f"{root}/Season 2/庆余年 第01集.2160p.mkv.strm", size=200, quality_score=90),
            _strm_file("s2-1080", f"{root}/Season 2/庆余年 第01集.1080p.mkv.strm", size=100, quality_score=60),
        ],
    )

    result = materialize_result_groups([group], [])

    assert _members(result) == [["s1-1080", "s1-2160"], ["s2-1080", "s2-2160"]]
    assert sorted(item.media_id for item in result) == ["tmdb:94029|S01E01", "tmdb:94029|S02E01"]
    assert len({item.group_id for item in result}) == 2
    by_id = {item.media_id: item for item in result}
    first = by_id["tmdb:94029|S01E01"]
    assert first.recommended_file_id == "s1-2160"
    assert first.file_count == 2
    assert first.total_size == 300
    assert first.reclaimable_size == 100
    assert [file.is_recommended for file in sorted(first.files, key=lambda file: file.file_id)] == [False, True]


def test_materializer_drops_split_parts_that_have_no_other_version() -> None:
    root = "/media/庆余年 (2019) [tmdbid=94029]"
    group = _raw_group(
        "raw-two-seasons",
        [
            _strm_file("s1", f"{root}/Season 1/庆余年 第01集.mkv.strm"),
            _strm_file("s2", f"{root}/Season 2/庆余年 第01集.mkv.strm"),
        ],
    )

    assert materialize_result_groups([group], []) == []


def test_materializer_does_not_merge_chinese_episode_groups_of_the_same_series() -> None:
    root = "/media/庆余年 (2019) [tmdbid=94029]"
    first = _raw_group(
        "raw-e1",
        [_strm_file("e1-a", f"{root}/庆余年 第01集.2160p.mkv.strm"), _strm_file("e1-b", f"{root}/庆余年 第01集.1080p.mkv.strm")],
    )
    second = _raw_group(
        "raw-e2",
        [_strm_file("e2-a", f"{root}/庆余年 第02集.2160p.mkv.strm"), _strm_file("e2-b", f"{root}/庆余年 第02集.1080p.mkv.strm")],
    )

    result = materialize_result_groups([first, second], [])

    assert _members(result) == [["e1-a", "e1-b"], ["e2-a", "e2-b"]]
    assert {item.media_id for item in result} == {"tmdb:94029"}


# ---- 认不出集号的文件：同一个 tmdb id 下不再按 id 并成一组 ----


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "paths",
    [
        # 1x02、全角数字、小数集号（总集篇 12.5 不是第 12 集）
        [f"/tv/Show (2020) {{tmdb-1399}}/Show.1x0{n}.1080p.mkv" for n in (1, 2, 3)],
        ["/tv/Show (2020) {tmdb-1399}/Show.Ｓ０１Ｅ０１.mkv", "/tv/Show (2020) {tmdb-1399}/Show.Ｓ０１Ｅ０２.mkv"],
        ["/tv/Show (2020) {tmdb-1399}/Season 1/Show.S01E12.mkv", "/tv/Show (2020) {tmdb-1399}/Season 1/Show.S01E12.5.mkv"],
        # 没有季目录的裸集号、第N回
        [f"/anime/葬送的芙莉莲 {{tmdb-209867}}/葬送的芙莉莲 0{n}.mp4" for n in (1, 2, 3)],
        [f"/anime/葬送的芙莉莲 {{tmdb-209867}}/0{n}.mp4" for n in (1, 2, 3)],
        [f"/tv/庆余年 (2019) {{tmdb-94029}}/庆余年 第0{n}回.mkv" for n in (1, 2, 3)],
        # 电影分段 / 光盘
        [f"/movies/Kill Bill (2003) {{tmdb-24}}/Kill.Bill.CD{n}.mkv" for n in (1, 2)],
        # 季目录 / Extras 里认不出集号的花絮、预告，和正片
        ["/tv/Show (2020) {tmdb-1399}/Season 1/Show Preview.mkv", "/tv/Show (2020) {tmdb-1399}/Season 1/Show Recap.mkv"],
        ["/movies/Dune (2021) {tmdb-438631}/Extras/Trailer.mkv", "/movies/Dune (2021) {tmdb-438631}/Extras/Interview.mkv"],
        ["/movies/Dune (2021) {tmdb-438631}/Extras/Trailer.mkv", "/movies/Dune (2021) {tmdb-438631}/Dune (2021).mkv"],
        # 和正片放在同一目录的 -trailer / Sample、番号片的不同光盘、FC2 的不同分段
        ["/movies/Dune (2021) {tmdb-438631}/Dune (2021).mkv", "/movies/Dune (2021) {tmdb-438631}/Dune (2021)-trailer.mkv"],
        ["/movies/Dune (2021) {tmdb-438631}/Dune.2021.1080p.mkv", "/movies/Dune (2021) {tmdb-438631}/Dune.2021.Sample.1080p.mkv"],
        [f"/av/SSIS-001/SSIS-001-cd{n}.mp4" for n in (1, 2)],
        [f"/av/FC2-PPV-1234567/FC2-PPV-1234567-{n}.mp4" for n in (1, 2)],
        [f"/av/SSIS-001/SSIS-001-{part}.mp4" for part in ("A", "B")],
    ],
)
async def test_unrecognized_content_sharing_a_media_id_is_not_grouped(paths: list[str]) -> None:
    files = [_file(f"f{index}", path) for index, path in enumerate(paths, start=1)]

    groups = await _scan_and_materialize(files)

    assert groups == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "paths",
    [
        ["/tv/Show (2020) {tmdb-1399}/Show.1x02.2160p.mkv", "/tv/Show (2020) {tmdb-1399}/Show.S01E02.1080p.mkv"],
        ["/anime/葬送的芙莉莲 {tmdb-209867}/葬送的芙莉莲 01 2160p.mp4", "/anime/葬送的芙莉莲 {tmdb-209867}/葬送的芙莉莲 01 1080p.mp4"],
        ["/tv/Show (2020) {tmdb-1399}/Season 1/Show Preview 2160p.mkv", "/tv/Show (2020) {tmdb-1399}/Season 1/Show.Preview.1080p.mkv"],
        ["/movies/Kill Bill (2003) {tmdb-24}/Kill.Bill.CD1.2160p.mkv", "/movies/Kill Bill (2003) {tmdb-24}/Kill.Bill.CD1.1080p.mkv"],
        ["/movies/Toy Story 3 (2010) {tmdb-10193}/Toy Story 3 (2010) 2160p.mkv", "/movies/Toy Story 3 (2010) {tmdb-10193}/玩具总动员3.1080p.mkv"],
        # 番号片放在像季目录的厂牌目录（S1）里，照旧按番号判重
        ["/av/S1/SSIS-001.2160p.mp4", "/av/S1/SSIS-001.mp4"],
        # 番号片的中字版、同一张光盘的两个版本；同一个番号一份在 /av/、一份在下载目录（厂牌不在已知列表）
        ["/av/SSIS-001/SSIS-001-C.mp4", "/av/SSIS-001/SSIS-001.mp4"],
        ["/av/SSIS-001/SSIS-001-cd1-4K.mp4", "/av/SSIS-001/SSIS-001-cd1.mp4"],
        ["/av/ABF-001.mp4", "/downloads/ABF-001.mp4"],
        # 文件名带不带 tmdb 标签的同一部电影（tmdb id 只有三位，曾被当成版本号）
        ["/movies/Fight Club (1999) {tmdb-550}/Fight Club (1999) {tmdb-550}.mkv", "/movies/Fight Club (1999) {tmdb-550}/Fight.Club.1999.1080p.mkv"],
    ],
)
async def test_versions_of_unrecognized_content_are_still_grouped(paths: list[str]) -> None:
    files = [_file("hi", paths[0], size=200), _file("lo", paths[1], size=100)]

    groups = await _scan_and_materialize(files)

    assert _members(groups) == [["hi", "lo"]]


def _sha1_group(group_id: str, files: list[MediaFile]) -> DuplicateGroup:
    return DuplicateGroup(
        group_id=group_id,
        media_title="Show",
        media_id="",
        media_type="movie",
        match_type="sha1",
        file_count=len(files),
        total_size=sum(file.size for file in files),
        files=files,
        recommended_file_id=files[0].file_id,
        is_exact_duplicate=True,
    )


def test_materializer_does_not_merge_unrecognized_episode_groups_by_tmdb_id() -> None:
    """Emby 扫描按文件名相似度把同一集的版本分成组；认不出集号时，物化不能按 .strm 目录的 tmdb id 把各集并起来。"""
    root = "/media/庆余年 (2019) [tmdbid=94029]"
    first = _raw_group("raw-e1", [_strm_file("e1-a", f"{root}/庆余年 第01回 2160p.strm", size=200), _strm_file("e1-b", f"{root}/庆余年 第01回 1080p.strm")])
    second = _raw_group("raw-e2", [_strm_file("e2-a", f"{root}/庆余年 第02回 2160p.strm", size=200), _strm_file("e2-b", f"{root}/庆余年 第02回 1080p.strm")])

    groups = materialize_result_groups([first, second], [])

    assert _members(groups) == [["e1-a", "e1-b"], ["e2-a", "e2-b"]]
    assert {group.media_id for group in groups} == {"tmdb:94029"}


def test_materializer_keeps_byte_identical_groups_of_different_extras_apart() -> None:
    root = "/media/Show (2020) [tmdbid=1399]/Season 1"
    preview = _sha1_group("sha-preview", [_strm_file("p1", f"{root}/Show Preview.strm"), _strm_file("p2", f"{root}/Show.Preview.1080p.strm")])
    recap = _sha1_group("sha-recap", [_strm_file("r1", f"{root}/Show Recap.strm"), _strm_file("r2", f"{root}/Show.Recap.1080p.strm")])
    # 同一份字节、但一份叫 Preview 一份叫 Recap：断定不了是哪一个，单独成组，不并进任何一边
    mixed = _sha1_group("sha-mixed", [_strm_file("m1", f"{root}/Show Preview 2160p.strm"), _strm_file("m2", f"{root}/Show Recap 2160p.strm")])

    groups = materialize_result_groups([preview, recap, mixed], [])

    assert _members(groups) == [["m1", "m2"], ["p1", "p2"], ["r1", "r2"]]
    assert {group.media_id for group in groups} == {"tmdb:1399"}


def test_materializer_does_not_merge_byte_identical_group_whose_files_disagree_on_episode() -> None:
    """sha1 组里一份认得出集号、一份认不出：并进同一集的别的组后，清理预览会拿认不出的那份和保留文件比，
    sha1 不同、版本键也不同，被拦下，定时清理整批中止。这种组单独成组，合并后的组里版本键都一致。"""
    root = "/media/Show (2020) [tmdbid=1399]/Season 1"
    pure = _sha1_group("sha-pure", [_strm_file("a1", f"{root}/Show.S01E02.2160p.strm", size=200), _strm_file("a2", f"{root}/Show.S01E02.REMUX.strm", size=200)])
    mixed = _sha1_group("sha-mixed", [_strm_file("b1", f"{root}/Show.S01E02.1080p.strm"), _strm_file("b2", f"{root}/Show.Sample.strm")])

    groups = materialize_result_groups([pure, mixed], [])

    assert _members(groups) == [["a1", "a2"], ["b1", "b2"]]
