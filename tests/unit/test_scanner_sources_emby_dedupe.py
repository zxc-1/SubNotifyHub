from __future__ import annotations

import importlib

from services.dedup.models.media import MediaFile


def _emby_module():
    return importlib.import_module("services.dedup.services.scanner_sources_emby")


def test_dedupe_collapses_same_path_across_pages_and_sources() -> None:
    """单次 Emby 扫描内同一物理路径出现多次（重复 item / 重复 MediaSource /
    跨分页重复）应折叠成一条，否则重复组会出现两条完全相同的行、可释空间翻倍。"""
    emby = _emby_module()

    a1 = MediaFile(
        file_id="emby:1",
        path="/media/shareEmby/动画/罗小黑战记.2019.mp4",
        name="罗小黑战记.2019.mp4",
        size=4_260_000_000,
        data_source="emby",
    )
    a2 = MediaFile(
        file_id="emby:2",  # 不同 item Id，同一物理路径
        path="/media/shareEmby/动画/罗小黑战记.2019.mp4",
        name="罗小黑战记.2019.mp4",
        size=4_260_000_000,
        data_source="emby",
    )

    result = emby._dedupe_emby_files_by_path([a1, a2])

    assert len(result) == 1
    # 保留首次出现的一条，稳定顺序。
    assert result[0].file_id == "emby:1"


def test_dedupe_preserves_distinct_paths_and_order() -> None:
    emby = _emby_module()

    a = MediaFile(file_id="emby:a", path="/m/罗小黑战记.2019.mp4", name="a", size=100, data_source="emby")
    b = MediaFile(file_id="emby:b", path="/m/罗小黑战记.2019.1080p.mkv", name="b", size=200, data_source="emby")

    result = emby._dedupe_emby_files_by_path([a, b])

    assert [f.file_id for f in result] == ["emby:a", "emby:b"]


def test_dedupe_path_key_is_case_and_separator_insensitive() -> None:
    emby = _emby_module()

    a = MediaFile(file_id="emby:1", path="/m/Movie.MKV", name="a", size=1, data_source="emby")
    b = MediaFile(file_id="emby:2", path="\\m\\movie.mkv", name="b", size=1, data_source="emby")

    result = emby._dedupe_emby_files_by_path([a, b])

    assert len(result) == 1


def test_dedupe_empty_and_single_are_passthrough() -> None:
    emby = _emby_module()
    assert emby._dedupe_emby_files_by_path([]) == []
    only = MediaFile(file_id="emby:1", path="/m/x.mp4", name="x", size=1, data_source="emby")
    assert emby._dedupe_emby_files_by_path([only]) == [only]
